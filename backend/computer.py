"""Windows desktop perception and input control for DeepSeek computer mode.

Everything here runs locally inside the bundled backend process.  Screenshots
are captured with Pillow/GDI and input is injected through Win32 ``SendInput`` /
``mouse_event`` / ``keybd_event`` so no extra native dependency is required.
"""

from __future__ import annotations

import base64
import ctypes
import io
import json
import os
import re
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

IS_WINDOWS = os.name == "nt"
_DPI_READY = False

# Multi-mouse: exactly one primary mouse plus up to 39 virtual sub-mice.
MAX_MOUSE_CHANNELS = 40
MAX_SUB_MICE = MAX_MOUSE_CHANNELS - 1
MAIN_MOUSE_ID = "main"
MOUSE_COLORS = [
    "#2563eb",
    "#dc2626",
    "#059669",
    "#d97706",
    "#7c3aed",
    "#0891b2",
    "#db2777",
    "#65a30d",
    "#ea580c",
    "#4f46e5",
]


class _MouseCancelled(Exception):
    pass


def normalize_mouse_id(value: Any = None) -> str:
    """Map user/model mouse references to ``main`` or ``sub-1..sub-39``."""
    if value is None:
        return MAIN_MOUSE_ID
    if isinstance(value, bool):
        raise ValueError("mouse 通道只能是 main（主鼠标）或 sub-1 到 sub-39（子鼠标）。")
    if isinstance(value, int):
        if value == 0:
            return MAIN_MOUSE_ID
        if 1 <= value <= MAX_SUB_MICE:
            return f"sub-{value}"
        raise ValueError(f"mouse 通道超出范围：最多 40 路（1 个主鼠标 + {MAX_SUB_MICE} 个子鼠标）。")
    text = str(value).strip().lower()
    if not text or text in ("main", "primary", "master", "主鼠标", "mouse-0", "m0", "0"):
        return MAIN_MOUSE_ID
    m = re.fullmatch(r"(?:sub[-_ ]?|子鼠标\s*|m)(\d+)", text)
    if m:
        idx = int(m.group(1))
        if 1 <= idx <= MAX_SUB_MICE:
            return f"sub-{idx}"
        raise ValueError(f"子鼠标编号必须在 1 到 {MAX_SUB_MICE} 之间（总通道数最多 {MAX_MOUSE_CHANNELS} 路）。")
    raise ValueError("mouse 通道只能是 main（主鼠标）或 sub-1 到 sub-39（子鼠标）。")


def mouse_label(mouse_id: str) -> str:
    if mouse_id == MAIN_MOUSE_ID:
        return "主鼠标"
    return f"子鼠标 {mouse_id.split('-', 1)[1]}"


def mouse_color(mouse_id: str) -> str:
    if mouse_id == MAIN_MOUSE_ID:
        return "#111111"
    idx = max(0, int(mouse_id.split("-", 1)[1]) - 1)
    return MOUSE_COLORS[idx % len(MOUSE_COLORS)]


@dataclass
class MouseChannel:
    id: str
    index: int
    role: str
    label: str
    color: str
    x: float = 0.5
    y: float = 0.5
    busy: bool = False
    pressed: set[str] = field(default_factory=set)
    last_action: str = ""
    updated_at: float = 0.0

    def snapshot(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "index": self.index,
            "role": self.role,
            "label": self.label,
            "color": self.color,
            "x": round(float(self.x), 1),
            "y": round(float(self.y), 1),
            "busy": bool(self.busy),
            "pressed": sorted(self.pressed),
            "lastAction": self.last_action,
            "updatedAt": round(float(self.updated_at or time.time()), 2),
        }

# ---------------------------------------------------------------------------
# Win32 constants / structures (only meaningful on Windows)
# ---------------------------------------------------------------------------
if IS_WINDOWS:
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32

    ULONG_PTR = ctypes.c_size_t
    INPUT_MOUSE = 0
    INPUT_KEYBOARD = 1

    KEYEVENTF_EXTENDEDKEY = 0x0001
    KEYEVENTF_KEYUP = 0x0002
    KEYEVENTF_UNICODE = 0x0004

    MOUSEEVENTF_LEFTDOWN = 0x0002
    MOUSEEVENTF_LEFTUP = 0x0004
    MOUSEEVENTF_RIGHTDOWN = 0x0008
    MOUSEEVENTF_RIGHTUP = 0x0010
    MOUSEEVENTF_MIDDLEDOWN = 0x0020
    MOUSEEVENTF_MIDDLEUP = 0x0040
    MOUSEEVENTF_WHEEL = 0x0800

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ("wVk", wintypes.WORD),
            ("wScan", wintypes.WORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ULONG_PTR),
        ]

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [
            ("dx", wintypes.LONG),
            ("dy", wintypes.LONG),
            ("mouseData", wintypes.DWORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ULONG_PTR),
        ]

    class INPUT_UNION(ctypes.Union):
        _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]

    class INPUT(ctypes.Structure):
        _anonymous_ = ("u",)
        _fields_ = [("type", wintypes.DWORD), ("u", INPUT_UNION)]

    user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
    user32.SendInput.restype = wintypes.UINT

    class MONITORINFOEXW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("rcMonitor", wintypes.RECT),
            ("rcWork", wintypes.RECT),
            ("dwFlags", wintypes.DWORD),
            ("szDevice", wintypes.WCHAR * 32),
        ]

    MonitorEnumProc = ctypes.WINFUNCTYPE(
        ctypes.c_bool,
        wintypes.HMONITOR,
        wintypes.HDC,
        ctypes.POINTER(wintypes.RECT),
        wintypes.LPARAM,
    )
    EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)

    def _ensure_dpi_aware() -> None:
        global _DPI_READY
        if _DPI_READY:
            return
        _DPI_READY = True
        try:
            # PER_MONITOR_AWARE_V2 keeps screen capture and SetCursorPos in the
            # same physical-pixel coordinate space.
            user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        except Exception:
            try:
                ctypes.windll.shcore.SetProcessDpiAwareness(2)
            except Exception:
                try:
                    user32.SetProcessDPIAware()
                except Exception:
                    pass


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _as_int(value: Any, default: int = 0) -> int:
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------------------
# Key name mapping
# ---------------------------------------------------------------------------
_KEY_ALIASES: dict[str, int] = {
    "enter": 0x0D,
    "return": 0x0D,
    "ok": 0x0D,
    "esc": 0x1B,
    "escape": 0x1B,
    "tab": 0x09,
    "space": 0x20,
    "spacebar": 0x20,
    "backspace": 0x08,
    "back": 0x08,
    "delete": 0x2E,
    "del": 0x2E,
    "insert": 0x2D,
    "ins": 0x2D,
    "home": 0x24,
    "end": 0x23,
    "pageup": 0x21,
    "pgup": 0x21,
    "pagedown": 0x22,
    "pgdn": 0x22,
    "up": 0x26,
    "down": 0x28,
    "left": 0x25,
    "right": 0x27,
    "arrowup": 0x26,
    "arrowdown": 0x28,
    "arrowleft": 0x25,
    "arrowright": 0x27,
    "win": 0x5B,
    "windows": 0x5B,
    "lwin": 0x5B,
    "meta": 0x5B,
    "cmd": 0x5B,
    "ctrl": 0x11,
    "control": 0x11,
    "alt": 0x12,
    "shift": 0x10,
    "capslock": 0x14,
    "printscreen": 0x2C,
    "prtsc": 0x2C,
    "menu": 0x5D,
    "apps": 0x5D,
    "numlock": 0x90,
    "scrolllock": 0x91,
    "pause": 0x13,
    "minus": 0xBD,
    "equal": 0xBB,
    "plus": 0xBB,
    "comma": 0xBC,
    "period": 0xBE,
    "slash": 0xBF,
    "backslash": 0xDC,
    "semicolon": 0xBA,
    "quote": 0xDE,
    "bracketleft": 0xDB,
    "bracketright": 0xDD,
    "grave": 0xC0,
    "multiply": 0x6A,
    "add": 0x6B,
    "subtract": 0x6D,
    "decimal": 0x6E,
    "divide": 0x6F,
    # A few common Chinese aliases so the model can stay natural.
    "回车": 0x0D,
    "确认": 0x0D,
    "空格": 0x20,
    "退格": 0x08,
    "删除": 0x2E,
    "上": 0x26,
    "下": 0x28,
    "左": 0x25,
    "右": 0x27,
    "回车键": 0x0D,
    "退出键": 0x1B,
    "制表键": 0x09,
}

_EXTENDED_KEYS = {
    0x21,
    0x22,
    0x23,
    0x24,
    0x25,
    0x26,
    0x27,
    0x28,
    0x2D,
    0x2E,
    0x2C,
    0x5B,
    0x5C,
    0x5D,
    0x90,
}


def _resolve_vk(name: str) -> int:
    key = name.strip().lower()
    if not key:
        raise ValueError("按键名称不能为空")
    if key in _KEY_ALIASES:
        return _KEY_ALIASES[key]
    if len(key) == 1:
        ch = key.upper()
        if "A" <= ch <= "Z" or "0" <= ch <= "9":
            return ord(ch)
        if ch == "-":
            return 0xBD
        if ch == "=":
            return 0xBB
        if ch == ",":
            return 0xBC
        if ch == ".":
            return 0xBE
        if ch == "/":
            return 0xBF
        if ch == ";":
            return 0xBA
        if ch == "'":
            return 0xDE
        if ch == "[":
            return 0xDB
        if ch == "]":
            return 0xDD
        if ch == "\\":
            return 0xDC
        if ch == "`":
            return 0xC0
    m = re.fullmatch(r"f([1-9]|1[0-9]|2[0-4])", key)
    if m:
        return 0x70 + int(m.group(1)) - 1
    raise ValueError(f"不支持的按键：{name}")


def _split_combo(combo: str) -> list[str]:
    raw = combo.strip()
    if not raw:
        raise ValueError("组合键不能为空")
    if raw == "+":
        return ["plus"]
    # Allow "ctrl++" to mean ctrl plus.
    if raw.endswith("++"):
        return [p.strip() for p in raw[:-2].split("+") if p.strip()] + ["plus"]
    parts = [p.strip() for p in raw.split("+") if p.strip()]
    if not parts:
        raise ValueError("组合键不能为空")
    if len(parts) > 5:
        raise ValueError("组合键按键数量过多")
    return parts


def _key_display(combo: str) -> str:
    pretty = {
        "enter": "Enter",
        "esc": "Esc",
        "tab": "Tab",
        "space": "Space",
        "backspace": "Backspace",
        "delete": "Delete",
        "up": "↑",
        "down": "↓",
        "left": "←",
        "right": "→",
        "win": "Win",
        "ctrl": "Ctrl",
        "alt": "Alt",
        "shift": "Shift",
    }
    parts = combo.strip().split("+")
    return "+".join(pretty.get(p.strip().lower(), p.strip().upper() if len(p.strip()) == 1 else p.strip()) for p in parts)


