"""Structure-first Windows UI Automation observation and semantic actions.

Inspired by DSH computer-use ("accessibility tree first, invoke/setValue before
synthetic mouse/keyboard, opaque snapshot refs with stale protection").

All COM/UIA calls run on one dedicated MTA worker thread so cached control
objects stay valid across observe/action calls from asyncio worker threads.
Any failure degrades gracefully: callers fall back to screenshot + coordinates.
"""
from __future__ import annotations

import ctypes
import hashlib
import json
import queue
import re
import sys
import threading
import time
from concurrent.futures import Future
from typing import Any

IS_WINDOWS = sys.platform == "win32"
_IMPORT_ERR = ""
_auto = None
if IS_WINDOWS:
    try:
        import uiautomation as _auto  # type: ignore
    except Exception as exc:  # pragma: no cover - optional dependency
        _IMPORT_ERR = str(exc)

# Roles exposed to the model. Values are short names without the "Control" suffix.
ACTIONABLE_ROLES = {
    "Button",
    "MenuItem",
    "SplitButton",
    "TabItem",
    "Edit",
    "Document",
    "ComboBox",
    "CheckBox",
    "RadioButton",
    "ListItem",
    "TreeItem",
    "Hyperlink",
    "Slider",
    "Spinner",
    "DataItem",
    "ToggleButton",
}
INPUT_ROLES = {"Edit", "Document", "ComboBox"}
CHROME_NAMES = {
    "最小化",
    "最大化",
    "还原",
    "关闭",
    "搜索标签页",
    "新建标签页",
    "关闭标签页",
    "系统",
    "Minimize",
    "Maximize",
    "Restore",
    "Close",
}
SKIP_WINDOW_CLASSES = {
    "Progman",
    "WorkerW",
    "Shell_TrayWnd",
    "Shell_SecondaryTrayWnd",
    "Windows.UI.Core.CoreWindow",
    "NarratorHelperWindow",
}
MAX_SCAN_NODES = 1800
DEFAULT_MAX_ELEMENTS = 60
MAX_ELEMENTS_LIMIT = 100
SNAPSHOT_TTL_SEC = 45.0


def available() -> bool:
    return bool(IS_WINDOWS and _auto is not None)


def unavailable_reason() -> str:
    if not IS_WINDOWS:
        return "仅支持 Windows"
    if _auto is None:
        return f"UI Automation 组件未安装或加载失败：{_IMPORT_ERR or '未知错误'}"
    return ""


def _sanitize(raw: Any, max_len: int = 48) -> str:
    if not isinstance(raw, str):
        return ""
    chars: list[str] = []
    for ch in raw:
        code = ord(ch)
        if 0xE000 <= code <= 0xF8FF:
            continue
        if code < 32 or code == 0x7F:
            chars.append(" ")
        else:
            chars.append(ch)
    text = re.sub(r"\s+", " ", "".join(chars)).strip()
    if len(text) > max_len:
        text = text[: max_len - 1] + "…"
    return text


def _as_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except Exception:
        return default


def _rect_tuple(rect: Any) -> tuple[int, int, int, int] | None:
    try:
        left, top, right, bottom = int(rect.left), int(rect.top), int(rect.right), int(rect.bottom)
    except Exception:
        return None
    if right - left < 2 or bottom - top < 2:
        return None
    return left, top, right, bottom


