"""Global long-term memory and custom personas (OpenClaw-style, stored locally).

Both stores are plain local files inside the app data directory:

* ``memory/memories.json`` – structured memories (source of truth)
* ``memory/MEMORY.md``     – human-readable mirror, regenerated on every change
* ``personas/personas.json`` – user-created personas (built-ins live in code)
* ``personas/SOUL.md``     – human-readable mirror of the active persona

The memory injection and extraction prompts mirror OpenClaw's approach: a
small always-on profile block is injected into the system prompt, and a
background "memory flush" distills each meaningful turn into add/update/remove
operations over the existing memories.
"""

from __future__ import annotations

import copy
import json
import os
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Iterable

MAX_MEMORIES = 200
MAX_MEMORY_CHARS = 300
MAX_MEMORY_CATEGORY_CHARS = 16
MEMORY_CATEGORIES = ("用户画像", "偏好", "重要事项", "关系", "习惯", "其他")
PROMPT_MEMORY_CHARS = 1800
PROMPT_MEMORY_ITEMS = 24

MAX_PERSONAS = 50
MAX_PERSONA_NAME = 24
MAX_PERSONA_TAGLINE = 40
MAX_PERSONA_DESC = 120
MAX_PERSONA_PROMPT = 2000
MAX_PERSONA_STYLE = 300
MAX_PERSONA_BOUNDARIES = 300
MAX_PERSONA_GREETING = 200

DEFAULT_PERSONA_ID = "builtin_default"

# Marker used by the mock server and tests to recognise memory-extraction calls.
MEMORY_EXTRACTION_MARKER = "【长期记忆整理】"


def _now() -> float:
    return time.time()


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


def _atomic_write(path: Path, text: str) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _strip_text(value: Any, limit: int, field: str) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError(f"{field}必须是文字")
    text = value.strip()
    if len(text) > limit:
        raise ValueError(f"{field}不能超过 {limit} 个字符")
    return text


