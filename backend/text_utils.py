"""Text helpers shared by TTS and transcript handling."""

from __future__ import annotations

import re

_FENCE_RE = re.compile(r"```[\s\S]*?```")
_IMAGE_RE = re.compile(r"!\[([^\]]*)\]\([^)]*\)")
_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]*\)")
_INLINE_CODE_RE = re.compile(r"`([^`]*)`")
_HTML_TAG_RE = re.compile(r"<[^>]{1,200}>")
_URL_RE = re.compile(r"(?:https?://|www\.)[^\s，。！？、；：）】》]+", re.I)
_HEADING_RE = re.compile(r"(?m)^[ \t]{0,3}#{1,6}[ \t]*")
_QUOTE_RE = re.compile(r"(?m)^[ \t]{0,3}>[ \t]?")
_LIST_RE = re.compile(r"(?m)^[ \t]*(?:[-*+•·]|\d{1,2}[.)、])[ \t]+")
_TABLE_SEP_RE = re.compile(r"(?m)^[ \t]*\|?(?:[ \t]*:?-{2,}:?[ \t]*\|)+[ \t]*:?-{0,}:?[ \t]*\|?[ \t]*$")
_HR_RE = re.compile(r"(?m)^[ \t]*(?:[-*_][ \t]*){3,}$")
_EMPHASIS_RE = re.compile(r"(\*\*|__|~~|\*|_)")
_EMOJI_RE = re.compile(
    "["
    "\U0001F000-\U0001FAFF"
    "\U0001F1E6-\U0001F1FF"
    "\u2600-\u27BF"
    "\u2B00-\u2BFF"
    "\uFE0F\u200D\u20E3\u3030\u303D"
    "]"
)
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_MULTI_PUNCT_RE = re.compile(r"([，。！？；：、,.!?;:])\1+")
_SPACE_RE = re.compile(r"[ \t\u00a0]+")
_BLANK_RE = re.compile(r"\n{3,}")
_CJK = "\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff"
_CJK_SPACE_RE = re.compile(rf"(?<=[{_CJK}])\s+(?=[{_CJK}])")

_SYMBOL_REPLACEMENTS = {
    "→": "到",
    "←": "从",
    "⇒": "所以",
    "×": "乘以",
    "÷": "除以",
    "≈": "约等于",
    "≠": "不等于",
    "≤": "小于等于",
    "≥": "大于等于",
    "℃": "摄氏度",
    "®": "",
    "©": "",
    "™": "",
    "&": "和",
    "|": "，",
    "/": "或",
}

_SENTENCE_END_RE = re.compile(r"(?<=[。！？!?；;…])|(?<=[.])(?=\s|$)|(?<=\n)")
_COMMA_SPLIT_RE = re.compile(r"(?<=[，,、：:])")


def clean_transcript(text: str) -> str:
    if not text:
        return ""
    text = _CONTROL_RE.sub("", str(text)).strip()
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def clean_for_speech(text: str) -> str:
    """Turn Markdown-ish assistant output into speakable plain text."""
    if not text:
        return ""
    s = str(text).replace("\r\n", "\n").replace("\r", "\n")
    s = _FENCE_RE.sub("\n代码块已省略。\n", s)
    s = _TABLE_SEP_RE.sub("\n", s)
    s = _HR_RE.sub("\n", s)
    s = _IMAGE_RE.sub("", s)
    s = _LINK_RE.sub(r"\1", s)
    s = _URL_RE.sub("", s)
    s = _INLINE_CODE_RE.sub(r"\1", s)
    s = _HTML_TAG_RE.sub("", s)
    s = _HEADING_RE.sub("", s)
    s = _QUOTE_RE.sub("", s)
    s = _LIST_RE.sub("", s)
    s = _EMPHASIS_RE.sub("", s)
    s = s.replace("|", "，").replace("`", "")
    s = _CONTROL_RE.sub("", s)
    s = _EMOJI_RE.sub("", s)
    for old, new in _SYMBOL_REPLACEMENTS.items():
        s = s.replace(old, new)
    s = _MULTI_PUNCT_RE.sub(r"\1", s)
    s = _SPACE_RE.sub(" ", s)
    s = _CJK_SPACE_RE.sub("", s)
    s = _BLANK_RE.sub("\n\n", s)
    # Remove stray leading punctuation left behind by list markers / markdown.
    lines = []
    for line in s.split("\n"):
        line = line.strip().lstrip("，。；：、,.;: ").strip()
        line = _MULTI_PUNCT_RE.sub(r"\1", line)
        if line and re.search(r"[0-9A-Za-z\u3400-\u9fff]", line):
            lines.append(line)
    s = "\n".join(lines).strip()
    if not re.search(r"[0-9A-Za-z\u3400-\u9fff]", s):
        return ""
    return s