def _intersects(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> bool:
    return a[0] < b[2] and a[2] > b[0] and a[1] < b[3] and a[3] > b[1]


def _norm_ref(ref: Any) -> str:
    if isinstance(ref, int):
        return f"e{ref}"
    text = str(ref or "").strip().lower()
    if text.startswith("#"):
        text = text[1:]
    if text.isdigit():
        text = "e" + text
    return text


class _Win32ProcessInfo:
    """Small ctypes helper for foreground hwnd / process image basename."""

    def __init__(self) -> None:
        self.kernel32 = ctypes.WinDLL("kernel32", use_last_error=True) if IS_WINDOWS else None
        self.user32 = ctypes.WinDLL("user32", use_last_error=True) if IS_WINDOWS else None
        if self.kernel32 is not None:
            self.kernel32.OpenProcess.restype = ctypes.c_void_p
            self.kernel32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
            self.kernel32.QueryFullProcessImageNameW.argtypes = [
                ctypes.c_void_p,
                ctypes.c_uint32,
                ctypes.c_wchar_p,
                ctypes.POINTER(ctypes.c_uint32),
            ]
            self.kernel32.QueryFullProcessImageNameW.restype = ctypes.c_int
            self.kernel32.CloseHandle.argtypes = [ctypes.c_void_p]

    def foreground_hwnd(self) -> int:
        if self.user32 is None:
            return 0
        try:
            return int(self.user32.GetForegroundWindow() or 0)
        except Exception:
            return 0

    def process_name(self, pid: int) -> str:
        if self.kernel32 is None or not pid:
            return ""
        handle = None
        try:
            handle = self.kernel32.OpenProcess(0x1000, 0, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
            if not handle:
                return ""
            size = ctypes.c_uint32(1024)
            buf = ctypes.create_unicode_buffer(1024)
            if not self.kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
                return ""
            path = buf.value.replace("/", "\\")
            return path.rsplit("\\", 1)[-1].lower()
        except Exception:
            return ""
        finally:
            if handle:
                try:
                    self.kernel32.CloseHandle(handle)
                except Exception:
                    pass


class _UiaWorker:
    """Dedicated daemon thread that owns all UI Automation COM objects."""

    def __init__(self) -> None:
        self._queue: "queue.Queue[Any]" = queue.Queue()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    def _run(self) -> None:
        try:
            if _auto is not None:
                _auto.InitializeUIAutomationInCurrentThread()
        except Exception:
            pass
        while True:
            item = self._queue.get()
            if item is None:
                break
            fn, args, fut = item
            if not fut.set_running_or_notify_cancel():
                continue
            try:
                fut.set_result(fn(*args))
            except BaseException as exc:  # propagate to caller
                fut.set_exception(exc)
        try:
            if _auto is not None:
                _auto.UninitializeUIAutomationInCurrentThread()
        except Exception:
            pass

    def submit(self, fn: Any, *args: Any, timeout: float = 4.0) -> Any:
        with self._lock:
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._run, name="uia-worker", daemon=True)
                self._thread.start()
        fut: Future = Future()
        self._queue.put((fn, args, fut))
        return fut.result(timeout=timeout)


class UIAEngine:
    """Serializable facade around UI Automation snapshots + semantic actions."""

    def __init__(self) -> None:
        if not available():
            raise RuntimeError(unavailable_reason() or "UI Automation 不可用")
        self._worker = _UiaWorker()
        self._win32 = _Win32ProcessInfo()
        self._lock = threading.Lock()
        self._seq = 0
        self._ref_seq = 0
        self._snapshot: dict[str, Any] | None = None

    # ------------------------------------------------------------ public API
    def observe(
        self,
        window: str | None = None,
        query: str | None = None,
        max_elements: Any = DEFAULT_MAX_ELEMENTS,
        frame: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            return self._worker.submit(
                self._observe_impl,
                window,
                query,
                max_elements,
                dict(frame) if isinstance(frame, dict) else None,
            )

    def click_ref(self, ref: Any, button: str = "left", clicks: int = 1, semantic: bool = True) -> dict[str, Any]:
        with self._lock:
            return self._worker.submit(self._click_ref_impl, ref, button, clicks, semantic)

    def set_value_ref(self, ref: Any, text: str) -> dict[str, Any]:
        with self._lock:
            return self._worker.submit(self._set_value_ref_impl, ref, text)

    # ------------------------------------------------------------ internals
    def _frame_map(self, frame: dict[str, Any] | None) -> tuple[float, float, int, int, int, int]:
        """Returns (scale_x_to_shot, scale_y_to_shot, left, top, shot_w, shot_h)."""
        if not frame:
            return 1.0, 1.0, 0, 0, 0, 0
        left = _as_int(frame.get("left"), 0)
        top = _as_int(frame.get("top"), 0)
        phys_w = max(1, _as_int(frame.get("phys_w"), 1))
        phys_h = max(1, _as_int(frame.get("phys_h"), 1))
        shot_w = max(1, _as_int(frame.get("shot_w"), phys_w))
        shot_h = max(1, _as_int(frame.get("shot_h"), phys_h))
        return shot_w / phys_w, shot_h / phys_h, left, top, shot_w, shot_h

    def _to_shot(
        self, px: float, py: float, fmap: tuple[float, float, int, int, int, int]
    ) -> tuple[int, int, bool]:
        sx, sy, left, top, shot_w, shot_h = fmap
        fx = (px - left) * sx
        fy = (py - top) * sy
        on_screen = 0 <= fx <= shot_w - 1 and 0 <= fy <= shot_h - 1
        if shot_w and shot_h:
            fx = min(max(fx, 0), shot_w - 1)
            fy = min(max(fy, 0), shot_h - 1)
        return int(round(fx)), int(round(fy)), on_screen

    def _list_windows(self) -> list[dict[str, Any]]:
        root = _auto.GetRootControl()
        fg = self._win32.foreground_hwnd()
        out: list[dict[str, Any]] = []
        for ctrl in root.GetChildren():
            try:
                if ctrl.ControlTypeName != "WindowControl":
                    continue
                rect = _rect_tuple(ctrl.BoundingRectangle)
                if not rect:
                    continue
                if rect[2] - rect[0] < 80 or rect[3] - rect[1] < 60:
                    continue
                try:
                    if ctrl.IsOffscreen:
                        continue
                except Exception:
                    pass
                cls = str(ctrl.ClassName or "")
                if cls in SKIP_WINDOW_CLASSES:
                    continue
                title = _sanitize(ctrl.Name, 120)
                hwnd = _as_int(ctrl.NativeWindowHandle, 0)
                if not hwnd:
                    continue
                if not title and cls in SKIP_WINDOW_CLASSES:
                    continue
                pid = _as_int(ctrl.ProcessId, 0)
                out.append(
                    {
                        "control": ctrl,
                        "title": title or f"未命名窗口 ({cls})",
                        "class": cls,
                        "hwnd": hwnd,
                        "pid": pid,
                        "process": self._win32.process_name(pid),
                        "rect": rect,
                        "is_foreground": hwnd == fg,
                    }
                )
            except Exception:
                continue
        return out

    def _pick_window(self, window: str | None) -> tuple[dict[str, Any] | None, str]:
        candidates = self._list_windows()
        if not candidates:
            return None, "没有检测到可见的顶层窗口。"
        keyword = str(window or "").strip()
        if keyword:
            needle = keyword.casefold()
            matches = [
                w
                for w in candidates
                if needle in str(w["title"]).casefold() or needle in str(w["process"]).casefold()
            ]
            if not matches:
                sample = "、".join(str(w["title"])[:26] for w in candidates[:6]) or "无"
                return None, f"没有找到标题或进程包含「{keyword}」的窗口。当前窗口：{sample}"
            # Exact title/process wins; otherwise prefer the foreground match (important
            # when an app like Notepad has several windows or restored tabs).
            exact = [w for w in matches if str(w["title"]).casefold() == needle or str(w["process"]).casefold() == needle]
            if exact:
                fg_exact = [w for w in exact if w.get("is_foreground")]
                return (fg_exact or exact)[0], ""
            fg_match = [w for w in matches if w.get("is_foreground")]
            return (fg_match or matches)[0], ""
        fg_hwnd = self._win32.foreground_hwnd()
        for w in candidates:
            if w["hwnd"] == fg_hwnd:
                return w, ""
        # Foreground window not found among root children (e.g. popup/dialog):
        # try to anchor on the UIA control of the foreground handle.
        if fg_hwnd:
            try:
                ctrl = _auto.ControlFromHandle(fg_hwnd)
                if ctrl is not None:
                    top = ctrl.GetTopLevelControl()
                    rect = _rect_tuple(top.BoundingRectangle)
                    if rect:
                        pid = _as_int(top.ProcessId, 0)
                        title = _sanitize(top.Name, 120) or str(top.ClassName or "未命名窗口")
                        return (
                            {
                                "control": top,
                                "title": title,
                                "class": str(top.ClassName or ""),
                                "hwnd": _as_int(top.NativeWindowHandle, fg_hwnd),
                                "pid": pid,
                                "process": self._win32.process_name(pid),
                                "rect": rect,
                                "is_foreground": True,
                            },
                            "",
                        )
            except Exception:
                pass
        return candidates[0], ""

    def _public_window(self, info: dict[str, Any]) -> dict[str, Any]:
        l, t, r, b = info["rect"]
        return {
            "title": info["title"],
            "process": info.get("process", ""),
            "class": info.get("class", ""),
            "hwnd": info.get("hwnd", 0),
            "pid": info.get("pid", 0),
            "rect": [l, t, r, b],
            "foreground": bool(info.get("is_foreground")),
        }

    def _observe_impl(
        self,
        window: str | None,
        query: str | None,
        max_elements: Any,
        frame: dict[str, Any] | None,
    ) -> dict[str, Any]:
        t0 = time.perf_counter()
        win, err = self._pick_window(window)
        if win is None:
            return {"ok": False, "error": err or "未找到可观察的窗口。"}
        try:
            limit = _as_int(max_elements, DEFAULT_MAX_ELEMENTS)
        except Exception:
            limit = DEFAULT_MAX_ELEMENTS
        limit = max(10, min(MAX_ELEMENTS_LIMIT, limit))
        win_ctrl = win["control"]
        wl, wt, wr, wb = win["rect"]
        wrect = (wl, wt, wr, wb)
        fmap = self._frame_map(frame)
        top_strip_bottom = wt + 52

        interactive: list[dict[str, Any]] = []
        texts: list[dict[str, Any]] = []
        seen_inter: set[tuple[Any, ...]] = set()
        seen_text: set[tuple[str, tuple[int, int, int, int]]] = set()
        scanned = 0

        stack: list[tuple[Any, int]] = [(win_ctrl, 0)]
        while stack and scanned < MAX_SCAN_NODES and len(interactive) < limit * 2:
            ctrl, depth = stack.pop()
            scanned += 1
            try:
                children = ctrl.GetChildren()
            except Exception:
                children = []
            if depth < 10 and children:
                for child in reversed(children):
                    stack.append((child, depth + 1))
            try:
                ct = str(ctrl.ControlTypeName or "")
            except Exception:
                continue
            role = ct[:-7] if ct.endswith("Control") else ct
            if role not in ACTIONABLE_ROLES and role != "Text":
                continue
            rect = _rect_tuple(ctrl.BoundingRectangle)
            if not rect or not _intersects(rect, wrect):
                continue
            try:
                if ctrl.IsOffscreen:
                    continue
            except Exception:
                pass
            l, t, r, b = rect
            try:
                raw_name = ctrl.Name
            except Exception:
                raw_name = ""
            try:
                aid = str(ctrl.AutomationId or "")
            except Exception:
                aid = ""
            name = _sanitize(raw_name, 48)
            if not name and aid and role != "Text":
                name = _sanitize(aid, 32)
            if not name:
                continue
            if name in CHROME_NAMES and b <= top_strip_bottom:
                continue
            if role == "Text":
                tn = _sanitize(raw_name, 60)
                if not tn:
                    continue
                key = (tn, rect)
                if key in seen_text or len(texts) >= 24:
                    continue
                seen_text.add(key)
                tcx, tcy = (l + r) // 2, (t + b) // 2
                tsx, tsy, ton = self._to_shot(tcx, tcy, fmap)
                texts.append(
                    {
                        "role": "Text",
                        "name": tn,
                        "rect": rect,
                        "center_phys": (tcx, tcy),
                        "shot_x": tsx,
                        "shot_y": tsy,
                        "on_screen": ton,
                        "enabled": True,
                        "focused": False,
                        "value": "",
                        "password": False,
                        "readonly": True,
                    }
                )
                continue
            if role not in ACTIONABLE_ROLES:
                continue
            key = (role, name, rect)
            collapse_key = (name, rect)
            if key in seen_inter or collapse_key in seen_inter:
                continue
            seen_inter.add(key)
            seen_inter.add(collapse_key)
            try:
                enabled = bool(ctrl.IsEnabled)
            except Exception:
                enabled = True
            try:
                focused = bool(ctrl.HasKeyboardFocus)
            except Exception:
                focused = False
            value = ""
            password = False
            readonly = False
            if role in INPUT_ROLES:
                try:
                    vp = ctrl.GetValuePattern()
                except Exception:
                    vp = None
                if vp is not None:
                    try:
                        value = str(vp.Value or "")
                    except Exception:
                        value = ""
                    try:
                        readonly = bool(vp.IsReadOnly)
                    except Exception:
                        readonly = False
                    try:
                        password = bool(ctrl.IsPassword)
                    except Exception:
                        password = False
                if password:
                    value = ""
            cx = (l + r) // 2
            cy = (t + b) // 2
            sx, sy, on_screen = self._to_shot(cx, cy, fmap)
            interactive.append(
                {
                    "role": role,
                    "name": name,
                    "rect": rect,
                    "center_phys": (cx, cy),
                    "shot_x": sx,
                    "shot_y": sy,
                    "on_screen": on_screen,
                    "enabled": enabled,
                    "focused": focused,
                    "value": value,
                    "password": password,
                    "readonly": readonly,
                    "aid": aid,
                    "control": ctrl,
                }
            )

        quiet_items: list[dict[str, Any]] = list(interactive)
        if len(interactive) < 8:
            inter_rects = {it["rect"] for it in interactive}
            added_texts = 0
            for it in texts:
                if it["rect"] in inter_rects:
                    continue
                quiet_items.append(it)
                added_texts += 1
                if added_texts >= 10:
                    break

        meaningful = [it for it in interactive if it.get("role") not in ("TabItem",)]
        has_input = any(it.get("role") in INPUT_ROLES for it in interactive)
        rich = len(meaningful) >= 5 or (has_input and len(meaningful) >= 3)

        # Stable signature over the full discovered tree (ignore transient focus flag).
        sig_payload = [
            win["hwnd"],
            win["title"],
            [(it.get("role"), it.get("name"), it.get("rect"), it.get("enabled"), it.get("value", "")[:24]) for it in quiet_items[:80]],
        ]
        signature = hashlib.sha1(json.dumps(sig_payload, ensure_ascii=False, default=str).encode("utf-8")).hexdigest()[:16]

        # Query filtering happens before refs are assigned so refs always match shown lines.
        q = _sanitize(query, 30).casefold() if query else ""
        if q:
            shown = [
                it
                for it in quiet_items
                if q in it["name"].casefold() or q in str(it.get("role", "")).casefold()
            ]
        else:
            shown = quiet_items
        truncated = len(shown) > limit
        shown = shown[:limit]

        # Assign fresh, globally unique refs so refs copied from an older snapshot
        # are always rejected as stale even if the layout/order is unchanged.
        self._seq += 1
        sid = f"s{self._seq}"
        by_ref: dict[str, dict[str, Any]] = {}
        lines: list[str] = []
        for it in shown:
            self._ref_seq += 1
            ref = f"e{self._ref_seq}"
            item = dict(it)
            item["ref"] = ref
            item["snapshot_id"] = sid
            item["window_hwnd"] = win["hwnd"]
            item["window_title"] = win["title"]
            by_ref[ref] = item
            role = item["role"]
            sx, sy = item.get("shot_x", 0), item.get("shot_y", 0)
            line = f'{ref} {role} "{item["name"]}" @({sx},{sy})'
            flags: list[str] = []
            if not item.get("enabled", True):
                flags.append("不可用")
            if item.get("focused"):
                flags.append("已聚焦")
            if item.get("password"):
                flags.append("密码")
            elif item.get("role") in INPUT_ROLES and item.get("value"):
                preview = _sanitize(str(item.get("value")), 40)
                flags.append(f'当前值="{preview}"')
            if flags:
                line += " " + " ".join(flags)
            lines.append(line)
        if truncated:
            lines.append(f"…（仅显示前 {limit} 个元素，可用 observe 的 query 过滤）")

        self._snapshot = {
            "id": sid,
            "created": time.monotonic(),
            "elements": by_ref,
            "window": win,
            "signature": signature,
        }
        win_meta = self._public_window(win)
        header = (
            f'窗口「{win["title"]}」（{win.get("process") or win.get("class") or "未知进程"}，'
            f'{"前台" if win.get("is_foreground") else "后台"}，'
            f"{wr - wl}×{wb - wt}）"
        )
        if q:
            header += f"，筛选「{query}」"
        tree_text = "\n".join(lines) if lines else "（没有可交互元素）"
        elapsed_ms = int(round((time.perf_counter() - t0) * 1000))
        return {
            "ok": True,
            "summary": f'观察「{win["title"][:24]}」（{len(shown)} 个元素）',
            "message": header + "\n" + tree_text,
            "window": win_meta,
            "snapshot_id": sid,
            "tree_text": tree_text,
            "header": header,
            "element_count": len(shown),
            "rich": rich,
            "signature": signature,
            "truncated": truncated,
            "observed_ms": elapsed_ms,
        }

    def _lookup_ref(self, ref: Any) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        r = _norm_ref(ref)
        snap = self._snapshot
        if not snap or not r:
            return None, {"ok": False, "code": "STALE_REF", "error": "当前没有可用的元素引用，请先调用 observe 观察界面。"}
        if time.monotonic() - float(snap.get("created") or 0) > SNAPSHOT_TTL_SEC:
            return None, {"ok": False, "code": "STALE_REF", "error": "元素引用已过期，请重新观察当前界面后再操作。"}
        item = snap["elements"].get(r)
        if item is None:
            return None, {"ok": False, "code": "STALE_REF", "error": f"元素引用 {r} 不存在或已失效，请以最新观察到的界面引用为准。"}
        return item, None

    def _public_element(self, item: dict[str, Any]) -> dict[str, Any]:
        return {
            "ref": item.get("ref"),
            "role": item.get("role"),
            "name": item.get("name"),
            "x": item.get("shot_x"),
            "y": item.get("shot_y"),
            "on_screen": bool(item.get("on_screen")),
            "enabled": bool(item.get("enabled", True)),
            "window_hwnd": item.get("window_hwnd"),
            "window_title": item.get("window_title"),
        }

    def _click_ref_impl(self, ref: Any, button: str, clicks: int, semantic: bool) -> dict[str, Any]:
        item, err = self._lookup_ref(ref)
        if item is None:
            return err or {"ok": False, "error": "元素引用无效。"}
        info = self._public_element(item)
        if not item.get("enabled", True):
            return {"ok": False, "code": "ELEMENT_DISABLED", "error": f'元素「{item.get("name")}」当前不可用（已禁用）。'}
        if not semantic or button != "left" or clicks != 1:
            if not item.get("on_screen"):
                return {
                    "ok": False,
                    "code": "ELEMENT_OFFSCREEN",
                    "error": f'元素「{item.get("name")}」当前不在可见屏幕范围内，请先滚动或重新观察界面。',
                }
            return {"ok": False, "fallback": True, "element": info}
        ctrl = item.get("control")
        role = item.get("role")
        methods: list[tuple[str, Any]] = []
        if role in ("Button", "MenuItem", "SplitButton", "Hyperlink"):
            methods.extend([("invoke", "GetInvokePattern"), ("toggle", "GetTogglePattern"), ("select", "GetSelectionItemPattern")])
            if role == "MenuItem":
                methods.insert(1, ("expand", "GetExpandCollapsePattern"))
        elif role in ("TabItem", "ListItem", "RadioButton", "DataItem", "TreeItem"):
            methods.extend([("select", "GetSelectionItemPattern"), ("invoke", "GetInvokePattern"), ("toggle", "GetTogglePattern")])
        elif role == "CheckBox":
            methods.extend([("toggle", "GetTogglePattern"), ("invoke", "GetInvokePattern"), ("select", "GetSelectionItemPattern")])
        elif role in ("Slider", "Spinner"):
            methods.append(("invoke", "GetInvokePattern"))
        for method, getter in methods:
            try:
                pattern = getattr(ctrl, getter)()
            except Exception:
                pattern = None
            if pattern is None:
                continue
            try:
                ok = False
                if method == "invoke":
                    ok = bool(pattern.Invoke(waitTime=0.03))
                elif method == "select":
                    ok = bool(pattern.Select(waitTime=0.03))
                elif method == "toggle":
                    ok = bool(pattern.Toggle(waitTime=0.03))
                elif method == "expand":
                    try:
                        state = pattern.ExpandCollapseState
                    except Exception:
                        state = 0
                    if state == 1:  # already expanded -> collapse? avoid; treat as done
                        ok = True
                    else:
                        ok = bool(pattern.Expand(waitTime=0.03))
                if ok:
                    return {
                        "ok": True,
                        "method": method,
                        "element": info,
                        "message": f'已通过 {method} 操作元素 {info["ref"]} {info["role"]}「{info["name"]}」。',
                        "summary": f'{info["role"]}「{info["name"]}」',
                    }
            except Exception:
                continue
        if not item.get("on_screen"):
            return {
                "ok": False,
                "code": "ELEMENT_OFFSCREEN",
                "error": f'元素「{item.get("name")}」当前不在可见屏幕范围内，可尝试调用 observe 或滚动后再操作。',
            }
        return {"ok": False, "fallback": True, "element": info, "method": "mouse"}

    def _set_value_ref_impl(self, ref: Any, text: str) -> dict[str, Any]:
        item, err = self._lookup_ref(ref)
        if item is None:
            return err or {"ok": False, "error": "元素引用无效。"}
        info = self._public_element(item)
        if not item.get("enabled", True):
            return {"ok": False, "code": "ELEMENT_DISABLED", "error": f'元素「{item.get("name")}」当前不可用（已禁用）。'}
        if item.get("role") not in INPUT_ROLES or item.get("readonly") or item.get("password"):
            fallback = bool(item.get("on_screen"))
            if not fallback:
                return {"ok": False, "error": f'元素「{item.get("name")}」不是可编辑输入框。'}
            return {"ok": False, "fallback": True, "element": info, "had_value": False}
        ctrl = item.get("control")
        try:
            vp = ctrl.GetValuePattern()
        except Exception:
            vp = None
        if vp is None:
            if item.get("on_screen"):
                return {"ok": False, "fallback": True, "element": info, "had_value": bool(item.get("value"))}
            return {"ok": False, "error": f'元素「{item.get("name")}」不支持直接写入，且不在屏幕范围内。'}
        had_value = False
        try:
            had_value = bool(str(vp.Value or ""))
        except Exception:
            had_value = bool(item.get("value"))
        try:
            ok = bool(vp.SetValue(text, waitTime=0.03))
        except Exception:
            ok = False
        if ok:
            try:
                readback = str(vp.Value or "")
            except Exception:
                readback = text
            if readback == text or readback.rstrip("\r\n") == text.rstrip("\r\n"):
                return {
                    "ok": True,
                    "method": "value",
                    "element": info,
                    "message": f'已把文字写入输入框 {info["ref"]}「{info["name"]}」（{len(text)} 个字符）。',
                    "summary": f'填写「{info["name"]}」',
                }
        if not item.get("on_screen"):
            return {"ok": False, "error": f'元素「{item.get("name")}」无法直接写入且不在屏幕范围内。'}
        return {"ok": False, "fallback": True, "element": info, "had_value": had_value}