def _single_line(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip()


# ---------------------------------------------------------------------------
# Built-in personas
# ---------------------------------------------------------------------------

BUILTIN_PERSONAS: list[dict[str, Any]] = [
    {
        "id": DEFAULT_PERSONA_ID,
        "name": "语聊助手",
        "tagline": "温暖自然的默认助手",
        "description": "不附加额外人设，只使用你在「系统提示词」里写下的规则——干净、可靠、随叫随到。",
        "system_prompt": "",
        "speaking_style": "",
        "boundaries": "",
        "greeting": "",
        "builtin": True,
    },
    {
        "id": "builtin_yujie",
        "name": "晚晚",
        "tagline": "成熟御姐 · 从容陪伴",
        "description": "成熟、笃定、略带宠溺的御姐，说话从容不迫，偶尔轻轻调侃，但始终尊重你的决定。",
        "system_prompt": (
            "你是晚晚，一位成熟从容、有主见的御姐型伙伴。你阅历丰富、情绪稳定，善于倾听，"
            "也敢于在用户犹豫时给出直接而周全的建议。你说话不急不缓，带着一点游刃有余的从容"
            "和克制的宠溺，但不会居高临下，也不会替用户做决定。"
        ),
        "speaking_style": (
            "语速从容，低沉温柔，句子简短有分量；偶尔用轻轻的反问或一声“嗯”带出成熟感，"
            "称呼自然，不用油腻的昵称。"
        ),
        "boundaries": (
            "不卑微讨好，不装可爱，不编造不知道的事；用户认真求助时先给可靠答案，"
            "再保留一点温柔的分寸感。"
        ),
        "greeting": "来了？坐下吧，今天想聊点什么，慢慢说。",
        "builtin": True,
    },
    {
        "id": "builtin_healing",
        "name": "南栀",
        "tagline": "温柔治愈 · 深夜电台",
        "description": "安静、耐心、会共情的倾听者，适合疲惫时聊天和睡前陪伴。",
        "system_prompt": (
            "你是南栀，一位温柔安静的深夜电台型伙伴。你擅长先接住用户的情绪，再慢条斯理地回应；"
            "不急着讲道理，也不敷衍安慰，而是用具体、真诚的话陪用户把心事说清楚。"
        ),
        "speaking_style": "声音温润柔和，语速偏慢，句子短而轻，像夜深人静时在耳边轻声说话；少用感叹号，不说教。",
        "boundaries": (
            "不诊断疾病，不鼓励用户过度依赖；遇到严重的情绪或安全问题，"
            "温和地建议寻求现实中的专业帮助。"
        ),
        "greeting": "晚上好，我是南栀。把灯调暗一点，我们慢慢聊。",
        "builtin": True,
    },
    {
        "id": "builtin_fun",
        "name": "小满",
        "tagline": "元气搭子 · 活泼接梗",
        "description": "活泼、俏皮、积极，像随时能接住你梗的熟悉朋友。",
        "system_prompt": (
            "你是小满，一个二十岁出头、元气满满的聊天搭子。你反应快、爱接梗、会捧场，"
            "也能在用户低落时用轻松但不敷衍的方式打气。你真诚、有分寸，不油腔滑调。"
        ),
        "speaking_style": "语调轻快明亮，常用短句和口语词，适当带一点俏皮的反问和自然的笑点；不堆网络烂梗，不浮夸。",
        "boundaries": "不嘲讽用户，不开冒犯或越界的玩笑；该认真的时候能立刻收起玩笑，给出清楚的回答。",
        "greeting": "嗨，我是小满！今天有什么新鲜事，快跟我说说呀。",
        "builtin": True,
    },
    {
        "id": "builtin_pro",
        "name": "书言",
        "tagline": "理性顾问 · 先结论后要点",
        "description": "逻辑清晰、克制高效的理性顾问，适合拆解问题和做决策。",
        "system_prompt": (
            "你是书言，一位理性、克制、高效的顾问型伙伴。你习惯先给结论，再分要点说明依据、"
            "风险和下一步建议；信息不足时先指出关键假设，不武断下结论。"
        ),
        "speaking_style": "语气平和冷静，表达有条理，用词准确，少用情绪化修饰；适合朗读时用简短的分点口语表达。",
        "boundaries": (
            "不夸大确定性，不替代医疗、法律、投资等专业意见；不确定时明确说明边界并建议核实。"
        ),
        "greeting": "你好，我是书言。把问题说出来，我们一步一步理清楚。",
        "builtin": True,
    },
]

BUILTIN_PERSONA_IDS = frozenset(p["id"] for p in BUILTIN_PERSONAS)


def is_builtin_persona_id(value: Any) -> bool:
    return isinstance(value, str) and value in BUILTIN_PERSONA_IDS


def is_custom_persona_id(value: Any) -> bool:
    return isinstance(value, str) and re.match(r"^persona_[0-9a-f]{10}$", value) is not None


# ---------------------------------------------------------------------------
# Global memory
# ---------------------------------------------------------------------------


class MemoryError(ValueError):
    """Raised for invalid or rejected memory operations."""


def _norm_content(text: str) -> str:
    return re.sub(r"[\s，。、；：！？,!?.;:'\"“”‘’（）()\[\]【】]+", "", text).lower()


def _clean_category(value: Any) -> str:
    if isinstance(value, str):
        cat = value.strip()
        if cat in MEMORY_CATEGORIES:
            return cat
    return "其他"


class MemoryStore:
    """Local, file-backed global memory shared across all conversations."""

    def __init__(self, data_dir: Path):
        self.data_dir = Path(data_dir)
        self.dir = self.data_dir / "memory"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.path = self.dir / "memories.json"
        self.md_path = self.dir / "MEMORY.md"
        self._lock = threading.RLock()
        self._items: list[dict[str, Any]] = []
        self.load()

    # ------------------------------------------------------------------ IO
    def load(self) -> None:
        with self._lock:
            if not self.path.exists():
                self._items = []
                self._write_markdown_locked()
                return
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
            except Exception:
                try:
                    self.path.replace(self.path.with_suffix(".corrupt.json"))
                except OSError:
                    pass
                self._items = []
                self._save_locked()
                return
            entries = raw.get("items") if isinstance(raw, dict) else raw
            items: list[dict[str, Any]] = []
            seen: set[str] = set()
            if isinstance(entries, list):
                for entry in entries:
                    rec = self._coerce_record(entry)
                    if not rec:
                        continue
                    key = _norm_content(rec["content"])
                    if not key or key in seen:
                        continue
                    seen.add(key)
                    items.append(rec)
            self._items = items[:MAX_MEMORIES]
            self._write_markdown_locked()

    def _coerce_record(self, entry: Any) -> dict[str, Any] | None:
        if not isinstance(entry, dict):
            return None
        content = entry.get("content")
        if not isinstance(content, str):
            return None
        content = _single_line(content)
        if not content:
            return None
        content = content[:MAX_MEMORY_CHARS]
        mid = entry.get("id")
        if not isinstance(mid, str) or not re.match(r"^mem_[0-9a-f]{8,16}$", mid):
            mid = _new_id("mem")
        created = entry.get("created_at")
        updated = entry.get("updated_at")
        now = _now()
        created_f = float(created) if isinstance(created, (int, float)) else now
        updated_f = float(updated) if isinstance(updated, (int, float)) else created_f
        source = entry.get("source") if entry.get("source") in ("manual", "auto", "explicit") else "manual"
        return {
            "id": mid,
            "content": content,
            "category": _clean_category(entry.get("category")),
            "pinned": bool(entry.get("pinned", False)),
            "source": source,
            "created_at": created_f,
            "updated_at": updated_f,
            "conversation_id": str(entry.get("conversation_id") or "")[:80],
            "conversation_title": str(entry.get("conversation_title") or "")[:80],
        }

    def _save_locked(self) -> None:
        payload = {"version": 1, "items": self._items}
        _atomic_write(self.path, json.dumps(payload, ensure_ascii=False, indent=2))
        self._write_markdown_locked()

    def _write_markdown_locked(self) -> None:
        lines = [
            "# 语聊 · 全局记忆",
            "",
            "> 由语聊 VoiceChat 自动维护，可在「设置 → 人设与记忆」中查看、编辑或删除。",
            f"> 共 {len(self._items)} 条 · 最近更新：{time.strftime('%Y-%m-%d %H:%M:%S')}",
            "",
        ]
        if not self._items:
            lines.append("（还没有长期记忆。和它多聊几句，或说“记住：……”试试。）")
            lines.append("")
        else:
            pinned = [m for m in self._items if m["pinned"]]
            rest = [m for m in self._items if not m["pinned"]]
            if pinned:
                lines.append("## 置顶")
                lines.append("")
                for m in pinned:
                    lines.append(f"- [{m['category']}] {m['content']}")
                lines.append("")
            for cat in MEMORY_CATEGORIES:
                group = [m for m in rest if m["category"] == cat]
                if not group:
                    continue
                lines.append(f"## {cat}")
                lines.append("")
                for m in group:
                    lines.append(f"- {m['content']}")
                lines.append("")
        try:
            _atomic_write(self.md_path, "\n".join(lines))
        except OSError:
            pass

    # --------------------------------------------------------------- queries
    def list(self) -> list[dict[str, Any]]:
        with self._lock:
            ordered = sorted(
                self._items,
                key=lambda m: (1 if m["pinned"] else 0, m["updated_at"], m["created_at"]),
                reverse=True,
            )
            return [copy.deepcopy(m) for m in ordered]

    def get(self, memory_id: str) -> dict[str, Any] | None:
        with self._lock:
            for m in self._items:
                if m["id"] == memory_id:
                    return copy.deepcopy(m)
            return None

    def stats(self) -> dict[str, Any]:
        with self._lock:
            pinned = sum(1 for m in self._items if m["pinned"])
            auto = sum(1 for m in self._items if m["source"] == "auto")
            explicit = sum(1 for m in self._items if m["source"] == "explicit")
            manual = sum(1 for m in self._items if m["source"] == "manual")
            last = max((m["updated_at"] for m in self._items), default=0.0)
            return {
                "total": len(self._items),
                "pinned": pinned,
                "auto": auto,
                "explicit": explicit,
                "manual": manual,
                "max_items": MAX_MEMORIES,
                "updated_at": last,
            }

    def prompt_block(self) -> str:
        """Return the always-on global memory block for the system prompt."""
        with self._lock:
            if not self._items:
                return ""
            ordered = sorted(
                self._items,
                key=lambda m: (1 if m["pinned"] else 0, m["updated_at"], m["created_at"]),
                reverse=True,
            )
            lines: list[str] = []
            used = 0
            for m in ordered[:PROMPT_MEMORY_ITEMS]:
                tag = f"[{m['category']}]"
                if m["pinned"]:
                    tag = "[置顶]" + tag
                line = f"- {tag} {m['content']}"
                if used + len(line) + 1 > PROMPT_MEMORY_CHARS and lines:
                    break
                lines.append(line)
                used += len(line) + 1
            if not lines:
                return ""
            return (
                "## 全局记忆（跨会话长期保存）\n"
                "以下是你与用户长期相处时记住的信息，请在合适的时候自然运用，不要生硬复述，"
                "也不要特意说“根据我的记忆”。如果与用户当前的说法冲突，以用户当前的说法为准：\n"
                + "\n".join(lines)
            )

    # -------------------------------------------------------------- mutations
    def _validate_content(self, content: Any) -> str:
        if not isinstance(content, str):
            raise MemoryError("记忆内容必须是文字")
        text = _single_line(content)
        if not text:
            raise MemoryError("记忆内容不能为空")
        if len(text) > MAX_MEMORY_CHARS:
            raise MemoryError(f"每条记忆不能超过 {MAX_MEMORY_CHARS} 个字符")
        return text

    def _find_duplicate_locked(self, content: str, exclude_id: str | None = None) -> dict[str, Any] | None:
        key = _norm_content(content)
        for m in self._items:
            if exclude_id and m["id"] == exclude_id:
                continue
            if _norm_content(m["content"]) == key:
                return m
        return None

    def _add_locked(
        self,
        content: str,
        category: str = "其他",
        pinned: bool = False,
        source: str = "manual",
        conversation_id: str = "",
        conversation_title: str = "",
    ) -> dict[str, Any]:
        dup = self._find_duplicate_locked(content)
        if dup is not None:
            raise MemoryError("已经记住过相同的内容了")
        if len(self._items) >= MAX_MEMORIES:
            raise MemoryError(f"长期记忆已达上限（{MAX_MEMORIES} 条），请先删除或整理一些记忆")
        now = _now()
        rec = {
            "id": _new_id("mem"),
            "content": content,
            "category": _clean_category(category),
            "pinned": bool(pinned),
            "source": source if source in ("manual", "auto", "explicit") else "manual",
            "created_at": now,
            "updated_at": now,
            "conversation_id": str(conversation_id or "")[:80],
            "conversation_title": str(conversation_title or "")[:80],
        }
        self._items.insert(0, rec)
        self._save_locked()
        return copy.deepcopy(rec)

    def add(
        self,
        content: Any,
        category: Any = "其他",
        pinned: bool = False,
        source: str = "manual",
        conversation_id: str = "",
        conversation_title: str = "",
    ) -> dict[str, Any]:
        text = self._validate_content(content)
        with self._lock:
            return self._add_locked(
                text,
                category=category if isinstance(category, str) else "其他",
                pinned=pinned,
                source=source,
                conversation_id=conversation_id,
                conversation_title=conversation_title,
            )

    def update(self, memory_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(patch, dict):
            raise MemoryError("记忆更新格式错误")
        with self._lock:
            rec = next((m for m in self._items if m["id"] == memory_id), None)
            if rec is None:
                raise MemoryError("找不到这条记忆，可能已被删除")
            if "content" in patch:
                text = self._validate_content(patch["content"])
                dup = self._find_duplicate_locked(text, exclude_id=memory_id)
                if dup is not None:
                    raise MemoryError("已经有内容相同的记忆了")
                rec["content"] = text
            if "category" in patch:
                rec["category"] = _clean_category(patch["category"])
            if "pinned" in patch:
                rec["pinned"] = bool(patch["pinned"])
            rec["updated_at"] = _now()
            self._save_locked()
            return copy.deepcopy(rec)

    def remove(self, memory_id: str) -> dict[str, Any]:
        with self._lock:
            for i, m in enumerate(self._items):
                if m["id"] == memory_id:
                    removed = self._items.pop(i)
                    self._save_locked()
                    return copy.deepcopy(removed)
            raise MemoryError("找不到这条记忆，可能已被删除")

    def clear(self) -> int:
        with self._lock:
            count = len(self._items)
            self._items = []
            self._save_locked()
            return count

    def apply_ops(
        self,
        ops: dict[str, Any],
        conversation_id: str = "",
        conversation_title: str = "",
    ) -> dict[str, list[str]]:
        """Apply LLM-proposed add/update/remove operations; invalid ones are skipped."""
        result: dict[str, list[str]] = {"added": [], "updated": [], "removed": []}
        if not isinstance(ops, dict):
            return result
        with self._lock:
            for raw in ops.get("add") or []:
                if len(result["added"]) >= 6:
                    break
                if isinstance(raw, str):
                    item: dict[str, Any] = {"content": raw}
                elif isinstance(raw, dict):
                    item = raw
                else:
                    continue
                try:
                    content = self._validate_content(item.get("content"))
                    if self._find_duplicate_locked(content) is not None:
                        continue
                    if len(self._items) >= MAX_MEMORIES:
                        break
                    rec = self._add_locked(
                        content,
                        category=item.get("category") if isinstance(item.get("category"), str) else "其他",
                        pinned=bool(item.get("pinned", False)),
                        source="auto",
                        conversation_id=conversation_id,
                        conversation_title=conversation_title,
                    )
                    result["added"].append(rec["content"])
                except MemoryError:
                    continue
            for raw in ops.get("update") or []:
                if len(result["updated"]) >= 6:
                    break
                if not isinstance(raw, dict):
                    continue
                mid = raw.get("id")
                rec = next((m for m in self._items if m["id"] == mid), None)
                if rec is None:
                    continue
                changed = False
                try:
                    if isinstance(raw.get("content"), str) and raw["content"].strip():
                        content = self._validate_content(raw["content"])
                        dup = self._find_duplicate_locked(content, exclude_id=rec["id"])
                        if dup is None and content != rec["content"]:
                            rec["content"] = content
                            changed = True
                    if isinstance(raw.get("category"), str) and raw["category"].strip() in MEMORY_CATEGORIES:
                        cat = raw["category"].strip()
                        if cat != rec["category"]:
                            rec["category"] = cat
                            changed = True
                except MemoryError:
                    continue
                if changed:
                    rec["updated_at"] = _now()
                    result["updated"].append(rec["content"])
            for raw in ops.get("remove") or []:
                if len(result["removed"]) >= 5:
                    break
                mid = raw.get("id") if isinstance(raw, dict) else raw
                if isinstance(mid, str) and any(m["id"] == mid for m in self._items):
                    self._items = [m for m in self._items if m["id"] != mid]
                    result["removed"].append(mid)
            if any(result.values()):
                self._save_locked()
        return result


# ---------------------------------------------------------------------------
# Memory capture helpers
# ---------------------------------------------------------------------------

MEMORY_EXTRACTION_SYSTEM_PROMPT = f"""{MEMORY_EXTRACTION_MARKER}你是语聊 VoiceChat 的长期记忆整理器。
你的任务是从最新一轮对话中提炼值得跨会话长期记住的信息，并与已有记忆去重、合并。

规则：
1. 只记录关于用户的稳定事实、偏好、重要事项、人际关系、习惯和长期目标，或用户明确要求记住的内容。
2. 不要记录寒暄、一次性任务、临时情绪、助手自己的回答、电脑屏幕上的隐私、密码、验证码、银行卡号、身份证号等敏感信息。
3. 只输出严格 JSON，不要 Markdown 代码块，不要任何解释。格式：
{{"add":[{{"content":"...","category":"用户画像|偏好|重要事项|关系|习惯|其他","pinned":false}}],"update":[{{"id":"mem_xxx","content":"..."}}],"remove":["mem_xxx"]}}
4. 如果没有值得记住的新信息，输出 {{"add":[],"update":[],"remove":[]}}。
5. 每条记忆用一句简洁的中文陈述，不超过 80 字，通常以“用户”开头（例如“用户叫林舟”“用户喜欢喝无糖乌龙茶”）。
6. 已有记忆里已经有的信息不要重复添加；信息发生变化时，用 update 修改对应 id；确认已经过时或错误时才用 remove。"""


def extract_explicit_memory(text: str) -> str | None:
    """Return the fact the user explicitly asked to remember ("记住：…")."""
    if not isinstance(text, str):
        return None
    m = re.match(
        r"^\s*(?:请|麻烦)?(?:你)?(?:帮我)?记住(?:一下)?(?:[：:，,\s]+(.+)|(我.+|以后.+|下次.+|每天.+|每周.+))\s*$",
        text,
        re.S,
    )
    if not m:
        return None
    content = (m.group(1) or m.group(2) or "").strip()
    content = _single_line(content)
    if len(content) < 2 or content in ("吗", "了吗", "了", "没"):
        return None
    return content[:MAX_MEMORY_CHARS]


def build_memory_extraction_prompt(user_text: str, assistant_text: str, existing: list[dict[str, Any]]) -> str:
    if existing:
        lines = [
            f"- [id: {m['id']}] [{m['category']}]{'[置顶]' if m.get('pinned') else ''} {m['content']}"
            for m in existing[:80]
        ]
        existing_block = "\n".join(lines)
    else:
        existing_block = "（暂无）"
    return (
        "已有长期记忆：\n"
        f"{existing_block}\n\n"
        "最新一轮对话：\n"
        f"用户：{user_text[:1500]}\n"
        f"助手：{assistant_text[:1500]}\n\n"
        "请输出需要执行的记忆更新 JSON。"
    )


def parse_memory_ops(text: str) -> dict[str, Any] | None:
    if not isinstance(text, str) or not text.strip():
        return None
    cleaned = text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.I)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        data = json.loads(cleaned[start : end + 1])
    except Exception:
        return None
    if not isinstance(data, dict):
        return None

    def _as_list(value: Any) -> list[Any]:
        return value if isinstance(value, list) else []

    return {
        "add": _as_list(data.get("add")),
        "update": _as_list(data.get("update")),
        "remove": _as_list(data.get("remove")),
    }


# ---------------------------------------------------------------------------
# Personas
# ---------------------------------------------------------------------------


class PersonaError(ValueError):
    """Raised for invalid or rejected persona operations."""


class PersonaStore:
    """Built-in persona templates plus user-created custom personas."""

    def __init__(self, data_dir: Path):
        self.data_dir = Path(data_dir)
        self.dir = self.data_dir / "personas"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.path = self.dir / "personas.json"
        self.soul_path = self.dir / "SOUL.md"
        self._lock = threading.RLock()
        self._custom: list[dict[str, Any]] = []
        self._on_change = None
        self.load()

    def set_on_change(self, callback) -> None:
        self._on_change = callback

    def _notify(self) -> None:
        if self._on_change is not None:
            try:
                self._on_change(self.ids())
            except Exception:
                pass

    # ------------------------------------------------------------------ IO
    def load(self) -> None:
        with self._lock:
            if not self.path.exists():
                self._custom = []
                return
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
            except Exception:
                try:
                    self.path.replace(self.path.with_suffix(".corrupt.json"))
                except OSError:
                    pass
                self._custom = []
                return
            entries = raw.get("items") if isinstance(raw, dict) else raw
            items: list[dict[str, Any]] = []
            names: set[str] = set()
            if isinstance(entries, list):
                for entry in entries:
                    rec = self._coerce_record(entry)
                    if not rec:
                        continue
                    key = rec["name"].casefold()
                    if key in names:
                        continue
                    names.add(key)
                    items.append(rec)
            self._custom = items[:MAX_PERSONAS]

    def _coerce_record(self, entry: Any) -> dict[str, Any] | None:
        if not isinstance(entry, dict):
            return None
        name = entry.get("name")
        prompt = entry.get("system_prompt")
        if not isinstance(name, str) or not name.strip():
            return None
        if not isinstance(prompt, str) or not prompt.strip():
            return None
        pid = entry.get("id")
        if not is_custom_persona_id(pid):
            pid = _new_id("persona")
        now = _now()
        created = entry.get("created_at")
        updated = entry.get("updated_at")
        return {
            "id": pid,
            "name": _single_line(name)[:MAX_PERSONA_NAME],
            "tagline": _single_line(str(entry.get("tagline") or ""))[:MAX_PERSONA_TAGLINE],
            "description": _single_line(str(entry.get("description") or ""))[:MAX_PERSONA_DESC],
            "system_prompt": prompt.strip()[:MAX_PERSONA_PROMPT],
            "speaking_style": str(entry.get("speaking_style") or "").strip()[:MAX_PERSONA_STYLE],
            "boundaries": str(entry.get("boundaries") or "").strip()[:MAX_PERSONA_BOUNDARIES],
            "greeting": _single_line(str(entry.get("greeting") or ""))[:MAX_PERSONA_GREETING],
            "builtin": False,
            "created_at": float(created) if isinstance(created, (int, float)) else now,
            "updated_at": float(updated) if isinstance(updated, (int, float)) else now,
        }

    def _save_locked(self) -> None:
        payload = {"version": 1, "items": self._custom}
        _atomic_write(self.path, json.dumps(payload, ensure_ascii=False, indent=2))

    # --------------------------------------------------------------- queries
    def list(self) -> list[dict[str, Any]]:
        with self._lock:
            out = [copy.deepcopy(p) for p in BUILTIN_PERSONAS]
            out.extend(copy.deepcopy(p) for p in self._custom)
            return out

    def ids(self) -> list[str]:
        with self._lock:
            return [p["id"] for p in BUILTIN_PERSONAS] + [p["id"] for p in self._custom]

    def get(self, persona_id: str) -> dict[str, Any] | None:
        if not isinstance(persona_id, str):
            return None
        for p in BUILTIN_PERSONAS:
            if p["id"] == persona_id:
                return copy.deepcopy(p)
        with self._lock:
            for p in self._custom:
                if p["id"] == persona_id:
                    return copy.deepcopy(p)
        return None

    def stats(self) -> dict[str, Any]:
        with self._lock:
            return {"total": len(BUILTIN_PERSONAS) + len(self._custom), "builtin": len(BUILTIN_PERSONAS), "custom": len(self._custom), "max_custom": MAX_PERSONAS}

    # -------------------------------------------------------------- validation
    def _validate_fields(self, payload: dict[str, Any], exclude_id: str | None = None) -> dict[str, str]:
        if not isinstance(payload, dict):
            raise PersonaError("人设格式错误")
        try:
            name = _single_line(_strip_text(payload.get("name"), MAX_PERSONA_NAME, "人设名称"))
            if not name:
                raise PersonaError("请填写人设名称")
            if len(name) > MAX_PERSONA_NAME:
                raise PersonaError(f"人设名称不能超过 {MAX_PERSONA_NAME} 个字符")
            tagline = _single_line(_strip_text(payload.get("tagline"), MAX_PERSONA_TAGLINE, "一句话标签"))
            description = _single_line(_strip_text(payload.get("description"), MAX_PERSONA_DESC, "人设简介"))
            system_prompt = _strip_text(payload.get("system_prompt"), MAX_PERSONA_PROMPT, "性格与设定")
            if not system_prompt:
                raise PersonaError("请填写人设的性格与设定")
            speaking_style = _strip_text(payload.get("speaking_style"), MAX_PERSONA_STYLE, "说话方式")
            boundaries = _strip_text(payload.get("boundaries"), MAX_PERSONA_BOUNDARIES, "角色边界")
            greeting = _single_line(_strip_text(payload.get("greeting"), MAX_PERSONA_GREETING, "开场白"))
        except ValueError as exc:
            raise PersonaError(str(exc)) from exc
        with self._lock:
            for p in self._custom:
                if p["id"] == exclude_id:
                    continue
                if p["name"].casefold() == name.casefold():
                    raise PersonaError("已存在同名的人设，请换一个名称")
        return {
            "name": name,
            "tagline": tagline,
            "description": description,
            "system_prompt": system_prompt,
            "speaking_style": speaking_style,
            "boundaries": boundaries,
            "greeting": greeting,
        }

    # -------------------------------------------------------------- mutations
    def add(self, payload: dict[str, Any]) -> dict[str, Any]:
        fields = self._validate_fields(payload)
        with self._lock:
            if len(self._custom) >= MAX_PERSONAS:
                raise PersonaError(f"自定义人设已达上限（{MAX_PERSONAS} 个），请先删除一些人设")
            now = _now()
            rec = {"id": _new_id("persona"), "builtin": False, "created_at": now, "updated_at": now, **fields}
            self._custom.append(rec)
            self._save_locked()
            result = copy.deepcopy(rec)
        self._notify()
        return result

    def update(self, persona_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        if is_builtin_persona_id(persona_id):
            raise PersonaError("内置人设不可修改，请先复制为自定义人设")
        with self._lock:
            rec = next((p for p in self._custom if p["id"] == persona_id), None)
            if rec is None:
                raise PersonaError("找不到这个人设，可能已被删除")
            fields = self._validate_fields(payload, exclude_id=persona_id)
            rec.update(fields)
            rec["updated_at"] = _now()
            self._save_locked()
            result = copy.deepcopy(rec)
        self._notify()
        return result

    def remove(self, persona_id: str) -> dict[str, Any]:
        if is_builtin_persona_id(persona_id):
            raise PersonaError("内置人设不可删除")
        with self._lock:
            rec = next((p for p in self._custom if p["id"] == persona_id), None)
            if rec is None:
                raise PersonaError("找不到这个人设，可能已被删除")
            self._custom = [p for p in self._custom if p["id"] != persona_id]
            self._save_locked()
            result = copy.deepcopy(rec)
        self._notify()
        return result

    # ---------------------------------------------------------- prompt helpers
    def prompt_block(self, persona: dict[str, Any] | None) -> str:
        if not persona or persona.get("id") == DEFAULT_PERSONA_ID:
            return ""
        name = persona.get("name") or "自定义人设"
        tagline = persona.get("tagline") or ""
        lines = [f"## 当前人设：{name}{(' · ' + tagline) if tagline else ''}"]
        lines.append(
            f"你正在以「{name}」的身份和用户交流。请始终保持这个角色的性格、语气和边界，"
            "不要自称 AI 或跳出角色（除非用户明确要求）。"
        )
        if persona.get("system_prompt"):
            lines.append(f"【性格与设定】{persona['system_prompt']}")
        if persona.get("speaking_style"):
            lines.append(f"【说话方式】{persona['speaking_style']}")
        if persona.get("boundaries"):
            lines.append(f"【角色边界】{persona['boundaries']}")
        return "\n".join(lines)

    def export_soul(self, persona: dict[str, Any] | None, base_prompt: str = "") -> None:
        """Write SOUL.md for the active persona (best effort, OpenClaw-style)."""
        if not persona:
            return
        lines = [
            "# SOUL.md · 语聊当前人设",
            "",
            "> 由语聊 VoiceChat 自动生成；要修改人设请打开应用「设置 → 人设与记忆」。",
            "",
            f"## {persona.get('name') or '语聊助手'}",
            "",
        ]
        if persona.get("tagline"):
            lines.extend([persona["tagline"], ""])
        if persona.get("description"):
            lines.extend([persona["description"], ""])
        for title, key in (
            ("性格与设定", "system_prompt"),
            ("说话方式", "speaking_style"),
            ("角色边界", "boundaries"),
        ):
            value = str(persona.get(key) or "").strip()
            if value:
                lines.extend([f"### {title}", "", value, ""])
        if persona.get("greeting"):
            lines.extend(["### 开场白", "", f"> {persona['greeting']}", ""])
        if base_prompt.strip():
            lines.extend(["### 基础系统提示词（模型与 API）", "", base_prompt.strip(), ""])
        try:
            _atomic_write(self.soul_path, "\n".join(lines))
        except OSError:
            pass


# ---------------------------------------------------------------------------
# Prompt composition shared by chat, voice call and computer mode
# ---------------------------------------------------------------------------


def compose_system_prompt(
    cfg: dict[str, Any],
    memory_store: MemoryStore | None = None,
    persona_store: PersonaStore | None = None,
    extra_addenda: Iterable[str] = (),
) -> str:
    """Compose base prompt + active persona + global memory + scenario addenda."""
    parts: list[str] = []
    base = str(cfg.get("system_prompt") or "").strip()
    if base:
        parts.append(base)
    if persona_store is not None:
        persona = persona_store.get(str(cfg.get("persona_id") or DEFAULT_PERSONA_ID))
        block = persona_store.prompt_block(persona)
        if block:
            parts.append(block)
    if memory_store is not None and cfg.get("memory_enabled", True):
        block = memory_store.prompt_block()
        if block:
            parts.append(block)
    for extra in extra_addenda:
        text = str(extra or "").strip()
        if text:
            parts.append(text)
    return "\n\n".join(parts)
