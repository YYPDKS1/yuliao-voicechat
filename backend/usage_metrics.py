"""Token throughput and prompt-cache hit statistics for streaming LLM responses.

Streaming APIs usually report exact token usage only in the final chunk, so the
backend estimates output tokens while a reply is streaming and replaces the
estimate with the provider's real ``completion_tokens`` once usage arrives.
Cache statistics are normalised across DeepSeek, OpenAI-compatible and Anthropic
usage payloads.
"""

from __future__ import annotations

import re
import time
from typing import Any

_CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]")


def estimate_tokens(text: str) -> float:
    """Rough token estimate following DeepSeek's published rule of thumb."""
    if not text:
        return 0.0
    cjk = len(_CJK_RE.findall(text))
    other = sum(1 for ch in text if not ch.isspace()) - cjk
    return cjk * 0.6 + max(0, other) * 0.3


def _num(value: Any) -> float:
    if isinstance(value, bool) or value is None:
        return 0.0
    try:
        result = float(value)
    except (TypeError, ValueError):
        return 0.0
    return result if result > 0 else 0.0


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def parse_usage(raw: Any) -> dict[str, Any]:
    """Normalise a provider usage object into a common shape.

    Supported cache fields:
    - DeepSeek: ``prompt_cache_hit_tokens`` / ``prompt_cache_miss_tokens``
    - OpenAI-compatible: ``prompt_tokens_details.cached_tokens``
    - Anthropic: ``cache_read_input_tokens`` / ``cache_creation_input_tokens``
    """
    u = _dict(raw)
    prompt = _num(u.get("prompt_tokens"))
    anthropic_style = "cache_read_input_tokens" in u or "cache_creation_input_tokens" in u
    if prompt <= 0:
        prompt = _num(u.get("input_tokens"))

    completion = _num(u.get("completion_tokens"))
    if completion <= 0:
        completion = _num(u.get("output_tokens"))

    details = _dict(u.get("completion_tokens_details")) or _dict(u.get("output_tokens_details"))
    reasoning = _num(details.get("reasoning_tokens")) or _num(u.get("reasoning_tokens"))

    has_cache = False
    hit = 0.0
    miss = 0.0
    cache_total = 0.0

    if anthropic_style:
        has_cache = True
        cache_read = _num(u.get("cache_read_input_tokens"))
        cache_creation = _num(u.get("cache_creation_input_tokens"))
        base_input = _num(u.get("input_tokens"))
        hit = cache_read
        miss = base_input + cache_creation
        cache_total = hit + miss
        if cache_read or cache_creation or u.get("input_tokens") is not None:
            prompt = cache_total
    elif "prompt_cache_hit_tokens" in u or "prompt_cache_miss_tokens" in u:
        has_cache = True
        hit = _num(u.get("prompt_cache_hit_tokens"))
        if "prompt_cache_miss_tokens" in u:
            miss = _num(u.get("prompt_cache_miss_tokens"))
        elif prompt > 0:
            miss = max(0.0, prompt - hit)
        cache_total = hit + miss
        if prompt <= 0:
            prompt = cache_total
    else:
        prompt_details = _dict(u.get("prompt_tokens_details")) or _dict(u.get("input_tokens_details"))
        if "cached_tokens" in prompt_details or "cached_tokens" in u:
            has_cache = True
            hit = _num(prompt_details.get("cached_tokens")) if "cached_tokens" in prompt_details else _num(u.get("cached_tokens"))
            miss = max(0.0, prompt - hit) if prompt > 0 else 0.0
            cache_total = hit + miss if prompt > 0 else hit

    total = _num(u.get("total_tokens"))
    if total <= 0:
        total = prompt + completion

    return {
        "prompt_tokens": int(round(prompt)),
        "completion_tokens": int(round(completion)),
        "total_tokens": int(round(total)),
        "reasoning_tokens": int(round(reasoning)),
        "cache_hit_tokens": int(round(hit)),
        "cache_miss_tokens": int(round(miss)),
        "cache_total_tokens": int(round(cache_total)),
        "has_cache_data": bool(has_cache),
        "has_prompt": prompt > 0,
        "has_output": completion > 0,
    }


def _new_round() -> dict[str, Any]:
    return {
        "prompt": 0,
        "completion": 0,
        "total": 0,
        "reasoning": 0,
        "hit": 0,
        "miss": 0,
        "cache_total": 0,
        "has_cache": False,
        "est_tokens": 0.0,
        "chars": 0,
        "gen_seconds": 0.0,
        "active": False,
    }