def _hard_split(part: str, limit: int) -> list[str]:
    """Split an overly long clause at commas/spaces, or hard-cut as a last resort."""
    out: list[str] = []
    pieces = [p for p in _COMMA_SPLIT_RE.split(part) if p]
    buf = ""
    for piece in pieces:
        while len(piece) > limit:
            if buf:
                out.append(buf.strip())
                buf = ""
            out.append(piece[:limit].strip())
            piece = piece[limit:]
        if len(buf) + len(piece) <= limit:
            buf += piece
        else:
            if buf:
                out.append(buf.strip())
            buf = piece
    if buf.strip():
        out.append(buf.strip())
    # If a single clause is still too long and has no commas (e.g. English text),
    # split on spaces when possible.
    final: list[str] = []
    for chunk in out:
        if len(chunk) <= limit:
            final.append(chunk)
            continue
        words = chunk.split(" ")
        if len(words) > 1:
            cur = ""
            for w in words:
                if len(cur) + len(w) + 1 <= limit:
                    cur = (cur + " " + w).strip()
                else:
                    if cur:
                        final.append(cur)
                    cur = w
            if cur:
                final.append(cur)
        else:
            for i in range(0, len(chunk), limit):
                final.append(chunk[i : i + limit])
    return [c.strip() for c in final if c.strip()]


def split_sentences(text: str, first_limit: int = 28, limit: int = 64) -> list[str]:
    """Split cleaned text into speakable chunks.

    The first sentence is emitted on its own (shortened if needed) so playback
    can begin as soon as possible, while later sentences are grouped up to
    ``limit`` characters for smoother prosody and fewer synthesis calls.
    """
    s = clean_for_speech(text)
    if not s:
        return []
    sentences: list[str] = []
    paragraphs = [p.strip() for p in re.split(r"\n+", s) if p.strip()]
    for para in paragraphs:
        parts: list[str] = []
        for raw in _SENTENCE_END_RE.split(para):
            raw = (raw or "").strip()
            if not raw:
                continue
            if parts and not re.search(r"[。！？!?；;….!?]$", parts[-1]):
                parts[-1] += raw
            else:
                parts.append(raw)
        sentences.extend(parts)
    if not sentences:
        return []

    chunks: list[str] = []
    first = sentences[0]
    if len(first) > first_limit:
        subs = _hard_split(first, first_limit)
        chunks.append(subs[0])
        rest = subs[1:] + sentences[1:]
    else:
        chunks.append(first)
        rest = sentences[1:]

    buf = ""
    for part in rest:
        subs = _hard_split(part, limit) if len(part) > limit else [part]
        for sub in subs:
            if not buf:
                buf = sub
            else:
                joined = _join_chunk(buf, sub)
                if len(joined) <= limit:
                    buf = joined
                else:
                    chunks.append(buf.strip())
                    buf = sub
            if len(buf) >= limit:
                chunks.append(buf.strip())
                buf = ""
    if buf.strip():
        chunks.append(buf.strip())
    return [c for c in chunks if clean_for_speech(c)]


def _join_chunk(a: str, b: str) -> str:
    if not a:
        return b
    if not b:
        return a
    # Do not add a space between CJK characters; add one between Latin words.
    if re.search(r"[A-Za-z0-9]$", a) and re.match(r"[A-Za-z0-9]", b):
        return a + " " + b
    if re.search(r"[A-Za-z0-9.,!?;:]$", a) and re.match(r"[A-Za-z0-9]", b):
        return a + " " + b
    return a + b


def limit_text(text: str, max_chars: int = 2400) -> str:
    """Limit TTS text while trying to stop on a natural boundary."""
    cleaned = clean_for_speech(text)
    if len(cleaned) <= max_chars:
        return cleaned
    cut = cleaned[:max_chars]
    idx = max(cut.rfind("。"), cut.rfind("！"), cut.rfind("？"), cut.rfind("\n"))
    if idx >= max_chars // 2:
        cut = cut[: idx + 1]
    return cut.strip()