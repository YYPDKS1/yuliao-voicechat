"""Persistent local terminal sessions (PowerShell / CMD) for VoiceChat.

A single long-lived shell process is kept per app so that ``cd``, environment
variables and command history survive between commands.  Commands are wrapped
with a sentinel line that reports exit code + current directory, which lets the
backend both stream output to the UI and return a structured result to the AI.
"""

from __future__ import annotations

import asyncio
import atexit
import base64
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Awaitable, Callable

try:  # pragma: no cover - platform specific
    import ctypes

    _KERNEL32 = ctypes.windll.kernel32
except Exception:  # pragma: no cover
    _KERNEL32 = None

SHELLS = ("powershell", "cmd")
_POWERSHELL_EXE = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
_ANSI_RE = re.compile(
    r"\x1b\[[0-?]*[ -/]*[@-~]"
    r"|\x1b\][^\x07]*(?:\x07|\x1b\\)"
    r"|\x1b[@-Z\\-_]"
)
_PS_SENTINEL_RE = re.compile(r"__VC_DONE_([a-f0-9]{6,20})__\|(-?\d*)\|(.*?)\|(True|False)\s*$")
_CMD_SENTINEL_RE = re.compile(r"__VC_DONE_([a-f0-9]{6,20})__ (-?\d+) (.+?)\s*$")

MAX_COMMAND_CHARS = 8000
MAX_OUTPUT_LINES = 800
MAX_OUTPUT_CHARS = 160_000
MAX_HISTORY = 60
_PS_READY_MARKER = "__VC_READY__"
_PS_QUEUE_FILE = "pending.txt"
_PS_SCRIPT_FILE = "run-loop.ps1"


def strip_ansi(text: str) -> str:
    return _ANSI_RE.sub("", text)


def _decode_line(raw: bytes) -> str:
    raw = raw.rstrip(b"\r\n")
    if not raw:
        return ""
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        try:
            return raw.decode("gbk", errors="replace")
        except Exception:
            return raw.decode("utf-8", errors="replace")


def _kill_tree(proc: subprocess.Popen | None) -> None:
    if proc is None:
        return
    try:
        if proc.poll() is None:
            if os.name == "nt":
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=8,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            else:  # pragma: no cover
                proc.terminate()
    except Exception:
        pass
    try:
        if proc.poll() is None:
            proc.kill()
    except Exception:
        pass
    for stream in (proc.stdin, proc.stdout, proc.stderr):
        try:
            if stream:
                stream.close()
        except Exception:
            pass


