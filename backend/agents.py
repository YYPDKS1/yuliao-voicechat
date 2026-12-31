"""External coding-agent CLI integration for VoiceChat (2.8.0).

Supports headless invocation of popular agent CLIs (Codex CLI, DeepSeek
Harness / dsh, Claude Code, Gemini CLI, OpenCode, Qwen Code) plus arbitrary
custom command templates.  All agents are run as child processes with their
stdout streamed back to the renderer as ordinary chat deltas.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from terminal import strip_ansi

_ANSI_EXTRA_RE = re.compile(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class AgentError(RuntimeError):
    """User-facing external agent error."""


AGENT_PRESETS: list[dict[str, Any]] = [
    {
        "id": "dsh",
        "name": "DeepSeek Harness",
        "short_name": "Harness",
        "exe": "dsh",
        "description": "DeepSeek 开源的 Agent 运行时（dsh），以无头模式接管对话并直接执行任务（需 Node.js 24.9+）。",
        "install": "npm install -g @deepseek-ai/dsh",
        "docs": "https://github.com/deepseek-ai/deepseek-harness",
        "run_args": ["--profile", "headless", "{prompt}"],
        "version_args": ["--version"],
    },
    {
        "id": "codex",
        "name": "Codex CLI",
        "short_name": "Codex",
        "exe": "codex",
        "description": "OpenAI Codex 命令行 Agent，通过 codex exec 非交互执行任务。",
        "install": "npm install -g @openai/codex",
        "docs": "https://github.com/openai/codex",
        "run_args": ["exec", "--skip-git-repo-check", "{prompt}"],
        "version_args": ["--version"],
    },
    {
        "id": "claude",
        "name": "Claude Code",
        "short_name": "Claude",
        "exe": "claude",
        "description": "Anthropic Claude Code CLI，使用 -p 无头模式执行任务。",
        "install": "npm install -g @anthropic-ai/claude-code",
        "docs": "https://docs.anthropic.com/en/docs/claude-code",
        "run_args": ["-p", "{prompt}"],
        "version_args": ["--version"],
    },
    {
        "id": "gemini",
        "name": "Gemini CLI",
        "short_name": "Gemini",
        "exe": "gemini",
        "description": "Google Gemini 命令行 Agent，使用 -p 无头模式执行任务。",
        "install": "npm install -g @google/gemini-cli",
        "docs": "https://github.com/google-gemini/gemini-cli",
        "run_args": ["-p", "{prompt}"],
        "version_args": ["--version"],
    },
    {
        "id": "opencode",
        "name": "OpenCode",
        "short_name": "OpenCode",
        "exe": "opencode",
        "description": "开源终端编码 Agent，通过 opencode run 执行一次性任务。",
        "install": "npm install -g opencode-ai",
        "docs": "https://opencode.ai",
        "run_args": ["run", "{prompt}"],
        "version_args": ["--version"],
    },
    {
        "id": "qwen",
        "name": "Qwen Code",
        "short_name": "Qwen",
        "exe": "qwen",
        "description": "通义千问 Qwen Code CLI，使用 -p 无头模式执行任务。",
        "install": "npm install -g @qwen-code/qwen-code",
        "docs": "https://github.com/QwenLM/qwen-code",
        "run_args": ["-p", "{prompt}"],
        "version_args": ["--version"],
    },
    {
        "id": "custom",
        "name": "自定义 Agent",
        "short_name": "自定义",
        "exe": "",
        "description": "填写任意命令行工具，用 {prompt} 表示用户消息；不写占位符则自动追加到末尾。",
        "install": "",
        "docs": "",
        "run_args": [],
        "version_args": ["--version"],
    },
]

PRESET_BY_ID = {p["id"]: p for p in AGENT_PRESETS}


def extra_search_dirs() -> list[str]:
    """Directories commonly used by node / python / rust CLI installers."""
    home = Path.home()
    local = os.environ.get("LOCALAPPDATA") or str(home / "AppData" / "Local")
    roaming = os.environ.get("APPDATA") or str(home / "AppData" / "Roaming")
    candidates = [
        os.path.join(roaming, "npm"),
        os.path.join(local, "pnpm"),
        os.path.join(local, "Programs", "pnpm"),
        os.path.join(home, ".bun", "bin"),
        os.path.join(home, ".local", "bin"),
        os.path.join(home, ".cargo", "bin"),
        os.path.join(home, "go", "bin"),
        os.path.join(home, ".codex", "bin"),
        os.path.join(home, ".dsh", "bin"),
        os.path.join(local, "Programs", "codex"),
        os.path.join(local, "Programs", "dsh"),
        os.path.join(home, "scoop", "shims"),
        os.path.join(os.environ.get("ProgramData", r"C:\ProgramData"), "chocolatey", "bin"),
    ]
    # Keep directories that exist; order matters (user installs first).
    seen: list[str] = []
    for item in candidates:
        if item and os.path.isdir(item) and item not in seen:
            seen.append(item)
    return seen


def search_path(extra: list[str] | None = None) -> str:
    parts: list[str] = []
    for item in (extra or []):
        if item and item not in parts:
            parts.append(item)
    current = os.environ.get("PATH") or os.environ.get("Path") or ""
    for item in current.split(os.pathsep):
        if item and item not in parts:
            parts.append(item)
    for item in extra_search_dirs():
        if item not in parts:
            parts.append(item)
    return os.pathsep.join(parts)


def build_env(extra_dirs: list[str] | None = None) -> dict[str, str]:
    env = os.environ.copy()
    env["PATH"] = search_path(extra_dirs)
    if os.name == "nt":
        # Some tools look up the canonical spelling.
        env["Path"] = env["PATH"]
    env.setdefault("PYTHONIOENCODING", "utf-8")
    env.setdefault("PYTHONUTF8", "1")
    env.setdefault("NO_COLOR", "1")
    env.setdefault("FORCE_COLOR", "0")
    env.setdefault("TERM", "dumb")
    return env


def resolve_executable(name_or_path: str, extra_dirs: list[str] | None = None) -> str:
    """Resolve a command name or path to an executable, preferring PATH + common dirs."""
    raw = (name_or_path or "").strip().strip('"').strip("'")
    if not raw:
        return ""
    expanded = os.path.expandvars(os.path.expanduser(raw))
    if os.path.isabs(expanded) or os.sep in expanded or (os.altsep and os.altsep in expanded):
        if os.path.isfile(expanded):
            return os.path.abspath(expanded)
        found = shutil.which(expanded, path=search_path(extra_dirs))
        return os.path.abspath(found) if found else ""
    found = shutil.which(expanded, path=search_path(extra_dirs))
    return os.path.abspath(found) if found else ""


def decode_bytes(data: bytes) -> str:
    if not data:
        return ""
    for encoding in ("utf-8", "gb18030"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def clean_agent_text(text: str) -> str:
    cleaned = _ANSI_EXTRA_RE.sub("", text or "")
    return strip_ansi(cleaned)


def _version_of(exe_path: str, version_args: list[str], env: dict[str, str] | None = None) -> tuple[str, int]:
    try:
        proc = subprocess.run(
            [exe_path, *version_args],
            capture_output=True,
            timeout=8,
            env=env or build_env(),
            creationflags=CREATE_NO_WINDOW,
            cwd=str(Path.home()),
        )
    except (OSError, subprocess.TimeoutExpired):
        return "", -1
    raw = (proc.stdout or b"") + (b"\n" if proc.stdout and proc.stderr else b"") + (proc.stderr or b"")
    text = clean_agent_text(decode_bytes(raw)).strip()
    first = next((line.strip() for line in text.splitlines() if line.strip()), "")
    return first[:120], proc.returncode


def detect_agents(force_refresh: bool = False) -> list[dict[str, Any]]:
    """Detect which supported agent CLIs are available on this machine."""
    del force_refresh  # detection is cheap; version calls have an 8s timeout
    env = build_env()
    results: list[dict[str, Any]] = []
    for preset in AGENT_PRESETS:
        entry: dict[str, Any] = {
            "id": preset["id"],
            "name": preset["name"],
            "short_name": preset["short_name"],
            "description": preset["description"],
            "install": preset["install"],
            "docs": preset["docs"],
            "available": False,
            "path": "",
            "version": "",
            "command_preview": "",
            "custom": preset["id"] == "custom",
        }
        if preset["id"] == "custom":
            entry["available"] = False
            entry["version"] = ""
            results.append(entry)
            continue
        exe = resolve_executable(preset["exe"])
        if exe:
            version, _rc = _version_of(exe, preset["version_args"], env)
            entry["available"] = True
            entry["path"] = exe
            entry["version"] = version
            entry["command_preview"] = " ".join([exe, *preset["run_args"]]).replace("{prompt}", "…")
        else:
            entry["command_preview"] = " ".join([preset["exe"], *preset["run_args"]]).replace("{prompt}", "…")
        results.append(entry)
    return results


def split_command_template(template: str) -> list[str]:
    """Split a Windows-friendly command line template.

    Unlike shlex(posix=True), backslashes in Windows paths are preserved and
    surrounding quotes are stripped from each token.
    """
    text = (template or "").strip()
    if not text:
        return []
    import shlex

    try:
        raw_tokens = shlex.split(text, posix=False)
    except ValueError as exc:
        raise AgentError(f"自定义命令格式错误：{exc}") from exc
    tokens: list[str] = []
    for token in raw_tokens:
        tok = token.strip()
        if len(tok) >= 2 and tok[0] == tok[-1] and tok[0] in ('"', "'"):
            tok = tok[1:-1]
        if tok:
            tokens.append(tok)
    return tokens


def _parse_timeout(value: Any, default: int) -> int:
    try:
        return max(5, min(7200, int(float(value))))
    except (TypeError, ValueError):
        return default


def build_chat_command(
    engine: str,
    cfg: dict[str, Any],
    prompt: str,
) -> dict[str, Any]:
    """Build argv + cwd + env for one headless agent turn.

    Returns {"argv", "cwd", "env", "engine", "label", "timeout_sec"}.
    """
    engine = (engine or "").strip()
    preset = PRESET_BY_ID.get(engine)
    if not engine or preset is None:
        raise AgentError("未配置或未知的外部 Agent 引擎")
    extra_dirs = extra_search_dirs()
    env = build_env(extra_dirs)

    # Optional API-key injection for official CLIs when the user already saved
    # a matching provider key in VoiceChat; existing environment variables win.
    provider_id = str(cfg.get("provider") or "")
    api_key = str(cfg.get("api_key") or "").strip()
    if api_key and "api_key" in cfg:
        if engine == "dsh" and not env.get("DEEPSEEK_API_KEY") and provider_id == "deepseek":
            env["DEEPSEEK_API_KEY"] = api_key
        if engine == "codex" and not env.get("OPENAI_API_KEY") and provider_id == "openai":
            env["OPENAI_API_KEY"] = api_key
        if engine == "claude" and not env.get("ANTHROPIC_API_KEY") and provider_id == "anthropic":
            env["ANTHROPIC_API_KEY"] = api_key
        if engine == "gemini" and not env.get("GEMINI_API_KEY") and provider_id == "gemini":
            env["GEMINI_API_KEY"] = api_key

    workspace_raw = str(cfg.get("agent_workspace") or "").strip()
    if workspace_raw:
        cwd = Path(os.path.expandvars(os.path.expanduser(workspace_raw)))
        if not cwd.is_dir():
            raise AgentError(f"Agent 工作目录不存在：{workspace_raw}")
        cwd_str = str(cwd.resolve())
    else:
        cwd_str = str(Path.home())

    if engine == "custom":
        template = str(cfg.get("agent_command_custom") or "").strip()
        if not template:
            raise AgentError("请先在「Agent 与终端」设置中填写自定义命令")
        tokens = split_command_template(template)
        if not tokens:
            raise AgentError("自定义命令为空")
        exe = resolve_executable(tokens[0], extra_dirs)
        if not exe:
            raise AgentError(f"找不到可执行文件：{tokens[0]}")
        argv_tokens = [exe, *tokens[1:]]
        had_placeholder = False
        argv: list[str] = []
        for tok in argv_tokens:
            if "{prompt}" in tok:
                had_placeholder = True
                argv.append(tok.replace("{prompt}", prompt))
            else:
                argv.append(tok)
        if not had_placeholder:
            argv.append(prompt)
        label = "自定义 Agent"
        timeout_sec = _parse_timeout(cfg.get("agent_timeout_sec"), 600)
    else:
        exe = resolve_executable(preset["exe"], extra_dirs)
        if not exe:
            raise AgentError(
                f"未检测到 {preset['name']}，请先安装（{preset['install']}）或在设置中刷新检测"
            )
        argv = [exe]
        for arg in preset["run_args"]:
            argv.append(arg.replace("{prompt}", prompt))
        label = preset["name"]
        timeout_sec = _parse_timeout(cfg.get("agent_timeout_sec"), 600)

    return {
        "argv": argv,
        "cwd": cwd_str,
        "env": env,
        "engine": engine,
        "label": label,
        "timeout_sec": timeout_sec,
    }


def test_agent_connection(engine: str, cfg: dict[str, Any]) -> dict[str, Any]:
    """REST-facing connection check for the selected external agent."""
    engine = (engine or cfg.get("agent_engine") or "").strip()
    preset = PRESET_BY_ID.get(engine)
    if not engine or preset is None:
        return {"ok": False, "message": "未选择外部 Agent", "detail": ""}
    extra_dirs = extra_search_dirs()
    env = build_env(extra_dirs)
    started = time.time()
    if engine == "custom":
        template = str(cfg.get("agent_command_custom") or "").strip()
        if not template:
            return {"ok": False, "message": "请填写自定义命令模板", "detail": ""}
        try:
            tokens = split_command_template(template)
        except AgentError as exc:
            return {"ok": False, "message": str(exc), "detail": ""}
        exe = resolve_executable(tokens[0], extra_dirs) if tokens else ""
        if not exe:
            return {"ok": False, "message": f"找不到可执行文件：{tokens[0] if tokens else ''}", "detail": ""}
        version, _rc = _version_of(exe, ["--version"], env)
        return {
            "ok": True,
            "message": "自定义命令可用（仅检查可执行文件，未实际执行任务）",
            "detail": f"{exe} · {version}" if version else exe,
            "path": exe,
            "version": version,
            "elapsed_ms": int((time.time() - started) * 1000),
        }
    exe = resolve_executable(preset["exe"], extra_dirs)
    if not exe:
        return {
            "ok": False,
            "message": f"未检测到 {preset['name']}",
            "detail": f"安装命令：{preset['install']}" if preset["install"] else "",
            "path": "",
            "version": "",
            "elapsed_ms": int((time.time() - started) * 1000),
        }
    version, rc = _version_of(exe, preset["version_args"], env)
    if rc == 0:
        return {
            "ok": True,
            "message": f"{preset['name']} 可用",
            "detail": f"{exe} · {version}" if version else exe,
            "path": exe,
            "version": version,
            "elapsed_ms": int((time.time() - started) * 1000),
        }
    return {
        "ok": True,
        "message": f"{preset['name']} 已安装，但版本检测返回异常（可能仍需在终端登录/初始化）",
        "detail": version or f"退出码 {rc} · {exe}",
        "path": exe,
        "version": version,
        "elapsed_ms": int((time.time() - started) * 1000),
    }


def terminate_process_tree(proc: Any) -> None:
    """Best-effort terminate a subprocess and its children (Windows aware)."""
    if proc is None:
        return
    pid = getattr(proc, "pid", None)
    if os.name == "nt" and pid:
        try:
            subprocess.run(
                ["taskkill", "/PID", str(pid), "/T", "/F"],
                capture_output=True,
                timeout=8,
                creationflags=CREATE_NO_WINDOW,
            )
        except Exception:
            pass
    try:
        if getattr(proc, "returncode", None) is None:
            proc.kill()
    except Exception:
        pass