class StreamMetrics:
    """Tracks estimated/actual token output speed and cache hits for one reply.

    A reply may consist of several LLM calls (computer-use tool rounds), so each
    call is tracked as a round and the final snapshot aggregates all rounds while
    excluding time spent executing tools from the generation speed denominator.
    """

    def __init__(self) -> None:
        self.started_at = time.perf_counter()
        self.completed: list[dict[str, Any]] = []
        self.current: dict[str, Any] | None = None
        self.seg_started_at: float | None = None
        self.seg_first_token_at: float | None = None
        self.first_token_at: float | None = None
        self.ttft_ms: int | None = None
        self.output_chars = 0

    def start_round(self, now: float | None = None) -> None:
        now = time.perf_counter() if now is None else now
        if self.current is not None:
            self._close_current(now)
            self.completed.append(self.current)
        self.current = _new_round()
        self.seg_started_at = now
        self.seg_first_token_at = None

    def add_output(self, text: str, now: float | None = None) -> None:
        if not text:
            return
        now = time.perf_counter() if now is None else now
        if self.current is None:
            self.start_round(now)
        assert self.current is not None
        if self.seg_first_token_at is None:
            self.seg_first_token_at = now
            if self.first_token_at is None:
                self.first_token_at = now
                self.ttft_ms = max(0, int(round((now - self.started_at) * 1000)))
        self.current["active"] = True
        self.current["est_tokens"] += estimate_tokens(text)
        self.current["chars"] += len(text)
        self.output_chars += len(text)

    def update_usage(self, raw: Any, now: float | None = None) -> None:
        now = time.perf_counter() if now is None else now
        if self.current is None:
            self.start_round(now)
        assert self.current is not None
        parsed = parse_usage(raw)
        cur = self.current
        if parsed["has_prompt"]:
            cur["prompt"] = max(cur["prompt"], parsed["prompt_tokens"])
        if parsed["has_output"]:
            cur["completion"] = max(cur["completion"], parsed["completion_tokens"])
        if parsed["total_tokens"] > 0:
            cur["total"] = max(cur["total"], parsed["total_tokens"])
        if parsed["reasoning_tokens"] > 0:
            cur["reasoning"] = max(cur["reasoning"], parsed["reasoning_tokens"])
        if parsed["has_cache_data"]:
            cur["has_cache"] = True
            cur["hit"] = max(cur["hit"], parsed["cache_hit_tokens"])
            cur["miss"] = max(cur["miss"], parsed["cache_miss_tokens"])
            cur["cache_total"] = max(cur["cache_total"], parsed["cache_total_tokens"])

    def _close_current(self, now: float) -> None:
        cur = self.current
        if cur is None:
            return
        if cur["active"] and self.seg_first_token_at is not None:
            cur["gen_seconds"] += max(0.0, now - self.seg_first_token_at)
        cur["active"] = False
        self.seg_first_token_at = None

    def end_round(self, now: float | None = None) -> None:
        now = time.perf_counter() if now is None else now
        self._close_current(now)

    def snapshot(self, now: float | None = None, final: bool = False) -> dict[str, Any]:
        now = time.perf_counter() if now is None else now
        rounds = list(self.completed)
        cur = self.current
        has_cur = cur is not None and (
            cur["chars"] > 0 or cur["completion"] > 0 or cur["prompt"] > 0 or cur["has_cache"]
        )
        if has_cur and cur is not None:
            rounds.append(cur)

        tokens = 0
        actual_completion = 0
        prompt = 0
        total = 0
        reasoning = 0
        hit = 0
        miss = 0
        cache_total = 0
        has_cache = False
        gen_seconds = 0.0
        any_estimate = False
        any_tokens = False

        for r in rounds:
            if r["completion"] > 0:
                tokens += r["completion"]
            elif r["est_tokens"] > 0:
                tokens += int(round(r["est_tokens"]))
                any_estimate = True
            if r["completion"] > 0 or r["est_tokens"] > 0:
                any_tokens = True
            actual_completion += r["completion"]
            prompt += r["prompt"]
            total += r["total"]
            reasoning += r["reasoning"]
            gen_seconds += r["gen_seconds"]
            if r is cur and cur is not None and cur["active"] and self.seg_first_token_at is not None:
                gen_seconds += max(0.0, now - self.seg_first_token_at)
            if r["has_cache"]:
                has_cache = True
                hit += r["hit"]
                miss += r["miss"]
                cache_total += r["cache_total"]

        elapsed = max(0.0, now - self.started_at)
        if tokens > 0:
            # Very fast/buffered mock streams can finish in a few milliseconds;
            # fall back to wall time so the speed is still meaningful.
            denom = gen_seconds if gen_seconds > 0.02 else max(elapsed, 0.001)
            speed = tokens / denom
        else:
            speed = 0.0
        hit_rate: float | None = None
        if has_cache and cache_total > 0:
            hit_rate = round(hit / cache_total, 4)

        token_total = actual_completion if actual_completion > 0 else tokens
        if prompt > 0:
            total = prompt + token_total
        else:
            total = max(total, token_total)

        return {
            "elapsed_ms": int(round(elapsed * 1000)),
            "gen_ms": int(round(gen_seconds * 1000)),
            "ttft_ms": self.ttft_ms,
            "output_chars": self.output_chars,
            "output_tokens": int(tokens),
            "tokens_per_sec": round(speed, 1),
            "speed_source": "actual" if any_tokens and not any_estimate else ("estimate" if any_tokens else "none"),
            "prompt_tokens": int(prompt),
            "completion_tokens": int(actual_completion),
            "reasoning_tokens": int(reasoning),
            "total_tokens": int(total),
            "cache_hit_tokens": int(hit),
            "cache_miss_tokens": int(miss),
            "cache_total_tokens": int(cache_total),
            "cache_hit_rate": hit_rate,
            "has_cache_data": bool(has_cache),
            "rounds": len(rounds),
            "final": bool(final),
        }