class TerminalManager:
    """Thread-safe-ish persistent terminal manager shared by the app."""

    def __init__(self, initial_shell: str = "powershell", initial_cwd: str = ""):
        self.shell = initial_shell if initial_shell in SHELLS else "powershell"
        self.cwd = self._resolve_cwd(initial_cwd)
        self.history: list[dict[str, Any]] = []
        self.current_token: str | None = None
        self._proc: subprocess.Popen | None = None
        self._seq = 0
        self._lock = threading.RLock()
        self._run_lock = asyncio.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._emit_cb: Callable[[dict[str, Any]], Awaitable[Any]] | None = None
        self._future: asyncio.Future[dict[str, Any]] | None = None
        self._current_lines: set[str] = set()
        self._suppress_exit_token: str | None = None
        self._cfg_shell = self.shell
        self._cfg_cwd = initial_cwd or ""
        self._pending_cfg: tuple[str, str] | None = None
        self._closed = False
        # PowerShell reads commands from an atomically replaced file instead of
        # stdin. Its own stdin is NUL, so native programs (python REPL, pause,
        # Read-Host, pagers) get EOF / non-interactive errors instead of blocking
        # the persistent shell forever.
        self._queue_dir: str | None = None
        self._queue_file: str | None = None
        self._script_file: str | None = None
        self._ready_event = threading.Event()
        atexit.register(self.close)

    # ------------------------------------------------------------ configuration
    @staticmethod
    def _resolve_cwd(value: str | None) -> str:
        home = str(Path.home())
        if not value or not isinstance(value, str):
            return home
        try:
            expanded = os.path.expandvars(os.path.expanduser(value.strip().strip('"')))
            p = Path(expanded)
            if p.is_dir():
                return str(p.resolve())
        except Exception:
            pass
        return home

    def apply_config(self, cfg: dict[str, Any]) -> None:
        """Follow terminal_shell / terminal_cwd changes from settings."""
        if self._closed:
            return
        shell = str(cfg.get("terminal_shell") or "powershell")
        if shell not in SHELLS:
            shell = "powershell"
        cwd_cfg = str(cfg.get("terminal_cwd") or "").strip()
        with self._lock:
            shell_changed = shell != self._cfg_shell
            cwd_changed = cwd_cfg != self._cfg_cwd
            self._cfg_shell = shell
            self._cfg_cwd = cwd_cfg
            if not shell_changed and not cwd_changed:
                return
            if self.current_token is not None:
                # Applied lazily when the running command finishes / next shell starts.
                self._pending_cfg = (shell, cwd_cfg)
                return
            self._apply_config_locked(shell, cwd_cfg)

    def _apply_config_locked(self, shell: str, cwd_cfg: str) -> None:
        new_cwd = self._resolve_cwd(cwd_cfg)
        changed = shell != self.shell or new_cwd != self.cwd
        self.shell = shell
        self.cwd = new_cwd
        if changed:
            self._kill_process_locked()
            self._emit_state()

    # ------------------------------------------------------------ event plumbing
    def set_emitter(self, loop: asyncio.AbstractEventLoop | None, cb: Callable[[dict[str, Any]], Awaitable[Any]] | None) -> None:
        self._loop = loop
        self._emit_cb = cb

    def _emit_threadsafe(self, payload: dict[str, Any]) -> None:
        loop = self._loop
        cb = self._emit_cb
        if loop is None or cb is None or loop.is_closed():
            return
        try:
            asyncio.run_coroutine_threadsafe(cb(payload), loop)
        except Exception:
            pass

    def _emit_async(self, payload: dict[str, Any]) -> None:
        loop = self._loop
        cb = self._emit_cb
        if loop is None or cb is None or loop.is_closed():
            return
        try:
            loop.create_task(cb(payload))
        except Exception:
            pass

    def _entry_public(self, entry: dict[str, Any], include_output: bool) -> dict[str, Any]:
        data: dict[str, Any] = {
            "id": entry["id"],
            "command": entry["command"],
            "shell": entry["shell"],
            "cwd": entry["cwd"],
            "started_at": entry["started_at"],
            "ended_at": entry.get("ended_at"),
            "status": entry["status"],
            "exit_code": entry.get("exit_code"),
        }
        if entry.get("note"):
            data["note"] = entry["note"]
        if include_output:
            data["output"] = list(entry.get("output") or [])
        return data

    def snapshot(self, include_output: bool = True) -> dict[str, Any]:
        with self._lock:
            entries = self.history[-MAX_HISTORY:]
            return {
                "shell": self.shell,
                "cwd": self.cwd,
                "busy": self.current_token is not None,
                "running_id": (entries[-1]["id"] if self.current_token is not None and entries else None),
                "history": [self._entry_public(e, include_output) for e in entries],
            }

    def _emit_state(self) -> None:
        self._emit_threadsafe({"type": "terminal_state", "state": self.snapshot(include_output=False)})

    # ------------------------------------------------------------ process control
    def _build_cmdline(self, script_path: str | None = None) -> list[str]:
        if self.shell == "cmd":
            comspec = os.environ.get("COMSPEC") or "cmd.exe"
            return [comspec, "/D", "/Q", "/K", "prompt $G"]
        ps = shutil.which("powershell.exe") or shutil.which("powershell") or ""
        if not ps:
            ps = _POWERSHELL_EXE if Path(_POWERSHELL_EXE).exists() else "powershell.exe"
        if not script_path:
            script_path = str(Path(self._queue_dir or ".") / _PS_SCRIPT_FILE)
        return [
            ps,
            "-NoLogo",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            script_path,
        ]

    def _write_ps_loop_script(self, queue_file: str) -> str:
        escaped = queue_file.replace("'", "''")
        return (
            "$ErrorActionPreference = 'Stop'\r\n"
            "$ProgressPreference = 'SilentlyContinue'\r\n"
            "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8\r\n"
            "$OutputEncoding = [System.Text.Encoding]::UTF8\r\n"
            "function prompt { '' }\r\n"
            f"$__vc_queue = '{escaped}'\r\n"
            f"[Console]::Out.WriteLine('{_PS_READY_MARKER}')\r\n"
            "while ($true) {\r\n"
            "  if (Test-Path -LiteralPath $__vc_queue) {\r\n"
            "    $__vc_raw = $null\r\n"
            "    try {\r\n"
            "      $__vc_raw = [System.IO.File]::ReadAllText($__vc_queue, [System.Text.Encoding]::UTF8)\r\n"
            "      Remove-Item -LiteralPath $__vc_queue -Force -ErrorAction SilentlyContinue\r\n"
            "    } catch { $__vc_raw = $null }\r\n"
            "    if ($__vc_raw) {\r\n"
            "      try { Invoke-Expression $__vc_raw } catch { [Console]::Out.WriteLine('[error] ' + $_.Exception.Message) }\r\n"
            "    }\r\n"
            "  }\r\n"
            "  Start-Sleep -Milliseconds 15\r\n"
            "}\r\n"
        )

    def _ensure_started(self) -> None:
        with self._lock:
            if self._proc is not None and self._proc.poll() is None:
                return
            if self._proc is not None or self._queue_dir:
                self._kill_process_locked()
            cwd = self.cwd if Path(self.cwd).is_dir() else str(Path.home())
            self.cwd = cwd
            env = os.environ.copy()
            env.update(
                {
                    "PYTHONIOENCODING": "utf-8",
                    "PYTHONUNBUFFERED": "1",
                    "NO_COLOR": "1",
                    "FORCE_COLOR": "0",
                    "CLICOLOR": "0",
                    "TERM": "dumb",
                    "CI": "1",
                    "PAGER": "cat",
                    "GIT_PAGER": "cat",
                    "GIT_EDITOR": "true",
                    "GIT_TERMINAL_PROMPT": "0",
                    "POWERSHELL_TELEMETRY_OPTOUT": "1",
                    "NPM_CONFIG_YES": "true",
                    "NPM_CONFIG_FUND": "false",
                    "NPM_CONFIG_AUDIT": "false",
                }
            )
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            self._ready_event.clear()
            queue_dir: str | None = None
            script_path: str | None = None
            try:
                if self.shell == "powershell":
                    queue_dir = tempfile.mkdtemp(prefix="vc-term-")
                    queue_file = os.path.join(queue_dir, _PS_QUEUE_FILE)
                    script_path = os.path.join(queue_dir, _PS_SCRIPT_FILE)
                    Path(script_path).write_text(self._write_ps_loop_script(queue_file), encoding="utf-8-sig")
                    self._queue_dir = queue_dir
                    self._queue_file = queue_file
                    self._script_file = script_path
                    stdin_target: Any = subprocess.DEVNULL
                else:
                    self._queue_dir = None
                    self._queue_file = None
                    self._script_file = None
                    stdin_target = subprocess.PIPE
                self._proc = subprocess.Popen(
                    self._build_cmdline(script_path),
                    cwd=cwd,
                    stdin=stdin_target,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    env=env,
                    bufsize=0,
                    creationflags=flags,
                )
            except Exception:
                if queue_dir:
                    shutil.rmtree(queue_dir, ignore_errors=True)
                self._queue_dir = None
                self._queue_file = None
                self._script_file = None
                raise
            proc = self._proc
            threading.Thread(target=self._read_stdout, args=(proc,), daemon=True, name="vc-term-out").start()
            threading.Thread(target=self._read_stderr, args=(proc,), daemon=True, name="vc-term-err").start()
            threading.Thread(target=self._wait_proc, args=(proc,), daemon=True, name="vc-term-wait").start()
            if self.shell == "powershell":
                if not self._ready_event.wait(timeout=10.0):
                    alive = proc.poll() is None
                    self._suppress_exit_token = None
                    self._kill_process_locked()
                    raise RuntimeError("PowerShell 终端启动超时" if alive else "PowerShell 终端启动失败")
            else:
                time.sleep(0.55)

    def _write_locked(self, text: str) -> None:
        proc = self._proc
        if proc is None or proc.poll() is not None:
            raise RuntimeError("终端进程未运行")
        if self.shell == "powershell":
            queue_file = self._queue_file
            if not queue_file:
                raise RuntimeError("终端命令队列不可用")
            tmp = f"{queue_file}.{uuid.uuid4().hex[:6]}.tmp"
            try:
                with open(tmp, "w", encoding="utf-8", newline="") as fh:
                    fh.write(text)
                    fh.flush()
                    os.fsync(fh.fileno())
                os.replace(tmp, queue_file)
            except Exception:
                try:
                    os.remove(tmp)
                except Exception:
                    pass
                raise
            return
        if proc.stdin is None:
            raise RuntimeError("终端进程未运行")
        try:
            data = text.encode("gbk")
        except UnicodeEncodeError:
            data = text.encode("gbk", errors="replace")
        proc.stdin.write(data)
        proc.stdin.flush()

    def _kill_process_locked(self) -> None:
        proc = self._proc
        self._proc = None
        self._ready_event.clear()
        _kill_tree(proc)
        queue_dir = self._queue_dir
        self._queue_dir = None
        self._queue_file = None
        self._script_file = None
        if queue_dir:
            shutil.rmtree(queue_dir, ignore_errors=True)

    def _read_stdout(self, proc: subprocess.Popen) -> None:
        try:
            while True:
                raw = proc.stdout.readline() if proc.stdout else b""
                if not raw:
                    break
                self._on_line(proc, _decode_line(raw), "stdout")
        except Exception:
            pass
        self._on_eof(proc)

    def _read_stderr(self, proc: subprocess.Popen) -> None:
        try:
            while True:
                raw = proc.stderr.readline() if proc.stderr else b""
                if not raw:
                    break
                self._on_line(proc, _decode_line(raw), "stderr")
        except Exception:
            pass

    def _wait_proc(self, proc: subprocess.Popen) -> None:
        try:
            code = proc.wait()
        except Exception:
            code = -1

    def _on_eof(self, proc: subprocess.Popen) -> None:
        with self._lock:
            if self._proc is not proc:
                # Stale reader thread from a process that timed out / was
                # stopped / was reset. Never let its EOF poison a new command.
                return
            self._proc = None
            self._ready_event.clear()
            token = self.current_token
            suppress = self._suppress_exit_token
            if token is None or suppress == token:
                return
            code = -1
            try:
                code = proc.wait(timeout=1)
            except Exception:
                pass
            note = f"终端进程已退出（退出码 {code}），已自动重置。"
            self._append_locked(token, "system", note, emit=True)
            self._finish_locked(token, "error", code, note=note)

    # ------------------------------------------------------------ line handling
    def _on_line(self, proc: subprocess.Popen, line: str, stream: str) -> None:
        clean = strip_ansi(line).rstrip("\r")
        if clean.strip() == _PS_READY_MARKER:
            self._ready_event.set()
            return
        with self._lock:
            if self._proc is not proc:
                return
            token = self.current_token
            if token is None:
                return
            # Sentinel lines are diagnostics, never shown to the user.
            if stream == "stdout":
                if self.shell == "powershell":
                    m = _PS_SENTINEL_RE.search(clean)
                    if m:
                        tok, code_s, cwd_s, ok_s = m.groups()
                        raw_code = int(code_s) if code_s.strip() else 0
                        ok = ok_s == "True" and raw_code == 0
                        code = raw_code if raw_code != 0 else (0 if ok else 1)
                        self._finish_locked(tok, "success" if ok else "error", code, cwd=cwd_s, ok_override=ok)
                        return
                else:
                    m = _CMD_SENTINEL_RE.search(clean)
                    if m:
                        tok, code_s, cwd_s = m.groups()
                        code = int(code_s)
                        self._finish_locked(tok, "success" if code == 0 else "error", code, cwd=cwd_s, ok_override=code == 0)
                        return
            text = clean
            if self.shell == "cmd" and stream == "stdout":
                # With piped stdin cmd prints a bare ">" prompt and echoes each
                # input line prefixed with ">"; strip both without eating output.
                stripped = text.lstrip()
                if stripped.startswith(">"):
                    body = stripped[1:]
                    if body.startswith(" "):
                        body = body[1:]
                    body_s = body.strip()
                    if not body_s or body_s in self._current_lines or body_s.startswith("echo __VC_DONE_"):
                        return
                    text = body
                elif not text.strip():
                    return
            if not text.strip():
                return
            self._append_locked(token, stream, text, emit=True)

    def _append_locked(self, token: str, stream: str, text: str, emit: bool) -> None:
        if token != self.current_token:
            return
        entry = self._current_entry_locked(token)
        if entry is None:
            return
        output = entry.setdefault("output", [])
        if len(output) < MAX_OUTPUT_LINES:
            total = entry.get("_chars", 0)
            if total + len(text) <= MAX_OUTPUT_CHARS:
                output.append({"stream": stream, "text": text})
                entry["_chars"] = total + len(text)
        if emit:
            self._emit_threadsafe(
                {
                    "type": "terminal_output",
                    "id": entry["id"],
                    "stream": stream,
                    "text": text,
                }
            )

    def _current_entry_locked(self, token: str) -> dict[str, Any] | None:
        for entry in reversed(self.history):
            if entry.get("_token") == token:
                return entry
        return None

    def _finish_locked(
        self,
        token: str,
        status: str,
        exit_code: int | None,
        cwd: str | None = None,
        note: str | None = None,
        ok_override: bool | None = None,
    ) -> None:
        if token != self.current_token:
            return
        entry = self._current_entry_locked(token)
        if entry is None:
            self.current_token = None
            return
        if cwd:
            try:
                p = Path(cwd.strip())
                if p.is_dir():
                    self.cwd = str(p.resolve())
                    entry["cwd"] = self.cwd
            except Exception:
                pass
        if note and not any(o.get("text") == note for o in entry.get("output", [])[-3:]):
            # Caller may have already appended the note (timeout/cancel).
            entry.setdefault("output", []).append({"stream": "system", "text": note})
        entry["status"] = status
        entry["exit_code"] = exit_code
        entry["ended_at"] = time.time()
        entry["ok"] = bool(ok_override) if ok_override is not None else status == "success"
        if note:
            entry["note"] = note
        self.current_token = None
        self._suppress_exit_token = None
        self._current_lines = set()
        fut = self._future
        self._future = None
        self._emit_threadsafe(
            {
                "type": "terminal_done",
                "id": entry["id"],
                "status": entry["status"],
                "exit_code": exit_code,
                "cwd": self.cwd,
                "note": note,
            }
        )
        self._emit_state()
        if fut is not None and not fut.done() and self._loop is not None:
            try:
                self._loop.call_soon_threadsafe(self._resolve_future, fut, self._result_from_entry(entry))
            except Exception:
                pass
        pending = getattr(self, "_pending_cfg", None)
        if pending and self.current_token is None:
            self._pending_cfg = None
            shell, cwd_cfg = pending
            self._apply_config_locked(shell, cwd_cfg)

    @staticmethod
    def _resolve_future(fut: asyncio.Future, value: dict[str, Any]) -> None:
        if not fut.done():
            fut.set_result(value)

    def _result_from_entry(self, entry: dict[str, Any], max_chars: int = 12000) -> dict[str, Any]:
        lines = entry.get("output") or []
        chunks: list[str] = []
        for item in lines:
            stream = item.get("stream")
            text = str(item.get("text") or "")
            if stream == "stderr":
                chunks.append(f"[stderr] {text}")
            else:
                chunks.append(text)
        raw = "\n".join(chunks).strip()
        truncated = False
        if len(raw) > max_chars:
            raw = raw[:max_chars] + "\n…（输出过长，已截断）"
            truncated = True
        status = entry.get("status") or "error"
        ok = bool(entry.get("ok")) and status == "success"
        cmd = str(entry.get("command") or "").strip()
        short = cmd.splitlines()[0] if cmd else ""
        if len(short) > 32:
            short = short[:31] + "…"
        exit_code = entry.get("exit_code")
        result: dict[str, Any] = {
            "ok": ok,
            "summary": f"终端：{short}" if short else "终端命令",
            "message": (
                f"命令执行成功（退出码 {exit_code}，当前目录 {entry.get('cwd') or self.cwd}）"
                if ok
                else (entry.get("note") or f"命令执行失败（退出码 {exit_code}）")
            ),
            "output": raw,
            "exit_code": exit_code,
            "cwd": entry.get("cwd") or self.cwd,
            "shell": entry.get("shell") or self.shell,
            "status": status,
            "terminal_id": entry.get("id"),
        }
        if truncated:
            result["truncated"] = True
        if not ok:
            last_err = ""
            for item in reversed(lines):
                if item.get("stream") in ("stderr", "system") and item.get("text"):
                    last_err = str(item.get("text"))
                    break
            if entry.get("note") or last_err:
                result["error"] = entry.get("note") or last_err
        return result

    # ------------------------------------------------------------ public actions
    async def run_command(self, command: Any, timeout: float = 90.0) -> dict[str, Any]:
        if not isinstance(command, str) or not command.strip():
            return {"ok": False, "error": "命令不能为空。"}
        command = command.replace("\x00", "").strip()
        if len(command) > MAX_COMMAND_CHARS:
            return {"ok": False, "error": f"命令过长（最多 {MAX_COMMAND_CHARS} 个字符）。"}
        try:
            timeout = float(timeout)
        except (TypeError, ValueError):
            timeout = 90.0
        timeout = max(1.0, min(1800.0, timeout))
        if self._run_lock.locked() or self.current_token is not None:
            return {"ok": False, "error": "终端正在执行上一条命令，请等待它结束或先停止。"}
        async with self._run_lock:
            if self._closed:
                return {"ok": False, "error": "终端已关闭。"}
            if self.current_token is not None:
                return {"ok": False, "error": "终端正在执行上一条命令，请等待它结束或先停止。"}
            loop = asyncio.get_running_loop()
            self._loop = loop
            try:
                await asyncio.to_thread(self._ensure_started)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                return {"ok": False, "error": f"无法启动终端：{exc}"}
            with self._lock:
                token = uuid.uuid4().hex[:12]
                self._seq += 1
                sentinel_token = token
                if self.shell == "powershell":
                    code = base64.b64encode(command.encode("utf-8")).decode("ascii")
                    # Stream output line-by-line (do not buffer the whole command
                    # in $__vc_lines) so long-running commands show progress live.
                    payload_line = (
                        "$global:LASTEXITCODE=0; $__vc=[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('"
                        + code
                        + "')); $__vc_ok=$true; try { Invoke-Expression $__vc 6>&1 2>&1 | Out-String -Stream | ForEach-Object { if ($null -ne $_ -and ([string]$_).Trim().Length -gt 0) { [Console]::Out.WriteLine([string]$_) } }; $__vc_ok=$? } catch { [Console]::Out.WriteLine('[error] ' + $_.Exception.Message); $__vc_ok=$false }; "
                        + "[Console]::Out.WriteLine(\"__VC_DONE_" + sentinel_token
                        + "__|$LASTEXITCODE|$($PWD.Path)|$__vc_ok\")\r\n"
                    )
                    sentinel_echo = ""
                else:
                    # CMD needs each input line terminated; the sentinel is a
                    # separate line so %errorlevel% reflects the last command.
                    body = command.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\r\n")
                    payload_line = body + "\r\n" + f"echo __VC_DONE_{sentinel_token}__ %errorlevel% %cd%\r\n"
                    sentinel_echo = ""
                entry = {
                    "id": f"t{self._seq}-{token[:6]}",
                    "command": command,
                    "shell": self.shell,
                    "cwd": self.cwd,
                    "started_at": time.time(),
                    "ended_at": None,
                    "status": "running",
                    "exit_code": None,
                    "output": [],
                    "ok": False,
                    "_token": token,
                    "_chars": 0,
                }
                self.history.append(entry)
                if len(self.history) > MAX_HISTORY:
                    self.history = self.history[-MAX_HISTORY:]
                self.current_token = token
                self._future = loop.create_future()
                self._current_lines = {ln.strip() for ln in command.splitlines() if ln.strip()}
                if sentinel_echo:
                    self._current_lines.add(sentinel_echo)
                try:
                    self._write_locked(payload_line)
                except Exception as exc:
                    note = f"无法向终端写入命令：{exc}"
                    self._append_locked(token, "system", note, emit=True)
                    self._finish_locked(token, "error", -1, note=note)
                self._emit_state()
                fut = self._future
            if fut is None:
                result = self._result_from_entry(entry)
                return result
            try:
                await asyncio.wait_for(asyncio.shield(fut), timeout=timeout)
            except asyncio.TimeoutError:
                note = f"命令超过 {int(timeout)} 秒仍未结束，已中止终端进程。"
                with self._lock:
                    if self.current_token == token:
                        self._append_locked(token, "system", note, emit=True)
                        self._suppress_exit_token = token
                        self._kill_process_locked()
                        self._finish_locked(token, "timeout", -1, note=note)
            except asyncio.CancelledError:
                # The caller was interrupted (e.g. user stopped the AI reply or
                # closed the socket). Kill the running command and clear the
                # busy flag so the terminal can never be left permanently stuck.
                with self._lock:
                    if self.current_token == token:
                        note = "命令已中断（调用方取消）。"
                        self._append_locked(token, "system", note, emit=True)
                        self._suppress_exit_token = token
                        self._kill_process_locked()
                        self._finish_locked(token, "cancelled", -1, note=note)
                raise
            result = self._result_from_entry(entry)
            return result

    async def cancel_current(self, reason: str = "已手动停止当前命令。") -> bool:
        with self._lock:
            token = self.current_token
            if token is None:
                return False
            self._append_locked(token, "system", reason, emit=True)
            self._suppress_exit_token = token
            self._kill_process_locked()
            self._finish_locked(token, "cancelled", -1, note=reason)
            return True

    async def set_shell(self, shell: Any) -> dict[str, Any]:
        shell_s = str(shell or "").strip().lower()
        if shell_s not in SHELLS:
            return {"ok": False, "error": "终端类型只支持 powershell 或 cmd。"}
        async with self._run_lock:
            if self.current_token is not None:
                return {"ok": False, "error": "请先等待或停止当前命令，再切换终端类型。"}
            with self._lock:
                if shell_s != self.shell:
                    self.shell = shell_s
                    self._kill_process_locked()
                self._emit_state()
                return {"ok": True, "state": self.snapshot(include_output=False)}

    async def clear_history(self) -> dict[str, Any]:
        if self.current_token is not None:
            return {"ok": False, "error": "命令运行中，暂时不能清空终端记录。"}
        with self._lock:
            self.history = []
            self._emit_state()
            return {"ok": True, "state": self.snapshot(include_output=False)}

    async def reset(self, cwd: str | None = None) -> dict[str, Any]:
        async with self._run_lock:
            with self._lock:
                if self.current_token is not None:
                    token = self.current_token
                    self._suppress_exit_token = token
                    self._kill_process_locked()
                    self._finish_locked(token, "cancelled", -1, note="终端已重置。")
                if cwd is not None:
                    self.cwd = self._resolve_cwd(cwd)
                self._emit_state()
                return {"ok": True, "state": self.snapshot(include_output=False)}

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        with self._lock:
            token = self.current_token
            if token is not None:
                self._suppress_exit_token = token
                self._finish_locked(token, "cancelled", -1, note="应用已退出，终端已关闭。")
            self._kill_process_locked()