# ---------------------------------------------------------------------------
# Windows controller
# ---------------------------------------------------------------------------
class WindowsComputer:
    """Performs screen capture, mouse, keyboard and window actions on Windows."""

    def __init__(self) -> None:
        self._last_frame: dict[str, Any] | None = None
        self._mouse_lock = threading.RLock()
        self._mouse_io_lock = threading.RLock()
        self._mouse_emit_lock = threading.Lock()
        self._mouse_listener: Callable[[dict[str, Any]], None] | None = None
        self._last_mouse_emit = 0.0
        self._cancel_event = threading.Event()
        self._uia_engine: Any = None
        self._uia_lock = threading.Lock()
        self._mouse_channels: dict[str, MouseChannel] = {
            MAIN_MOUSE_ID: MouseChannel(
                id=MAIN_MOUSE_ID,
                index=0,
                role="main",
                label="主鼠标",
                color="#111111",
            )
        }
        if IS_WINDOWS:
            try:
                _ensure_dpi_aware()
            except Exception:
                pass

    # ---------------------------------------------------------------- availability
    def availability(self) -> tuple[bool, str]:
        if not IS_WINDOWS:
            return False, "电脑模式目前仅支持 Windows 系统。"
        try:
            _ensure_dpi_aware()
            monitors = self._monitors()
        except Exception as exc:
            return False, f"无法读取显示器信息：{exc}"
        if not monitors:
            return False, "未检测到可用的显示器。"
        return True, ""

    # ---------------------------------------------------------------- structure-first observation (UIA)
    def _get_uia_engine(self) -> Any:
        if not IS_WINDOWS:
            return None
        if self._uia_engine is not None:
            return self._uia_engine
        with self._uia_lock:
            if self._uia_engine is None:
                try:
                    from uia import UIAEngine  # local module, optional dependency
                    self._uia_engine = UIAEngine()
                except Exception:
                    self._uia_engine = False
            return self._uia_engine or None

    def observe(self, window: Any = None, query: Any = None, max_elements: Any = 60) -> dict[str, Any]:
        """Return a compact UI Automation tree with snapshot-scoped element refs."""
        if not IS_WINDOWS:
            return {"ok": False, "error": "电脑模式目前仅支持 Windows 系统。"}
        engine = self._get_uia_engine()
        if engine is None:
            return {"ok": False, "error": "界面结构观察暂不可用，请直接使用截图与坐标操作。"}
        try:
            frame = dict(self._last_frame or self._frame_for_primary())
        except Exception:
            frame = None
        try:
            return engine.observe(
                window=str(window).strip() if isinstance(window, str) and window.strip() else None,
                query=str(query).strip() if isinstance(query, str) and query.strip() else None,
                max_elements=max_elements,
                frame=frame,
            )
        except Exception as exc:
            return {"ok": False, "error": f"界面结构观察失败：{exc}"}

    def _ensure_target_foreground(self, hwnd: Any) -> None:
        """Bring the target window forward before coordinate fallback clicks."""
        if not IS_WINDOWS:
            return
        try:
            target = int(hwnd or 0)
            if not target:
                return
            fg = int(user32.GetForegroundWindow() or 0)
            if fg == target:
                return
            root = int(user32.GetAncestor(fg, 2) or 0) if fg else 0  # GA_ROOT
            if root == target:
                return
            self._focus_hwnd(target)
        except Exception:
            pass

    # ---------------------------------------------------------------- monitors
    def _monitors(self) -> list[dict[str, Any]]:
        if not IS_WINDOWS:
            return []
        found: list[dict[str, Any]] = []

        def _cb(hmon, _hdc, _rect, _lparam):
            info = MONITORINFOEXW()
            info.cbSize = ctypes.sizeof(MONITORINFOEXW)
            if not user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
                return True
            rc = info.rcMonitor
            found.append(
                {
                    "device": info.szDevice,
                    "left": int(rc.left),
                    "top": int(rc.top),
                    "width": int(rc.right - rc.left),
                    "height": int(rc.bottom - rc.top),
                    "primary": bool(info.dwFlags & 1),
                }
            )
            return True

        proc = MonitorEnumProc(_cb)
        user32.EnumDisplayMonitors(0, 0, proc, 0)
        primary = [m for m in found if m["primary"]]
        others = sorted([m for m in found if not m["primary"]], key=lambda m: (m["left"], m["top"]))
        ordered = primary + others
        for idx, mon in enumerate(ordered, start=1):
            mon["index"] = idx
        return ordered

    def _frame_for_primary(self) -> dict[str, Any]:
        if self._last_frame:
            return self._last_frame
        mons = self._monitors()
        if not mons:
            raise RuntimeError("未检测到显示器")
        m = mons[0]
        frame = {
            "index": m["index"],
            "left": m["left"],
            "top": m["top"],
            "phys_w": m["width"],
            "phys_h": m["height"],
            "shot_w": m["width"],
            "shot_h": m["height"],
        }
        self._last_frame = frame
        return frame

    def _to_physical(self, x: Any, y: Any) -> tuple[int, int]:
        frame = self._frame_for_primary()
        fx = float(x)
        fy = float(y)
        sx = frame["phys_w"] / max(1, frame["shot_w"])
        sy = frame["phys_h"] / max(1, frame["shot_h"])
        px = frame["left"] + int(round(fx * sx))
        py = frame["top"] + int(round(fy * sy))
        px = int(_clamp(px, frame["left"], frame["left"] + frame["phys_w"] - 1))
        py = int(_clamp(py, frame["top"], frame["top"] + frame["phys_h"] - 1))
        return px, py

    # ---------------------------------------------------------------- screenshot
    def screenshot(self, display: Any = 1, max_width: int = 1600, quality: int = 78) -> dict[str, Any]:
        if not IS_WINDOWS:
            return {"ok": False, "error": "电脑模式目前仅支持 Windows 系统。"}
        _ensure_dpi_aware()
        try:
            from PIL import Image, ImageGrab
        except Exception as exc:  # pragma: no cover - bundled Pillow should always exist
            return {"ok": False, "error": f"屏幕截图组件不可用：{exc}"}

        mons = self._monitors()
        if not mons:
            return {"ok": False, "error": "未检测到显示器。"}
        idx = _as_int(display, 1)
        if idx < 1 or idx > len(mons):
            return {
                "ok": False,
                "error": f"显示器编号 {idx} 超出范围，当前共有 {len(mons)} 台显示器（1 为主显示器）。",
            }
        mon = mons[idx - 1]
        try:
            img = ImageGrab.grab(
                bbox=(mon["left"], mon["top"], mon["left"] + mon["width"], mon["top"] + mon["height"]),
                all_screens=True,
            )
            if img.mode != "RGB":
                img = img.convert("RGB")
            phys_w, phys_h = img.size
            scale = min(1.0, float(max_width) / max(1, phys_w))
            if scale < 1.0:
                shot_w = max(1, int(round(phys_w * scale)))
                shot_h = max(1, int(round(phys_h * scale)))
                img = img.resize((shot_w, shot_h), Image.Resampling.LANCZOS)
            else:
                shot_w, shot_h = phys_w, phys_h
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=int(_clamp(quality, 40, 95)), optimize=False)
            b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        except Exception as exc:
            return {"ok": False, "error": f"截取屏幕失败：{exc}"}

        self._last_frame = {
            "index": idx,
            "left": mon["left"],
            "top": mon["top"],
            "phys_w": phys_w,
            "phys_h": phys_h,
            "shot_w": shot_w,
            "shot_h": shot_h,
        }
        cursor: list[int] | None = None
        try:
            pt = wintypes.POINT()
            if user32.GetCursorPos(ctypes.byref(pt)):
                if mon["left"] <= pt.x < mon["left"] + mon["width"] and mon["top"] <= pt.y < mon["top"] + mon["height"]:
                    sx = shot_w / max(1, phys_w)
                    sy = shot_h / max(1, phys_h)
                    cursor = [int(round((pt.x - mon["left"]) * sx)), int(round((pt.y - mon["top"]) * sy))]
        except Exception:
            cursor = None
        try:
            with self._mouse_lock:
                main = self._mouse_channels[MAIN_MOUSE_ID]
                if cursor is not None and not main.busy:
                    main.x, main.y = cursor
                    main.updated_at = time.time()
                self._sync_main_locked()
            mice = self.mouse_snapshot()
        except Exception:
            mice = []

        return {
            "ok": True,
            "data_url": "data:image/jpeg;base64," + b64,
            "width": shot_w,
            "height": shot_h,
            "display": idx,
            "display_count": len(mons),
            "display_width": phys_w,
            "display_height": phys_h,
            "display_left": int(mon["left"]),
            "display_top": int(mon["top"]),
            "mice": mice,
            "monitors": [
                {
                    "index": m["index"],
                    "width": m["width"],
                    "height": m["height"],
                    "primary": m["primary"],
                }
                for m in mons
            ],
            "cursor": cursor,
            "captured_at": time.time(),
        }

    # ---------------------------------------------------------------- mouse
    def _mouse_os_available(self) -> bool:
        """Whether real Win32 mouse input can be injected (overridable in tests)."""
        return bool(IS_WINDOWS)

    def _os_cursor_pos(self) -> tuple[int, int] | None:
        if not IS_WINDOWS:
            return None
        try:
            pt = wintypes.POINT()
            if user32.GetCursorPos(ctypes.byref(pt)):
                return int(pt.x), int(pt.y)
        except Exception:
            pass
        return None

    def _os_set_cursor(self, px: int, py: int) -> None:
        user32.SetCursorPos(int(px), int(py))

    def _os_mouse_event(self, flag: int, data: int = 0) -> None:
        user32.mouse_event(int(flag), 0, 0, int(data), 0)

    def _mouse_flags(self, button: Any) -> tuple[int, int] | None:
        button = str(button or "left").lower()
        return {
            "left": (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP),
            "right": (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP),
            "middle": (MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP),
        }.get(button)

    # ---------------------------------------------------------- mouse channels
    def set_mouse_listener(self, callback: Callable[[dict[str, Any]], None] | None) -> None:
        with self._mouse_emit_lock:
            self._mouse_listener = callback

    def _emit_mouse_state(self, force: bool = False) -> None:
        with self._mouse_emit_lock:
            callback = self._mouse_listener
            if callback is None:
                return
            now = time.monotonic()
            if not force and now - self._last_mouse_emit < 0.055:
                return
            self._last_mouse_emit = now
        try:
            mice = self.mouse_snapshot()
            callback(
                {
                    "mice": mice,
                    "configured": len(mice),
                    "max": MAX_MOUSE_CHANNELS,
                    "active": sum(1 for m in mice if m.get("busy")),
                }
            )
        except Exception:
            pass

    def _frame_dims_locked(self) -> tuple[float, float]:
        frame = self._last_frame
        if frame:
            return max(1.0, float(frame.get("shot_w") or 1)), max(1.0, float(frame.get("shot_h") or 1))
        try:
            frame = self._frame_for_primary()
            return max(1.0, float(frame["shot_w"])), max(1.0, float(frame["shot_h"]))
        except Exception:
            return 1600.0, 900.0

    def _sync_main_locked(self) -> None:
        main = self._mouse_channels.get(MAIN_MOUSE_ID)
        if main is None or main.busy or not self._mouse_os_available():
            return
        frame = self._last_frame
        if not frame:
            return
        pos = self._os_cursor_pos()
        if pos is None:
            return
        px, py = pos
        left, top = float(frame.get("left", 0)), float(frame.get("top", 0))
        phys_w, phys_h = float(frame.get("phys_w") or 0), float(frame.get("phys_h") or 0)
        if phys_w <= 0 or phys_h <= 0:
            return
        if left <= px < left + phys_w and top <= py < top + phys_h:
            main.x = (px - left) * float(frame.get("shot_w") or phys_w) / phys_w
            main.y = (py - top) * float(frame.get("shot_h") or phys_h) / phys_h
            main.updated_at = time.time()

    def _default_sub_position_locked(self, index: int) -> tuple[float, float]:
        shot_w, shot_h = self._frame_dims_locked()
        cols = 8
        rows = 5
        col = (max(1, index) - 1) % cols
        row = ((max(1, index) - 1) // cols) % rows
        x = shot_w * (0.10 + 0.80 * (col + 0.5) / cols)
        y = shot_h * (0.15 + 0.70 * (row + 0.5) / rows)
        return round(x, 1), round(y, 1)

    def _ensure_channel_locked(self, mouse_id: str) -> MouseChannel:
        mouse_id = normalize_mouse_id(mouse_id)
        if mouse_id == MAIN_MOUSE_ID:
            self._sync_main_locked()
            return self._mouse_channels[MAIN_MOUSE_ID]
        existing = self._mouse_channels.get(mouse_id)
        if existing is not None:
            return existing
        if len(self._mouse_channels) >= MAX_MOUSE_CHANNELS:
            raise ValueError(
                f"鼠标通道已达到上限 {MAX_MOUSE_CHANNELS} 路（1 个主鼠标 + {MAX_SUB_MICE} 个子鼠标），无法再创建新的子鼠标。"
            )
        index = int(mouse_id.split("-", 1)[1])
        x, y = self._default_sub_position_locked(index)
        channel = MouseChannel(
            id=mouse_id,
            index=index,
            role="sub",
            label=mouse_label(mouse_id),
            color=mouse_color(mouse_id),
            x=x,
            y=y,
            updated_at=time.time(),
        )
        self._mouse_channels[mouse_id] = channel
        return channel

    def _ensure_channel(self, mouse: Any = None) -> tuple[MouseChannel, bool]:
        mouse_id = normalize_mouse_id(mouse)
        with self._mouse_lock:
            created = mouse_id != MAIN_MOUSE_ID and mouse_id not in self._mouse_channels
            channel = self._ensure_channel_locked(mouse_id)
        if created:
            self._emit_mouse_state(force=True)
        return channel, created

    def mouse_snapshot(self) -> list[dict[str, Any]]:
        with self._mouse_lock:
            self._sync_main_locked()
            channels = sorted(self._mouse_channels.values(), key=lambda c: (c.index, c.id))
            return [c.snapshot() for c in channels]

    def _mouse_message(self, mice: list[dict[str, Any]]) -> str:
        subs = sum(1 for m in mice if m.get("role") == "sub")
        lines = [f"当前共 {len(mice)}/{MAX_MOUSE_CHANNELS} 路鼠标（1 个主鼠标 + {subs} 个子鼠标）。"]
        for m in mice[:12]:
            lines.append(f"- {m['label']}({m['id']})：({int(round(m['x']))},{int(round(m['y']))})")
        if len(mice) > 12:
            lines.append(f"……其余 {len(mice) - 12} 路省略。")
        return "\n".join(lines)

    def list_mouse_channels(self) -> dict[str, Any]:
        mice = self.mouse_snapshot()
        subs = sum(1 for m in mice if m.get("role") == "sub")
        return {
            "ok": True,
            "summary": f"查看鼠标通道（{len(mice)}/{MAX_MOUSE_CHANNELS} 路）",
            "message": self._mouse_message(mice),
            "mice": mice,
            "total": len(mice),
            "subs": subs,
            "max": MAX_MOUSE_CHANNELS,
        }

    def configure_mouse_channels(self, sub_count: Any = 0) -> dict[str, Any]:
        try:
            count = int(sub_count)
        except (TypeError, ValueError):
            return {"ok": False, "error": f"sub_count 必须是 0 到 {MAX_SUB_MICE} 的整数。"}
        if count < 0 or count > MAX_SUB_MICE:
            return {
                "ok": False,
                "error": f"sub_count 必须在 0 到 {MAX_SUB_MICE} 之间（总计最多 {MAX_MOUSE_CHANNELS} 路：1 个主鼠标 + {MAX_SUB_MICE} 个子鼠标）。",
            }
        with self._mouse_lock:
            self._sync_main_locked()
            for idx in range(1, count + 1):
                mid = f"sub-{idx}"
                if mid not in self._mouse_channels:
                    self._ensure_channel_locked(mid)
            for mid in list(self._mouse_channels):
                if mid == MAIN_MOUSE_ID:
                    continue
                idx = int(mid.split("-", 1)[1])
                if idx > count:
                    self._mouse_channels.pop(mid, None)
            mice = [c.snapshot() for c in sorted(self._mouse_channels.values(), key=lambda c: c.index)]
        self._emit_mouse_state(force=True)
        total = 1 + count
        return {
            "ok": True,
            "summary": f"配置多鼠标：1 主 + {count} 子（共 {total}/{MAX_MOUSE_CHANNELS} 路）",
            "message": f"已启用 {count} 个子鼠标，共 {total} 路（1 个主鼠标 main + {count} 个子鼠标 sub-1..sub-{count or 0}，上限 {MAX_MOUSE_CHANNELS} 路）。"
            if count
            else f"已关闭全部子鼠标，仅保留主鼠标（共 1/{MAX_MOUSE_CHANNELS} 路）。",
            "mice": mice,
            "total": total,
            "subs": count,
            "max": MAX_MOUSE_CHANNELS,
        }

    def _clear_channel_flags_locked(self) -> None:
        for channel in self._mouse_channels.values():
            channel.busy = False
            channel.pressed.clear()
            channel.updated_at = time.time()

    def reset_mouse_channels(self, clear_subs: bool = True) -> dict[str, Any]:
        if self._mouse_os_available():
            try:
                for flag in (MOUSEEVENTF_LEFTUP, MOUSEEVENTF_RIGHTUP, MOUSEEVENTF_MIDDLEUP):
                    self._os_mouse_event(flag)
            except Exception:
                pass
        with self._mouse_lock:
            self._clear_channel_flags_locked()
            if clear_subs:
                for mid in list(self._mouse_channels):
                    if mid != MAIN_MOUSE_ID:
                        self._mouse_channels.pop(mid, None)
            else:
                for mid, channel in self._mouse_channels.items():
                    if mid != MAIN_MOUSE_ID:
                        channel.x, channel.y = self._default_sub_position_locked(channel.index)
            self._sync_main_locked()
            mice = [c.snapshot() for c in sorted(self._mouse_channels.values(), key=lambda c: c.index)]
        self._emit_mouse_state(force=True)
        return {
            "ok": True,
            "summary": "重置鼠标通道",
            "message": "已释放全部鼠标按键并重置鼠标通道。" if clear_subs else "已释放全部鼠标按键并复位子鼠标位置。",
            "mice": mice,
            "total": len(mice),
            "max": MAX_MOUSE_CHANNELS,
        }

    def begin_mouse_session(self) -> None:
        """Reset virtual channels and cancellation flag before a computer task."""
        self._cancel_event.clear()
        with self._mouse_lock:
            self._clear_channel_flags_locked()
            for mid in list(self._mouse_channels):
                if mid != MAIN_MOUSE_ID:
                    self._mouse_channels.pop(mid, None)
            self._sync_main_locked()

    def _check_cancel(self) -> None:
        if self._cancel_event.is_set():
            raise _MouseCancelled()

    def _clamp_point(self, x: Any, y: Any) -> tuple[float, float]:
        with self._mouse_lock:
            shot_w, shot_h = self._frame_dims_locked()
        fx, fy = float(x), float(y)
        return round(_clamp(fx, 0.0, max(0.0, shot_w - 1.0)), 1), round(_clamp(fy, 0.0, max(0.0, shot_h - 1.0)), 1)

    def _set_channel_xy(
        self,
        channel: MouseChannel,
        x: float,
        y: float,
        action: str | None = None,
        busy: bool | None = None,
    ) -> None:
        with self._mouse_lock:
            channel.x = float(x)
            channel.y = float(y)
            if action is not None:
                channel.last_action = action
            if busy is not None:
                channel.busy = busy
            channel.updated_at = time.time()

    def _animate_virtual(self, channel: MouseChannel, from_x: float, from_y: float, to_x: float, to_y: float, duration_ms: int, action: str) -> None:
        steps = 0 if duration_ms <= 0 else max(2, min(80, int(round(duration_ms / 16.0))))
        if steps <= 0:
            self._set_channel_xy(channel, to_x, to_y, action, True)
            self._emit_mouse_state()
            return
        step_sec = max(0.0, duration_ms / 1000.0 / steps)
        for i in range(1, steps + 1):
            self._check_cancel()
            t = i / steps
            self._set_channel_xy(channel, from_x + (to_x - from_x) * t, from_y + (to_y - from_y) * t, action, True)
            self._emit_mouse_state()
            if step_sec > 0:
                time.sleep(step_sec)

    def _animate_main_os(self, channel: MouseChannel, from_x: float, from_y: float, to_x: float, to_y: float, duration_ms: int, action: str) -> None:
        steps = 0 if duration_ms <= 0 else max(2, min(50, int(round(duration_ms / 18.0))))
        with self._mouse_io_lock:
            if steps <= 0:
                px, py = self._to_physical(to_x, to_y)
                self._os_set_cursor(px, py)
                self._set_channel_xy(channel, to_x, to_y, action, True)
                self._emit_mouse_state()
                return
            step_sec = max(0.0, duration_ms / 1000.0 / steps)
            for i in range(1, steps + 1):
                self._check_cancel()
                t = i / steps
                cx = from_x + (to_x - from_x) * t
                cy = from_y + (to_y - from_y) * t
                px, py = self._to_physical(cx, cy)
                self._os_set_cursor(px, py)
                self._set_channel_xy(channel, cx, cy, action, True)
                self._emit_mouse_state()
                if step_sec > 0:
                    time.sleep(step_sec)

    def _move_channel_to(self, mouse: Any, x: Any, y: Any, duration_ms: Any = 160) -> dict[str, Any]:
        if not self._mouse_os_available():
            return {"ok": False, "error": "电脑模式目前仅支持 Windows 系统。"}
        try:
            channel, _ = self._ensure_channel(mouse)
            tx, ty = self._clamp_point(x, y)
        except Exception as exc:
            return {"ok": False, "error": f"鼠标移动失败：{exc}"}
        dur = int(_clamp(_as_int(duration_ms, 160), 0, 3000))
        with self._mouse_lock:
            self._sync_main_locked()
            from_x, from_y = float(channel.x), float(channel.y)
            channel.busy = True
            channel.last_action = "移动"
            channel.updated_at = time.time()
        self._emit_mouse_state(force=True)
        completed = False
        try:
            if channel.id == MAIN_MOUSE_ID:
                self._animate_main_os(channel, from_x, from_y, tx, ty, dur, "移动")
            else:
                self._animate_virtual(channel, from_x, from_y, tx, ty, dur, "移动")
            self._check_cancel()
            completed = True
        except _MouseCancelled:
            return {"ok": False, "error": "操作已中断。"}
        except Exception as exc:
            return {"ok": False, "error": f"鼠标移动失败：{exc}"}
        finally:
            with self._mouse_lock:
                if completed:
                    channel.x, channel.y = tx, ty
                channel.busy = False
                channel.updated_at = time.time()
            self._emit_mouse_state(force=True)
        summary = f"{channel.label}移动到 ({_as_int(tx)},{_as_int(ty)})"
        return {
            "ok": True,
            "summary": summary,
            "message": f"{channel.label}已移动到坐标 ({_as_int(tx)},{_as_int(ty)})。",
            "cursor": [int(round(tx)), int(round(ty))],
            "mouse": channel.id,
        }

    def _click_channel(self, channel: MouseChannel, x: Any, y: Any, button: str, count: int, flags: tuple[int, int]) -> dict[str, Any]:
        try:
            px, py = self._to_physical(x, y)
            tx, ty = self._clamp_point(x, y)
        except Exception as exc:
            return {"ok": False, "error": f"鼠标点击失败：{exc}"}
        label = {"left": "左键", "right": "右键", "middle": "中键"}[button]
        if count == 2:
            label = "双击"
        elif count == 3:
            label = "三击"
        with self._mouse_lock:
            channel.busy = True
            channel.x, channel.y = tx, ty
            channel.last_action = label
            channel.updated_at = time.time()
        self._emit_mouse_state(force=True)
        is_main = channel.id == MAIN_MOUSE_ID
        try:
            with self._mouse_io_lock:
                prev = None if is_main else self._os_cursor_pos()
                down = False
                try:
                    self._check_cancel()
                    self._os_set_cursor(int(px), int(py))
                    time.sleep(0.04)
                    for i in range(count):
                        self._check_cancel()
                        with self._mouse_lock:
                            channel.pressed.add(button)
                        self._emit_mouse_state()
                        down = True
                        self._os_mouse_event(flags[0])
                        time.sleep(0.025)
                        self._os_mouse_event(flags[1])
                        down = False
                        with self._mouse_lock:
                            channel.pressed.discard(button)
                        if i + 1 < count:
                            time.sleep(0.08)
                    time.sleep(0.06)
                finally:
                    if down:
                        try:
                            self._os_mouse_event(flags[1])
                        except Exception:
                            pass
                    with self._mouse_lock:
                        channel.pressed.discard(button)
                    if prev is not None:
                        try:
                            self._os_set_cursor(int(prev[0]), int(prev[1]))
                        except Exception:
                            pass
        except _MouseCancelled:
            return {"ok": False, "error": "操作已中断。"}
        except Exception as exc:
            return {"ok": False, "error": f"鼠标点击失败：{exc}"}
        finally:
            with self._mouse_lock:
                channel.pressed.discard(button)
                channel.busy = False
                channel.updated_at = time.time()
            self._emit_mouse_state(force=True)
        if is_main:
            summary = f"{label} ({_as_int(x)},{_as_int(y)})"
            message = f"已{label}坐标 ({_as_int(x)},{_as_int(y)})。"
            cursor = [int(px), int(py)]
        else:
            summary = f"{channel.label} {label} ({_as_int(x)},{_as_int(y)})"
            message = f"{channel.label}已{label}坐标 ({_as_int(x)},{_as_int(y)})。"
            cursor = [int(round(tx)), int(round(ty))]
        return {"ok": True, "summary": summary, "message": message, "cursor": cursor, "mouse": channel.id}

    def _move_cursor(self, x: Any, y: Any) -> tuple[int, int]:
        px, py = self._to_physical(x, y)
        self._os_set_cursor(int(px), int(py))
        with self._mouse_lock:
            main = self._mouse_channels[MAIN_MOUSE_ID]
            main.x, main.y = float(x), float(y)
            main.updated_at = time.time()
        return px, py

    def mouse_click(
        self,
        x: Any = None,
        y: Any = None,
        button: str = "left",
        clicks: Any = 1,
        mouse: Any = None,
        ref: Any = None,
    ) -> dict[str, Any]:
        if not self._mouse_os_available():
            return {"ok": False, "error": "电脑模式目前仅支持 Windows 系统。"}
        button = str(button or "left").lower()
        flags = self._mouse_flags(button)
        if not flags:
            return {"ok": False, "error": "button 只能是 left、right 或 middle。"}
        count = int(_clamp(_as_int(clicks, 1), 1, 3))
        if ref is not None and str(ref).strip():
            return self._click_ref(ref, button, count, mouse)
        if x is None or y is None:
            return {"ok": False, "error": "需要提供 x、y 坐标，或元素引用 ref（来自 observe 观察结果）。"}
        try:
            channel, _ = self._ensure_channel(mouse)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        return self._click_channel(channel, x, y, button, count, flags)

    def _click_ref(self, ref: Any, button: str = "left", count: int = 1, mouse: Any = None) -> dict[str, Any]:
        try:
            channel, _ = self._ensure_channel(mouse)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        engine = self._get_uia_engine()
        if engine is None:
            return {"ok": False, "error": "界面结构观察暂不可用，请重新截图后用坐标点击。"}
        use_semantic = channel.id == MAIN_MOUSE_ID
        try:
            sem = engine.click_ref(ref, button=button, clicks=count, semantic=use_semantic)
        except Exception as exc:
            return {"ok": False, "error": f"元素点击失败：{exc}"}
        info = sem.get("element") or {}
        if sem.get("ok"):
            with self._mouse_lock:
                if info.get("on_screen", True):
                    channel.x = float(info.get("x", channel.x))
                    channel.y = float(info.get("y", channel.y))
                channel.last_action = "点击"
                channel.updated_at = time.time()
            self._emit_mouse_state(force=True)
            name = info.get("name") or "元素"
            role = info.get("role") or "元素"
            return {
                "ok": True,
                "summary": f'{role}「{name}」',
                "message": sem.get("message") or f"已点击 {info.get('ref')}「{name}」。",
                "ref": info.get("ref") or ref,
                "element": info,
                "method": sem.get("method") or "invoke",
                "mouse": channel.id,
            }
        if sem.get("code") == "STALE_REF":
            return sem
        if not sem.get("fallback"):
            return sem
        if not info.get("on_screen"):
            return {
                "ok": False,
                "code": "ELEMENT_OFFSCREEN",
                "error": f'元素「{info.get("name")}」当前不在可见屏幕范围内，请先滚动或重新观察界面。',
            }
        if channel.id == MAIN_MOUSE_ID:
            self._ensure_target_foreground(info.get("window_hwnd"))
        res = self._click_channel(channel, info.get("x"), info.get("y"), button, count, self._mouse_flags(button))
        if res.get("ok"):
            name = info.get("name") or "元素"
            role = info.get("role") or "元素"
            res["summary"] = f'{role}「{name}」'
            res["message"] = f'已点击元素 {info.get("ref") or ref} {role}「{name}」中心 ({info.get("x")},{info.get("y")})。'
            res["ref"] = info.get("ref") or ref
            res["element"] = info
            res["method"] = "mouse"
        return res

    def mouse_drag(
        self,
        from_x: Any,
        from_y: Any,
        to_x: Any,
        to_y: Any,
        duration_ms: Any = 500,
        button: str = "left",
        mouse: Any = None,
    ) -> dict[str, Any]:
        if not self._mouse_os_available():
            return {"ok": False, "error": "电脑模式目前仅支持 Windows 系统。"}
        button = str(button or "left").lower()
        flags = self._mouse_flags(button)
        if not flags:
            return {"ok": False, "error": "button 只能是 left、right 或 middle。"}
        try:
            channel, _ = self._ensure_channel(mouse)
            p0 = self._to_physical(from_x, from_y)
            p1 = self._to_physical(to_x, to_y)
            fx0, fy0 = self._clamp_point(from_x, from_y)
            fx1, fy1 = self._clamp_point(to_x, to_y)
        except Exception as exc:
            return {"ok": False, "error": f"鼠标拖动失败：{exc}"}
        dur = int(_clamp(_as_int(duration_ms, 500), 100, 3000))
        steps = max(8, min(30, dur // 25))
        is_main = channel.id == MAIN_MOUSE_ID
        with self._mouse_lock:
            channel.busy = True
            channel.x, channel.y = fx0, fy0
            channel.last_action = "拖动"
            channel.updated_at = time.time()
        self._emit_mouse_state(force=True)
        completed = False
        try:
            with self._mouse_io_lock:
                prev = None if is_main else self._os_cursor_pos()
                down = False
                try:
                    self._check_cancel()
                    self._os_set_cursor(int(p0[0]), int(p0[1]))
                    time.sleep(0.05)
                    with self._mouse_lock:
                        channel.pressed.add(button)
                    self._os_mouse_event(flags[0])
                    down = True
                    try:
                        time.sleep(0.04)
                        for i in range(1, steps + 1):
                            self._check_cancel()
                            t = i / steps
                            px = int(round(p0[0] + (p1[0] - p0[0]) * t))
                            py = int(round(p0[1] + (p1[1] - p0[1]) * t))
                            self._os_set_cursor(px, py)
                            self._set_channel_xy(
                                channel,
                                fx0 + (fx1 - fx0) * t,
                                fy0 + (fy1 - fy0) * t,
                                "拖动",
                                True,
                            )
                            self._emit_mouse_state()
                            time.sleep(max(0.008, dur / 1000.0 / steps))
                        self._check_cancel()
                        completed = True
                    finally:
                        if down:
                            self._os_mouse_event(flags[1])
                            down = False
                        with self._mouse_lock:
                            channel.pressed.discard(button)
                    time.sleep(0.06)
                finally:
                    if down:
                        try:
                            self._os_mouse_event(flags[1])
                        except Exception:
                            pass
                    with self._mouse_lock:
                        channel.pressed.discard(button)
                    if prev is not None:
                        try:
                            self._os_set_cursor(int(prev[0]), int(prev[1]))
                        except Exception:
                            pass
        except _MouseCancelled:
            return {"ok": False, "error": "操作已中断。"}
        except Exception as exc:
            return {"ok": False, "error": f"鼠标拖动失败：{exc}"}
        finally:
            with self._mouse_lock:
                if completed:
                    channel.x, channel.y = fx1, fy1
                channel.pressed.discard(button)
                channel.busy = False
                channel.updated_at = time.time()
            self._emit_mouse_state(force=True)
        if is_main:
            summary = f"拖动 ({_as_int(from_x)},{_as_int(from_y)}) → ({_as_int(to_x)},{_as_int(to_y)})"
            message = f"已从 ({_as_int(from_x)},{_as_int(from_y)}) 拖动到 ({_as_int(to_x)},{_as_int(to_y)})。"
        else:
            summary = f"{channel.label} 拖动 ({_as_int(from_x)},{_as_int(from_y)}) → ({_as_int(to_x)},{_as_int(to_y)})"
            message = f"{channel.label}已从 ({_as_int(from_x)},{_as_int(from_y)}) 拖动到 ({_as_int(to_x)},{_as_int(to_y)})。"
        return {"ok": True, "summary": summary, "message": message, "cursor": [int(round(fx1)), int(round(fy1))], "mouse": channel.id}

    def mouse_scroll(self, direction: str, amount: Any = 3, x: Any = None, y: Any = None, mouse: Any = None) -> dict[str, Any]:
        if not self._mouse_os_available():
            return {"ok": False, "error": "电脑模式目前仅支持 Windows 系统。"}
        direction = str(direction or "down").lower()
        if direction not in ("up", "down"):
            return {"ok": False, "error": "direction 只能是 up 或 down。"}
        steps = int(_clamp(_as_int(amount, 3), 1, 20))
        try:
            channel, _ = self._ensure_channel(mouse)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        is_main = channel.id == MAIN_MOUSE_ID
        target_xy: tuple[float, float] | None = None
        if x is not None and y is not None:
            try:
                target_xy = self._clamp_point(x, y)
            except Exception as exc:
                return {"ok": False, "error": f"滚动失败：{exc}"}
        with self._mouse_lock:
            self._sync_main_locked()
            if target_xy is not None:
                channel.x, channel.y = target_xy
            channel.busy = True
            channel.last_action = "滚动"
            channel.updated_at = time.time()
        self._emit_mouse_state(force=True)
        try:
            with self._mouse_io_lock:
                prev = None if is_main else self._os_cursor_pos()
                try:
                    if target_xy is not None:
                        px, py = self._to_physical(target_xy[0], target_xy[1])
                        self._os_set_cursor(int(px), int(py))
                        time.sleep(0.04)
                    elif not is_main:
                        with self._mouse_lock:
                            cx, cy = channel.x, channel.y
                        px, py = self._to_physical(cx, cy)
                        self._os_set_cursor(int(px), int(py))
                        time.sleep(0.04)
                    delta = 120 if direction == "up" else -120
                    for _ in range(steps):
                        self._check_cancel()
                        self._os_mouse_event(MOUSEEVENTF_WHEEL, delta)
                        time.sleep(0.035)
                    time.sleep(0.05)
                finally:
                    if prev is not None:
                        try:
                            self._os_set_cursor(int(prev[0]), int(prev[1]))
                        except Exception:
                            pass
        except _MouseCancelled:
            return {"ok": False, "error": "操作已中断。"}
        except Exception as exc:
            return {"ok": False, "error": f"滚动失败：{exc}"}
        finally:
            with self._mouse_lock:
                channel.busy = False
                channel.updated_at = time.time()
            self._emit_mouse_state(force=True)
        label = "向上" if direction == "up" else "向下"
        if is_main:
            summary = f"{label}滚动 {steps} 格"
            message = f"已{label}滚动 {steps} 格。"
        else:
            summary = f"{channel.label} {label}滚动 {steps} 格"
            message = f"{channel.label}已{label}滚动 {steps} 格。"
        return {"ok": True, "summary": summary, "message": message, "mouse": channel.id}

    def multi_mouse(self, actions: Any) -> dict[str, Any]:
        """Execute up to 40 mouse-channel actions concurrently."""
        if not self._mouse_os_available():
            return {"ok": False, "error": "电脑模式目前仅支持 Windows 系统。"}
        if not isinstance(actions, list) or not actions:
            return {"ok": False, "error": "actions 必须是非空数组，每项指定 mouse 和 action。"}
        if len(actions) > MAX_MOUSE_CHANNELS:
            return {
                "ok": False,
                "error": f"一次最多并发 {MAX_MOUSE_CHANNELS} 路鼠标动作（1 个主鼠标 + {MAX_SUB_MICE} 个子鼠标）。",
            }
        parsed: list[dict[str, Any]] = []
        seen: set[str] = set()
        try:
            for idx, item in enumerate(actions, start=1):
                if not isinstance(item, dict):
                    raise ValueError(f"第 {idx} 个动作必须是对象。")
                mouse_id = normalize_mouse_id(item.get("mouse") if item.get("mouse") is not None else item.get("mouse_id"))
                if mouse_id in seen:
                    raise ValueError(f"同一批 multi_mouse 中鼠标通道 {mouse_id} 重复，每个通道每批只能执行一个动作。")
                kind = str(item.get("action") or item.get("type") or "").strip().lower()
                if kind not in ("move", "click", "drag", "scroll"):
                    raise ValueError(f"第 {idx} 个动作的 action 只能是 move、click、drag 或 scroll。")
                if kind in ("move", "click") and (item.get("x") is None or item.get("y") is None):
                    raise ValueError(f"第 {idx} 个 {kind} 动作缺少 x 或 y。")
                if kind == "drag" and any(item.get(k) is None for k in ("from_x", "from_y", "to_x", "to_y")):
                    raise ValueError(f"第 {idx} 个 drag 动作缺少 from_x/from_y/to_x/to_y。")
                if kind == "click" and item.get("button") is not None and not self._mouse_flags(item.get("button")):
                    raise ValueError(f"第 {idx} 个动作的 button 只能是 left、right 或 middle。")
                if kind == "drag" and item.get("button") is not None and not self._mouse_flags(item.get("button")):
                    raise ValueError(f"第 {idx} 个动作的 button 只能是 left、right 或 middle。")
                if kind == "scroll" and str(item.get("direction") or "down").lower() not in ("up", "down"):
                    raise ValueError(f"第 {idx} 个 scroll 动作的 direction 只能是 up 或 down。")
                try:
                    delay = int(_clamp(_as_int(item.get("delay_ms", 0), 0), 0, 3000))
                except Exception:
                    delay = 0
                seen.add(mouse_id)
                parsed.append({**item, "mouse": mouse_id, "action": kind, "delay": delay})
            with self._mouse_lock:
                channels = {entry["mouse"]: self._ensure_channel_locked(entry["mouse"]) for entry in parsed}
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}

        start_gate = threading.Event()
        active_lock = threading.Lock()
        active = {"now": 0, "peak": 0}

        def run_one(entry: dict[str, Any]) -> dict[str, Any]:
            mouse_id = entry["mouse"]
            kind = entry["action"]
            t0 = time.perf_counter()
            if entry["delay"] > 0:
                if self._cancel_event.wait(entry["delay"] / 1000.0):
                    return self._multi_error(mouse_id, kind, t0, "操作已中断。")
            start_gate.wait(timeout=10.0)
            with active_lock:
                active["now"] += 1
                active["peak"] = max(active["peak"], active["now"])
            try:
                self._check_cancel()
                duration = _as_int(entry.get("duration_ms", 160 if kind in ("move", "click") else 450), 160 if kind in ("move", "click") else 450)
                if kind == "move":
                    res = self._move_channel_to(mouse_id, entry.get("x"), entry.get("y"), duration)
                elif kind == "click":
                    dur = int(_clamp(duration, 0, 3000))
                    if dur > 0:
                        with self._mouse_lock:
                            ch = channels[mouse_id]
                            sx, sy = float(ch.x), float(ch.y)
                            ch.busy = True
                            ch.last_action = "移动"
                        self._emit_mouse_state(force=True)
                        try:
                            tx, ty = self._clamp_point(entry.get("x"), entry.get("y"))
                            if mouse_id == MAIN_MOUSE_ID:
                                self._animate_main_os(ch, sx, sy, tx, ty, dur, "移动")
                            else:
                                self._animate_virtual(ch, sx, sy, tx, ty, dur, "移动")
                        finally:
                            with self._mouse_lock:
                                ch.busy = False
                                ch.updated_at = time.time()
                        self._check_cancel()
                    res = self.mouse_click(entry.get("x"), entry.get("y"), entry.get("button", "left"), entry.get("clicks", 1), mouse=mouse_id)
                elif kind == "drag":
                    res = self.mouse_drag(
                        entry.get("from_x"),
                        entry.get("from_y"),
                        entry.get("to_x"),
                        entry.get("to_y"),
                        duration,
                        entry.get("button", "left"),
                        mouse=mouse_id,
                    )
                else:
                    res = self.mouse_scroll(
                        entry.get("direction", "down"),
                        entry.get("amount", 3),
                        entry.get("x"),
                        entry.get("y"),
                        mouse=mouse_id,
                    )
            except _MouseCancelled:
                res = {"ok": False, "error": "操作已中断。"}
            except Exception as exc:
                res = {"ok": False, "error": str(exc)}
            finally:
                with active_lock:
                    active["now"] -= 1
            if not res.get("ok"):
                return self._multi_error(mouse_id, kind, t0, str(res.get("error") or "操作失败"))
            return {
                "ok": True,
                "mouse": mouse_id,
                "label": channels[mouse_id].label,
                "action": kind,
                "summary": str(res.get("summary") or ""),
                "message": str(res.get("message") or ""),
                "elapsedMs": int(round((time.perf_counter() - t0) * 1000)),
            }

        wall0 = time.perf_counter()
        with ThreadPoolExecutor(max_workers=len(parsed), thread_name_prefix="vc-mouse") as pool:
            futures = [pool.submit(run_one, entry) for entry in parsed]
            time.sleep(0.02)
            start_gate.set()
            results = [fut.result() for fut in futures]
        elapsed_ms = int(round((time.perf_counter() - wall0) * 1000))
        ok_count = sum(1 for r in results if r.get("ok"))
        failed_count = len(results) - ok_count
        lines = [
            f"- {r.get('label') or mouse_label(r['mouse'])}（{r['mouse']}）{r.get('action')}："
            f"{r.get('summary') if r.get('ok') else r.get('error')}"
            for r in results
        ]
        header = f"多鼠标并发 {len(parsed)} 路（成功 {ok_count} 路"
        if failed_count:
            header += f"，失败 {failed_count} 路"
        header += f"，耗时 {elapsed_ms}ms）"
        payload: dict[str, Any] = {
            "ok": failed_count == 0,
            "summary": header,
            "message": header + "：\n" + "\n".join(lines),
            "results": results,
            "elapsed_ms": elapsed_ms,
            "max_concurrency": active["peak"],
            "channels_used": len(parsed),
            "limit": MAX_MOUSE_CHANNELS,
            "mice": self.mouse_snapshot(),
        }
        if failed_count:
            payload["error"] = f"{failed_count} 路子鼠标动作失败，详见 results。"
        return payload

    def _multi_error(self, mouse_id: str, kind: str, t0: float, error: str) -> dict[str, Any]:
        return {
            "ok": False,
            "mouse": mouse_id,
            "label": mouse_label(mouse_id),
            "action": kind,
            "error": error,
            "elapsedMs": int(round((time.perf_counter() - t0) * 1000)),
        }

    # ---------------------------------------------------------------- keyboard
    def _send_inputs(self, inputs: list[INPUT]) -> int:
        if not inputs:
            return 0
        arr = (INPUT * len(inputs))(*inputs)
        return int(user32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT)))

    def _key_event(self, vk: int, up: bool = False, extended: bool | None = None) -> None:
        scan = int(user32.MapVirtualKeyW(int(vk), 0))
        flags = KEYEVENTF_KEYUP if up else 0
        is_ext = vk in _EXTENDED_KEYS if extended is None else extended
        if is_ext:
            flags |= KEYEVENTF_EXTENDEDKEY
        user32.keybd_event(int(vk), scan, flags, 0)

    def _type_text_ref(self, text: Any, ref: Any) -> dict[str, Any]:
        if not isinstance(text, str):
            return {"ok": False, "error": "text 必须是字符串。"}
        if len(text) > 4000:
            return {"ok": False, "error": "单次输入文本过长（最多 4000 字），请分段输入。"}
        if not text:
            return {"ok": True, "summary": "输入文字", "message": "没有需要输入的文本。"}
        engine = self._get_uia_engine()
        if engine is None:
            return {"ok": False, "error": "界面结构观察暂不可用，请先点击输入框后用 type_text 输入。"}
        try:
            sem = engine.set_value_ref(ref, text)
        except Exception as exc:
            return {"ok": False, "error": f"元素输入失败：{exc}"}
        info = sem.get("element") or {}
        preview = text.replace("\n", " ").strip()
        if len(preview) > 36:
            preview = preview[:36] + "…"
        if sem.get("ok"):
            name = info.get("name") or "输入框"
            return {
                "ok": True,
                "summary": f'填写「{name}」',
                "message": f'已在输入框 {info.get("ref") or ref}「{name}」填入文字“{preview}”（已直接替换原有内容，{len(text)} 个字符）。',
                "ref": info.get("ref") or ref,
                "element": info,
                "method": "value",
            }
        if sem.get("code") == "STALE_REF":
            return sem
        if not sem.get("fallback"):
            return sem
        if not info.get("on_screen"):
            return {
                "ok": False,
                "code": "ELEMENT_OFFSCREEN",
                "error": f'元素「{info.get("name")}」当前不在可见屏幕范围内，请先滚动或重新观察界面。',
            }
        name = info.get("name") or "输入框"
        if not self._mouse_os_available():
            return {"ok": False, "error": "电脑模式目前仅支持 Windows 系统。"}
        self._ensure_target_foreground(info.get("window_hwnd"))
        clicked = self.mouse_click(info.get("x"), info.get("y"))
        if not clicked.get("ok"):
            return clicked
        time.sleep(0.04)
        if sem.get("had_value"):
            self.press_key("ctrl+a")
        typed = self.type_text(text)
        if typed.get("ok"):
            typed["summary"] = f'填写「{name}」'
            typed["message"] = f'已点击输入框 {info.get("ref") or ref}「{name}」并输入文字“{preview}”（{len(text)} 个字符）。'
            typed["ref"] = info.get("ref") or ref
            typed["element"] = info
            typed["method"] = "keyboard"
        return typed

    def type_text(self, text: Any, ref: Any = None) -> dict[str, Any]:
        if ref is not None and str(ref).strip():
            return self._type_text_ref(text, ref)
        if not IS_WINDOWS:
            return {"ok": False, "error": "电脑模式目前仅支持 Windows 系统。"}
        if not isinstance(text, str):
            return {"ok": False, "error": "text 必须是字符串。"}
        if not text:
            return {"ok": True, "summary": "输入文字", "message": "没有需要输入的文本。"}
        if len(text) > 4000:
            return {"ok": False, "error": "单次输入文本过长（最多 4000 字），请分段输入。"}
        try:
            pending: list[int] = []

            def flush_units() -> None:
                nonlocal pending
                if not pending:
                    return
                arr: list[INPUT] = []
                for unit in pending:
                    arr.append(INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(wVk=0, wScan=unit, dwFlags=KEYEVENTF_UNICODE, time=0, dwExtraInfo=0)))
                    arr.append(
                        INPUT(
                            type=INPUT_KEYBOARD,
                            ki=KEYBDINPUT(wVk=0, wScan=unit, dwFlags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP, time=0, dwExtraInfo=0),
                        )
                    )
                pending = []
                for start in range(0, len(arr), 400):
                    chunk = arr[start : start + 400]
                    sent = self._send_inputs(chunk)
                    if sent != len(chunk):
                        raise RuntimeError("SendInput 被系统拒绝")
                    time.sleep(0.006)

            buf: list[int] = []
            for ch in text.replace("\r\n", "\n").replace("\r", "\n"):
                if ch == "\n":
                    if buf:
                        pending.extend(buf)
                        buf = []
                        flush_units()
                    self._key_event(0x0D)
                    time.sleep(0.02)
                    self._key_event(0x0D, up=True)
                    time.sleep(0.03)
                elif ch == "\t":
                    if buf:
                        pending.extend(buf)
                        buf = []
                        flush_units()
                    self._key_event(0x09)
                    time.sleep(0.02)
                    self._key_event(0x09, up=True)
                    time.sleep(0.03)
                else:
                    raw = ch.encode("utf-16-le", errors="ignore")
                    for off in range(0, len(raw), 2):
                        buf.append(raw[off] | (raw[off + 1] << 8))
                    if len(buf) >= 120:
                        pending.extend(buf)
                        buf = []
                        flush_units()
            if buf:
                pending.extend(buf)
            flush_units()
            time.sleep(0.06)
        except Exception as exc:
            return {"ok": False, "error": f"输入文字失败：{exc}"}
        preview = text.replace("\n", " ").strip()
        if len(preview) > 36:
            preview = preview[:36] + "…"
        return {"ok": True, "summary": f"输入文字“{preview}”", "message": f"已输入 {len(text)} 个字符。"}

    def press_key(self, key: Any, times: Any = 1) -> dict[str, Any]:
        if not IS_WINDOWS:
            return {"ok": False, "error": "电脑模式目前仅支持 Windows 系统。"}
        if not isinstance(key, str) or not key.strip():
            return {"ok": False, "error": "key 必须是非空字符串，如 enter、ctrl+c、alt+tab。"}
        count = int(_clamp(_as_int(times, 1), 1, 20))
        try:
            names = _split_combo(key)
            vks = [_resolve_vk(n) for n in names]
            for _ in range(count):
                pressed: list[int] = []
                try:
                    for vk in vks:
                        self._key_event(vk)
                        pressed.append(vk)
                        time.sleep(0.03)
                    # Tap the final key (or the only modifier when pressed alone).
                    for vk in reversed(pressed):
                        self._key_event(vk, up=True)
                        time.sleep(0.02)
                except Exception:
                    for vk in reversed(pressed):
                        try:
                            self._key_event(vk, up=True)
                        except Exception:
                            pass
                    raise
                if count > 1:
                    time.sleep(0.08)
            time.sleep(0.05)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        except Exception as exc:
            return {"ok": False, "error": f"按键失败：{exc}"}
        disp = _key_display(key) if len(key) <= 40 else key[:40]
        if count > 1:
            disp += f" ×{count}"
        return {"ok": True, "summary": f"按键 {disp}", "message": f"已按下 {disp}。"}

    def release_all(self) -> None:
        """Abort running mouse tasks, release buttons/modifiers and clear channel state."""
        self._cancel_event.set()
        acquired = False
        try:
            acquired = self._mouse_io_lock.acquire(timeout=1.0)
        except Exception:
            acquired = False
        try:
            if self._mouse_os_available():
                for flag in (MOUSEEVENTF_LEFTUP, MOUSEEVENTF_RIGHTUP, MOUSEEVENTF_MIDDLEUP):
                    try:
                        self._os_mouse_event(flag)
                    except Exception:
                        pass
            if IS_WINDOWS:
                for vk in (0x11, 0x12, 0x10, 0x5B, 0xA2, 0xA3, 0xA4, 0xA5, 0x5C):
                    try:
                        self._key_event(vk, up=True)
                    except Exception:
                        pass
        finally:
            if acquired:
                try:
                    self._mouse_io_lock.release()
                except Exception:
                    pass
        with self._mouse_lock:
            self._clear_channel_flags_locked()
        self._emit_mouse_state(force=True)

    # ---------------------------------------------------------------- windows / apps
    def _iter_windows(self) -> list[dict[str, Any]]:
        if not IS_WINDOWS:
            return []
        results: list[dict[str, Any]] = []
        cloaked_val = ctypes.c_int(0)
        try:
            dwmapi = ctypes.windll.dwmapi
        except Exception:
            dwmapi = None

        def _cb(hwnd, _lparam):
            try:
                if not user32.IsWindowVisible(hwnd):
                    return True
                length = user32.GetWindowTextLengthW(hwnd)
                if length <= 0:
                    return True
                buf = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buf, length + 1)
                title = buf.value.strip()
                if not title:
                    return True
                if dwmapi is not None:
                    try:
                        cloaked = ctypes.c_int(0)
                        hr = dwmapi.DwmGetWindowAttribute(hwnd, ctypes.c_uint(14), ctypes.byref(cloaked), ctypes.sizeof(cloaked))
                        if hr == 0 and cloaked.value:
                            return True
                    except Exception:
                        pass
                pid = wintypes.DWORD(0)
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                proc_name = ""
                try:
                    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
                    hproc = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid.value))
                    if hproc:
                        try:
                            size = wintypes.DWORD(1024)
                            pbuf = ctypes.create_unicode_buffer(1024)
                            if kernel32.QueryFullProcessImageNameW(hproc, 0, pbuf, ctypes.byref(size)):
                                proc_name = Path(pbuf.value).name
                        finally:
                            kernel32.CloseHandle(hproc)
                except Exception:
                    pass
                results.append(
                    {
                        "hwnd": int(hwnd),
                        "title": title,
                        "process": proc_name,
                        "pid": int(pid.value),
                        "minimized": bool(user32.IsIconic(hwnd)),
                    }
                )
            except Exception:
                pass
            return True

        try:
            proc = EnumWindowsProc(_cb)
            user32.EnumWindows(proc, 0)
        except Exception:
            pass
        return results

    def list_windows(self) -> dict[str, Any]:
        if not IS_WINDOWS:
            return {"ok": False, "error": "电脑模式目前仅支持 Windows 系统。"}
        wins = self._iter_windows()[:30]
        if not wins:
            return {"ok": True, "summary": "查看打开的窗口", "message": "当前没有检测到可见的窗口。", "windows": []}
        lines = []
        for i, w in enumerate(wins, start=1):
            flags = []
            if w.get("process"):
                flags.append(w["process"])
            if w.get("minimized"):
                flags.append("已最小化")
            extra = f" ({'，'.join(flags)})" if flags else ""
            lines.append(f"{i}. {w['title']}{extra}")
        return {
            "ok": True,
            "summary": f"查看打开的窗口（{len(wins)} 个）",
            "message": "当前打开的窗口：\n" + "\n".join(lines),
            "windows": wins,
        }

    def focus_window(self, title: Any) -> dict[str, Any]:
        if not IS_WINDOWS:
            return {"ok": False, "error": "电脑模式目前仅支持 Windows 系统。"}
        if not isinstance(title, str) or not title.strip():
            return {"ok": False, "error": "title 必须是非空字符串。"}
        needle = title.strip().casefold()
        wins = self._iter_windows()
        matches = [w for w in wins if needle in w["title"].casefold()]
        if not matches:
            sample = "、".join(w["title"] for w in wins[:5]) or "无"
            return {"ok": False, "error": f"没有找到标题包含「{title.strip()}」的窗口。当前窗口：{sample}"}
        # Prefer exact title matches, otherwise the first (top-most) partial match.
        target = next((w for w in matches if w["title"].casefold() == needle), matches[0])
        try:
            self._focus_hwnd(int(target["hwnd"]))
        except Exception as exc:
            return {"ok": False, "error": f"切换窗口失败：{exc}"}
        shown = target["title"][:48]
        return {
            "ok": True,
            "summary": f"切换到窗口「{shown}」",
            "message": f"已切换到窗口「{target['title']}」。",
            "window": target,
        }

    def _focus_hwnd(self, hwnd: int) -> None:
        """Restore, raise and focus a window (handles the Windows foreground lock)."""
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        else:
            user32.ShowWindow(hwnd, 5)  # SW_SHOW
        user32.BringWindowToTop(hwnd)
        ok = bool(user32.SetForegroundWindow(hwnd))
        if not ok:
            # Foreground lock workaround: a synthetic Alt tap often unlocks it.
            self._key_event(0x12)
            time.sleep(0.02)
            self._key_event(0x12, up=True)
            time.sleep(0.05)
            ok = bool(user32.SetForegroundWindow(hwnd))
        if not ok:
            fg = user32.GetForegroundWindow()
            fg_thread = user32.GetWindowThreadProcessId(fg, None) if fg else 0
            cur_thread = kernel32.GetCurrentThreadId()
            attached = False
            try:
                if fg_thread and fg_thread != cur_thread:
                    attached = bool(user32.AttachThreadInput(cur_thread, fg_thread, True))
                user32.BringWindowToTop(hwnd)
                user32.SetForegroundWindow(hwnd)
                user32.SetFocus(hwnd)
            finally:
                if attached:
                    user32.AttachThreadInput(cur_thread, fg_thread, False)
        time.sleep(0.15)

    def launch_app(self, name: Any) -> dict[str, Any]:
        if not IS_WINDOWS:
            return {"ok": False, "error": "电脑模式目前仅支持 Windows 系统。"}
        if not isinstance(name, str) or not name.strip():
            return {"ok": False, "error": "name 必须是非空字符串。"}
        raw = name.strip()
        if len(raw) > 400 or any(ch in raw for ch in ("\x00", "\r", "\n")):
            return {"ok": False, "error": "应用名或地址格式无效。"}
        aliases = {
            "记事本": "notepad.exe",
            "notepad": "notepad.exe",
            "计算器": "calc.exe",
            "calculator": "calc.exe",
            "calc": "calc.exe",
            "画图": "mspaint.exe",
            "paint": "mspaint.exe",
            "文件资源管理器": "explorer.exe",
            "资源管理器": "explorer.exe",
            "文件管理器": "explorer.exe",
            "explorer": "explorer.exe",
            "设置": "ms-settings:",
            "系统设置": "ms-settings:",
            "settings": "ms-settings:",
            "任务管理器": "taskmgr.exe",
            "taskmgr": "taskmgr.exe",
            "task manager": "taskmgr.exe",
            "控制面板": "control.exe",
            "control panel": "control.exe",
            "命令提示符": "cmd.exe",
            "cmd": "cmd.exe",
            "终端": "wt.exe",
            "terminal": "wt.exe",
            "浏览器": "msedge.exe",
            "browser": "msedge.exe",
            "edge": "msedge.exe",
            "计算器应用": "calc.exe",
        }
        target = aliases.get(raw.casefold(), raw)
        before_hwnds: set[int] = set()
        try:
            before_hwnds = {int(w["hwnd"]) for w in self._iter_windows()}
        except Exception:
            before_hwnds = set()
        try:
            if re.match(r"^(https?://|ms-settings:|mailto:)", target, re.I):
                os.startfile(target)  # type: ignore[attr-defined]
            elif Path(target).expanduser().exists():
                os.startfile(str(Path(target).expanduser()))  # type: ignore[attr-defined]
            else:
                low = target.casefold()
                direct = low.endswith(".exe") and Path(low).name in {
                    "notepad.exe",
                    "calc.exe",
                    "mspaint.exe",
                    "explorer.exe",
                    "taskmgr.exe",
                    "control.exe",
                    "cmd.exe",
                    "wt.exe",
                    "powershell.exe",
                    "pwsh.exe",
                }
                if direct and os.path.isabs(target):
                    subprocess.Popen([target], close_fds=True)
                elif direct:
                    subprocess.Popen(
                        [target],
                        close_fds=True,
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        creationflags=0x00000008 | 0x00000200,  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
                    )
                else:
                    subprocess.Popen(
                        ["cmd.exe", "/c", "start", "", target],
                        close_fds=True,
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        creationflags=0x08000000,  # CREATE_NO_WINDOW
                    )
            time.sleep(0.35)
        except Exception as exc:
            return {"ok": False, "error": f"打开「{raw}」失败：{exc}"}

        # Wait briefly for a new top-level window and bring it to the foreground
        # so follow-up typing/shortcuts land in the app we just opened.
        opened: dict[str, Any] | None = None
        deadline = time.time() + 3.0
        while time.time() < deadline:
            try:
                fresh = [
                    w
                    for w in self._iter_windows()
                    if int(w["hwnd"]) not in before_hwnds and not w.get("minimized")
                ]
            except Exception:
                fresh = []
            if fresh:
                opened = fresh[0]
                break
            time.sleep(0.15)
        if opened is not None:
            try:
                self._focus_hwnd(int(opened["hwnd"]))
            except Exception:
                pass
            # Give the freshly launched UI a moment to finish initializing so
            # follow-up typing lands in its input control.
            time.sleep(0.35)
        else:
            time.sleep(0.4)
        shown = raw if len(raw) <= 40 else raw[:40] + "…"
        extra = ""
        if opened is not None and opened.get("title"):
            extra = f"当前窗口「{str(opened['title'])[:48]}」已切到前台。"
        return {
            "ok": True,
            "summary": f"打开 {shown}",
            "message": f"已打开「{shown}」。{extra}请查看最新截图确认窗口内容和状态。",
        }

    def wait(self, seconds: Any = 1.0) -> dict[str, Any]:
        try:
            sec = float(_clamp(float(seconds), 0.2, 5.0))
        except (TypeError, ValueError):
            sec = 1.0
        time.sleep(sec)
        label = f"{sec:g}"
        return {"ok": True, "summary": f"等待 {label} 秒", "message": f"已等待 {label} 秒。"}

    # ---------------------------------------------------------------- dispatch
    def execute(self, name: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
        args = args if isinstance(args, dict) else {}
        try:
            if name == "screenshot":
                return self.screenshot(display=args.get("display", 1))
            if name == "observe":
                return self.observe(
                    window=args.get("window"),
                    query=args.get("query"),
                    max_elements=args.get("max_elements", 60),
                )
            if name == "mouse_click":
                return self.mouse_click(
                    args.get("x"),
                    args.get("y"),
                    args.get("button", "left"),
                    args.get("clicks", 1),
                    mouse=args.get("mouse"),
                    ref=args.get("ref"),
                )
            if name == "mouse_drag":
                return self.mouse_drag(
                    args.get("from_x"),
                    args.get("from_y"),
                    args.get("to_x"),
                    args.get("to_y"),
                    args.get("duration_ms", 500),
                    args.get("button", "left"),
                    mouse=args.get("mouse"),
                )
            if name == "mouse_scroll":
                return self.mouse_scroll(
                    args.get("direction", "down"),
                    args.get("amount", 3),
                    args.get("x"),
                    args.get("y"),
                    mouse=args.get("mouse"),
                )
            if name == "multi_mouse":
                return self.multi_mouse(args.get("actions"))
            if name == "mouse_channels":
                action = str(args.get("action") or "list").lower()
                if action in ("list", "status", "get"):
                    return self.list_mouse_channels()
                if action in ("configure", "config", "set", "create", "enable"):
                    sub_count = args.get("sub_count")
                    if sub_count is None:
                        sub_count = args.get("count", 0)
                    return self.configure_mouse_channels(sub_count)
                if action in ("reset", "clear", "close", "release"):
                    return self.reset_mouse_channels(clear_subs=True)
                return {"ok": False, "error": "mouse_channels 的 action 只能是 list、configure 或 reset。"}
            if name == "type_text":
                return self.type_text(args.get("text", ""), ref=args.get("ref"))
            if name == "press_key":
                return self.press_key(args.get("key", ""), args.get("times", 1))
            if name == "list_windows":
                return self.list_windows()
            if name == "focus_window":
                return self.focus_window(args.get("title", ""))
            if name == "launch_app":
                return self.launch_app(args.get("name", ""))
            if name == "wait":
                return self.wait(args.get("seconds", 1))
        except Exception as exc:  # pragma: no cover - defensive
            return {"ok": False, "error": f"执行 {name} 出现异常：{exc}"}
        return {"ok": False, "error": f"未知的电脑操作工具：{name}"}


# ---------------------------------------------------------------------------
# Tool definitions + prompt
# ---------------------------------------------------------------------------
def _num(desc: str) -> dict[str, Any]:
    return {"type": "integer", "description": desc}


MAX_BATCH_STEPS = 12


def expand_batch_steps(steps: Any) -> tuple[list[tuple[str, dict[str, Any]]] | None, str]:
    """Translate compact computer_batch steps into (tool_name, args) calls."""
    if not isinstance(steps, list) or not steps:
        return None, "steps 必须是非空数组，例如 [{\"action\":\"click\",\"ref\":\"e3\"},{\"action\":\"type\",\"text\":\"你好\"}]。"
    if len(steps) > MAX_BATCH_STEPS:
        return None, f"computer_batch 单次最多 {MAX_BATCH_STEPS} 步，请拆成多次或减少步骤。"
    out: list[tuple[str, dict[str, Any]]] = []
    aliases = {
        "click": "mouse_click",
        "mouse_click": "mouse_click",
        "type": "type_text",
        "type_text": "type_text",
        "key": "press_key",
        "press_key": "press_key",
        "press": "press_key",
        "scroll": "mouse_scroll",
        "mouse_scroll": "mouse_scroll",
        "drag": "mouse_drag",
        "mouse_drag": "mouse_drag",
        "wait": "wait",
        "sleep": "wait",
        "launch": "launch_app",
        "launch_app": "launch_app",
        "focus": "focus_window",
        "focus_window": "focus_window",
    }
    for idx, item in enumerate(steps, start=1):
        if not isinstance(item, dict):
            return None, f"computer_batch 第 {idx} 步必须是对象。"
        raw_action = str(item.get("action") or item.get("tool") or "").strip().lower()
        tool = aliases.get(raw_action)
        if not tool:
            return None, (
                f"computer_batch 第 {idx} 步的 action「{raw_action}」不支持；"
                "可选 click、type、key、scroll、drag、wait、launch、focus。"
            )
        args: dict[str, Any] = {}
        if tool == "mouse_click":
            args = {"button": item.get("button", "left"), "clicks": item.get("clicks", 1)}
            for key in ("ref", "x", "y", "mouse"):
                if item.get(key) is not None and item.get(key) != "":
                    args[key] = item.get(key)
            if not args.get("ref") and (args.get("x") is None or args.get("y") is None):
                return None, f"computer_batch 第 {idx} 步 click 需要 ref 或 x/y 坐标。"
        elif tool == "type_text":
            args = {"text": item.get("text", "")}
            if item.get("ref") is not None and str(item.get("ref")).strip():
                args["ref"] = item.get("ref")
        elif tool == "press_key":
            args = {"key": item.get("key", ""), "times": item.get("times", 1)}
        elif tool == "mouse_scroll":
            args = {"direction": item.get("direction", "down"), "amount": item.get("amount", 3)}
            for key in ("x", "y", "mouse"):
                if item.get(key) is not None:
                    args[key] = item.get(key)
        elif tool == "mouse_drag":
            args = {
                "from_x": item.get("from_x"),
                "from_y": item.get("from_y"),
                "to_x": item.get("to_x"),
                "to_y": item.get("to_y"),
                "duration_ms": item.get("duration_ms", 350),
                "button": item.get("button", "left"),
            }
            if item.get("mouse") is not None:
                args["mouse"] = item.get("mouse")
            if any(args.get(k) is None for k in ("from_x", "from_y", "to_x", "to_y")):
                return None, f"computer_batch 第 {idx} 步 drag 需要 from_x/from_y/to_x/to_y。"
        elif tool == "wait":
            args = {"seconds": item.get("seconds", 0.5)}
        elif tool == "launch_app":
            args = {"name": item.get("name", "")}
        elif tool == "focus_window":
            args = {"title": item.get("title", "")}
        out.append((tool, args))
    return out, ""


COMPUTER_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "screenshot",
            "description": (
                "重新截取某个显示器的实际画面。系统每轮会自动提供结构化界面观察（Windows UI 自动化元素树），"
                "元素树足够完整时不再附截图以降低延迟；只有需要看真实画面/布局验证、界面结构稀疏或查看其他显示器时才调用。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "display": _num("显示器编号，从 1 开始，1 为主显示器；多显示器时可填 2、3……"),
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "observe",
            "description": (
                "用 Windows UI 自动化读取指定或前台窗口的可交互元素树，返回带编号的元素引用（ref，如 e1、e3）。"
                "系统每轮操作后会自动附带最新观察，通常无需主动调用；需要观察后台窗口、按关键词筛选元素或重新观察时才用。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "window": {"type": "string", "description": "可选：窗口标题或进程名关键词；不填则观察当前前台窗口"},
                    "query": {"type": "string", "description": "可选：只显示名称或类型包含该关键词的元素"},
                    "max_elements": _num("可选：最多返回多少个元素，10-100，默认 60"),
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "computer_batch",
            "description": (
                "把多个确定性的连续操作合并成一次调用（1-12 步），只需一轮模型往返，显著提速。"
                "每步是对象，action 可选：click（ref 或 x/y）、type（text，可带 ref）、key、scroll、drag、wait、launch、focus。"
                "例如先点击输入框、再输入文字、再按回车。遇到失败立即停止；执行后系统会自动观察最新界面，请先核对结果再继续。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "steps": {
                        "type": "array",
                        "maxItems": MAX_BATCH_STEPS,
                        "description": "按顺序执行的操作列表，例如 [{\"action\":\"click\",\"ref\":\"e3\"},{\"action\":\"type\",\"text\":\"周报\"},{\"action\":\"key\",\"key\":\"enter\"}]",
                        "items": {
                            "type": "object",
                            "properties": {
                                "action": {
                                    "type": "string",
                                    "enum": ["click", "type", "key", "scroll", "drag", "wait", "launch", "focus"],
                                    "description": "动作类型",
                                },
                                "ref": {"type": "string", "description": "元素引用（来自最新界面观察），click/type 可用"},
                                "x": _num("click 的 X 坐标（截图坐标）；用 ref 时可省略"),
                                "y": _num("click 的 Y 坐标（截图坐标）；用 ref 时可省略"),
                                "text": {"type": "string", "description": "type 要输入的文字；带 ref 时会替换该输入框原内容"},
                                "key": {"type": "string", "description": "key 动作的按键或组合键，如 enter、ctrl+a"},
                                "times": _num("key 连续次数，默认 1"),
                                "direction": {"type": "string", "enum": ["up", "down"], "description": "scroll 方向"},
                                "amount": _num("scroll 格数"),
                                "from_x": _num("drag 起点 X"), "from_y": _num("drag 起点 Y"),
                                "to_x": _num("drag 终点 X"), "to_y": _num("drag 终点 Y"),
                                "button": {"type": "string", "enum": ["left", "right", "middle"], "description": "click/drag 按键，默认 left"},
                                "clicks": _num("click 次数，默认 1"),
                                "seconds": {"type": "number", "description": "wait 秒数，0.2-5"},
                                "name": {"type": "string", "description": "launch 的应用名/路径/网址"},
                                "title": {"type": "string", "description": "focus 的窗口标题关键词"},
                            },
                            "required": ["action"],
                        },
                    },
                },
                "required": ["steps"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "mouse_click",
            "description": (
                "点击界面元素。优先用元素引用 ref（来自最新界面观察，如 e3），后端会优先调用系统的语义动作（Invoke/Select），"
                "失败时自动回退到点击元素中心；也可以用最新屏幕截图的 (x, y) 像素坐标。坐标以截图画面的左上角为 (0,0)。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "ref": {"type": "string", "description": "元素引用（如 e3），与 x/y 二选一；推荐优先使用"},
                    "x": _num("相对于最新截图左上角的 X 像素坐标；提供 ref 时可省略"),
                    "y": _num("相对于最新截图左上角的 Y 像素坐标；提供 ref 时可省略"),
                    "button": {"type": "string", "enum": ["left", "right", "middle"], "description": "鼠标按键，默认 left；语义点击仅用于左键单击，右键/双击/中键会回退为鼠标操作"},
                    "clicks": _num("点击次数：1 单击、2 双击、3 三击，默认 1"),
                    "mouse": {
                        "type": "string",
                        "description": "可选鼠标通道：main（主鼠标，默认）或 sub-1 到 sub-39（子鼠标）。多路同时操作优先用 multi_mouse。",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "mouse_drag",
            "description": "按住鼠标从截图坐标 (from_x, from_y) 拖动到 (to_x, to_y)，可用于拖拽文件、选中文字、移动滑块等。",
            "parameters": {
                "type": "object",
                "properties": {
                    "from_x": _num("起点 X 坐标（截图坐标）"),
                    "from_y": _num("起点 Y 坐标（截图坐标）"),
                    "to_x": _num("终点 X 坐标（截图坐标）"),
                    "to_y": _num("终点 Y 坐标（截图坐标）"),
                    "duration_ms": _num("拖动持续时间（毫秒），默认 500"),
                    "button": {"type": "string", "enum": ["left", "right", "middle"], "description": "鼠标按键，默认 left"},
                    "mouse": {
                        "type": "string",
                        "description": "可选鼠标通道：main（主鼠标，默认）或 sub-1 到 sub-39（子鼠标）。多路同时操作优先用 multi_mouse。",
                    },
                },
                "required": ["from_x", "from_y", "to_x", "to_y"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "mouse_scroll",
            "description": "滚动鼠标滚轮。可传入 x、y 先把鼠标移动到目标区域再滚动。",
            "parameters": {
                "type": "object",
                "properties": {
                    "direction": {"type": "string", "enum": ["up", "down"], "description": "滚动方向：up 向上，down 向下"},
                    "amount": _num("滚动格数 1-20，默认 3"),
                    "x": _num("可选：滚动前将鼠标移动到的 X 坐标（截图坐标）"),
                    "y": _num("可选：滚动前将鼠标移动到的 Y 坐标（截图坐标）"),
                    "mouse": {
                        "type": "string",
                        "description": "可选鼠标通道：main（主鼠标，默认）或 sub-1 到 sub-39（子鼠标）。",
                    },
                },
                "required": ["direction"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "multi_mouse",
            "description": (
                "多鼠标并发：同时在多个鼠标通道上执行动作，最多 40 路并发（1 个主鼠标 main + 最多 39 个子鼠标 sub-1..sub-39）。"
                "所有动作同时开始：子鼠标会并发移动到各自目标并显示为独立虚拟指针，点击/拖动/滚动会按输入顺序自动串行落到系统光标后恢复主鼠标。"
                "适合需要同时在多个区域点击、拖动或滚动，或演示/执行多路并行任务。每个鼠标通道在一批里只能出现一次。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "actions": {
                        "type": "array",
                        "maxItems": 40,
                        "description": "并发动作列表，最多 40 项（每项指定一个鼠标通道）",
                        "items": {
                            "type": "object",
                            "properties": {
                                "mouse": {
                                    "type": "string",
                                    "description": "鼠标通道：main（主鼠标）或 sub-1..sub-39（子鼠标），默认 main",
                                },
                                "action": {"type": "string", "enum": ["move", "click", "drag", "scroll"], "description": "动作类型"},
                                "x": _num("move/click 的目标 X 坐标（截图坐标），scroll 的可选 X 坐标"),
                                "y": _num("move/click 的目标 Y 坐标（截图坐标），scroll 的可选 Y 坐标"),
                                "button": {"type": "string", "enum": ["left", "right", "middle"], "description": "click/drag 的鼠标按键，默认 left"},
                                "clicks": _num("click 的点击次数：1 单击、2 双击、3 三击，默认 1"),
                                "from_x": _num("drag 起点 X 坐标（截图坐标）"),
                                "from_y": _num("drag 起点 Y 坐标（截图坐标）"),
                                "to_x": _num("drag 终点 X 坐标（截图坐标）"),
                                "to_y": _num("drag 终点 Y 坐标（截图坐标）"),
                                "direction": {"type": "string", "enum": ["up", "down"], "description": "scroll 的滚动方向"},
                                "amount": _num("scroll 滚动格数 1-20，默认 3"),
                                "duration_ms": _num("移动/拖动持续时间（毫秒）；move 与 click 默认 160，drag 默认 450"),
                                "delay_ms": _num("可选：该路动作延迟多少毫秒开始（0-3000），用于错峰并发，默认 0"),
                            },
                            "required": ["action"],
                        },
                    },
                },
                "required": ["actions"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "mouse_channels",
            "description": (
                "管理多鼠标通道（上限 40 路 = 1 个主鼠标 + 39 个子鼠标）。"
                "action=list 查看已启用通道与坐标；action=configure 用 sub_count 设置启用多少个子鼠标（0-39）；action=reset 释放所有按键并关闭子鼠标。"
                "通常直接调用 multi_mouse 即可按需自动创建子鼠标，只有需要预先准备或查询通道时才调用本工具。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["list", "configure", "reset"], "description": "管理动作，默认 list"},
                    "sub_count": _num("action=configure 时启用的子鼠标数量，0-39（加上主鼠标总计最多 40 路）"),
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "type_text",
            "description": (
                "输入文字（支持中文、英文、数字、符号和换行）。优先传入界面观察得到的输入框 ref：后端会直接用 UI 自动化的值写入接口"
                "替换该输入框内容，速度最快；不支持时会自动回退为点击输入框后用键盘输入。不传 ref 时输入到当前焦点光标处。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {"type": "string", "description": "要输入的文字，最多 4000 字；换行请用 \\n"},
                    "ref": {"type": "string", "description": "可选：输入框元素引用（如 e5）。填入时会替换该输入框原有内容；追加文字请先用 mouse_click(ref) 聚焦再调用不带 ref 的 type_text"},
                },
                "required": ["text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "press_key",
            "description": "按下一个按键或组合键。支持：enter、esc、tab、space、backspace、delete、home、end、pageup、pagedown、up/down/left/right、f1-f12、win、ctrl+c、ctrl+v、ctrl+a、ctrl+z、ctrl+s、alt+tab、alt+f4、win+r、win+d、win+e、win+l 等。",
            "parameters": {
                "type": "object",
                "properties": {
                    "key": {"type": "string", "description": "按键或组合键，例如 enter、ctrl+l、alt+tab、win"},
                    "times": _num("连续按几次，默认 1，最多 20"),
                },
                "required": ["key"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_windows",
            "description": "列出当前所有可见窗口的标题、进程名和是否最小化，用于确认某个应用是否已经打开。",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "focus_window",
            "description": "将标题包含指定文字的窗口切换到前台（必要时会从最小化恢复）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "窗口标题中的关键词（不区分大小写）"},
                },
                "required": ["title"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "launch_app",
            "description": "打开应用、文件或网址。支持常见应用名（notepad、calc、mspaint、explorer、msedge、cmd、wt）、中文别名（记事本、计算器、画图、设置、任务管理器）、文件路径、网址（https://…）以及 ms-settings: 等协议地址。",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "应用名、可执行文件名、文件路径或网址"},
                },
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "terminal_run",
            "description": (
                "在语聊 App 内置的持久终端（PowerShell，或用户在设置中切换的 CMD）里执行一条命令，返回退出码、当前目录和文本输出。"
                "适合批量查看文件、调用命令行工具、运行脚本、整理目录等任务；cd、环境变量会在多次调用之间保留。"
                "不要运行需要交互输入、会一直阻塞或打开独立窗口后不返回的程序；同一时间终端只能执行一条命令。"
                "涉及删除、覆盖、修改系统配置等不可逆操作前必须先征得用户确认。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "要执行的命令文本；可以包含多行，PowerShell 语法（若用户切换为 CMD 则用 CMD 语法）"},
                    "timeout": _num("可选：超时秒数 5-1800，不填则使用设置中的默认超时"),
                },
                "required": ["command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "wait",
            "description": "等待一段时间让界面完成加载、动画或跳转，然后系统会自动返回最新界面观察。仅在确需等待异步加载时使用，普通操作后的界面稳定由系统自动处理。",
            "parameters": {
                "type": "object",
                "properties": {
                    "seconds": {"type": "number", "description": "等待秒数，0.2 到 5 秒，默认 1"},
                },
            },
        },
    },
]

COMPUTER_USE_ADDENDUM = (
    "你当前处于「电脑模式」：用户已授权你查看其电脑屏幕，并通过工具操作鼠标、键盘和窗口来完成任务。\n"
    "观察与速度原则（结构优先）：\n"
    "1. 每轮系统会自动提供「界面元素观察」：Windows UI 自动化识别的窗口与可交互元素，每个元素带本次快照的引用（ref，如 e3）。"
    "元素树完整时系统不再附截图以节省时间和视觉 token；元素树稀疏时会同时附最新截图。\n"
    "2. 优先使用元素引用：mouse_click(ref=\"e3\") 点击按钮/菜单/标签页，type_text(ref=\"e5\", text=\"…\") 直接填写输入框（会替换原内容）。"
    "引用只在当前这次观察内有效，界面变化后系统会自动重新观察并给出新引用；不要使用上一轮已过期的引用。\n"
    "3. 需要看真实画面/布局时调用 screenshot；坐标点击时 (x,y) 仍是最新截图的像素坐标（左上角 0,0，元素树中的 @(x,y) 也使用同一截图坐标，可直接用于坐标点击）。\n"
    "4. 确定性的连续操作请用 computer_batch 一次提交（例如 click(ref)→type(text)→key(enter)，或 ctrl+a→type），只需一轮模型往返；"
    "每轮操作后先核对系统自动返回的新观察，确认生效再继续，不要盲目重复失败操作超过两次。若 computer_batch 失败会立即停止并告知第几步失败。\n"
    "5. 优先使用可靠快捷方式（启动应用、快捷键、地址栏、搜索框、元素引用、语义操作），减少逐像素点击；系统已自动处理操作后的界面稳定等待，只有确实需要等待异步加载时才调用 wait。\n"
    "6. 简短说明你正在做什么；任务完成后用简洁自然的中文总结已经完成的操作和看到的结果，不要输出内部 JSON、工具名或坐标细节。\n"
    "7. 安全边界：删除文件、覆盖文件、关闭有未保存内容的窗口、发送消息或邮件、付款下单、修改账号密码或系统设置等不可逆/影响他人的操作，必须先向用户说明并等待用户明确确认，不要擅自执行；绝不输入密码、验证码、银行卡等敏感信息。如果无法安全完成，直接说明原因。\n"
    "8. 用户在等待时可以随时中断你；每一轮都推进明确的小目标，能合并的连续步骤尽量合并，能一次确认的不要拆成多轮。\n"
    "9. 多鼠标并发：系统最多支持 40 路鼠标——1 个主鼠标（mouse=\"main\"）和最多 39 个子鼠标（mouse=\"sub-1\"…\"sub-39\"）。"
    "需要同时在多个区域操作时，优先调用 multi_mouse 一次并发执行多路动作（每路一个动作、同一通道每批不能重复）；"
    "普通单步操作继续用 mouse_click / mouse_drag / mouse_scroll，并可传 mouse 指定子鼠标。"
    "子鼠标会作为独立虚拟指针同时显示在屏幕浮层上；Windows 只有一个系统光标，所以底层点击、拖动、滚动输入会自动串行执行并在子鼠标操作后恢复主鼠标位置。"
    "需要预先启用多路通道或查看坐标时可用 mouse_channels（configure 的 sub_count 取 0-39）。\n"
    "10. 内置终端：你有一个属于语聊 App 的持久终端，用 terminal_run 执行命令（默认 PowerShell；用户也可能切换为 CMD）。终端是非交互环境：stdin 为空，Read-Host、python input() 等会立刻报错，不要运行需要人工输入、会长期阻塞、打开编辑器/分页器或前台常驻的程序；需要后台服务时用 Start-Process 等方式脱离并立即返回。命令输出会实时流式显示给用户，长任务可设置合适的 timeout。"
    "适合查看/整理文件、运行命令行程序、批量处理等不需要图形界面的步骤，比逐个点击更可靠；cd 和环境变量会在多次调用间保留。"
    "删除、覆盖、修改系统设置等不可逆操作同样必须先获得用户确认。\n"
)


def parse_tool_arguments(raw: Any) -> tuple[dict[str, Any] | None, str]:
    """Parse streamed tool-call arguments defensively."""
    if isinstance(raw, dict):
        return raw, ""
    if raw is None:
        return {}, ""
    text = str(raw).strip()
    if not text:
        return {}, ""
    try:
        obj = json.loads(text)
    except Exception as exc:
        return None, f"工具参数不是有效的 JSON：{exc}"
    if not isinstance(obj, dict):
        return None, "工具参数必须是 JSON 对象。"
    return obj, ""


def format_result_for_model(result: dict[str, Any]) -> str:
    """Compact JSON/text fed back to the model as the tool message."""
    if not result.get("ok"):
        payload: dict[str, Any] = {"ok": False, "error": result.get("error") or "操作失败"}
        for key in ("code", "results", "output", "exit_code", "cwd", "shell", "status", "truncated", "message"):
            if result.get(key) is not None and result.get(key) != "":
                payload[key] = result[key]
        return json.dumps(payload, ensure_ascii=False)
    payload = {"ok": True, "message": result.get("message") or result.get("summary") or "操作完成"}
    for key in (
        "cursor",
        "mouse",
        "windows",
        "window",
        "results",
        "elapsed_ms",
        "max_concurrency",
        "channels_used",
        "limit",
        "total",
        "subs",
        "max",
        "output",
        "exit_code",
        "cwd",
        "shell",
        "status",
        "terminal_id",
        "truncated",
        "method",
        "ref",
        "element",
        "snapshot_id",
        "element_count",
        "rich",
    ):
        if result.get(key) is not None:
            payload[key] = result[key]
    if result.get("tree_text"):
        if result.get("header"):
            payload["message"] = str(result.get("header"))
        tree = str(result.get("tree_text"))
        payload["tree"] = tree[:4000] + ("…" if len(tree) > 4000 else "")
    if "width" in result:
        payload["screen"] = {
            "width": result.get("width"),
            "height": result.get("height"),
            "display": result.get("display"),
            "display_count": result.get("display_count"),
            "display_width": result.get("display_width"),
            "display_height": result.get("display_height"),
        }
        if result.get("cursor") is not None:
            payload["cursor"] = result.get("cursor")
    return json.dumps(payload, ensure_ascii=False)