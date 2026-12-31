"""Account balance lookup for supported LLM API providers."""

from __future__ import annotations

import json
import logging
import re
import time
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import httpx

from llm import USER_AGENT, _short_label, normalize_base_url
from providers import provider_key_required, provider_label

logger = logging.getLogger("voicechat.balance")

TIMEOUT = httpx.Timeout(connect=6.0, read=12.0, write=10.0, pool=5.0)


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return round(result, 4)


def _strip_version(parsed_path: str) -> str:
    path = parsed_path.rstrip("/")
    path = re.sub(r"/v\d+(?:beta\d*)?$", "", path, flags=re.I)
    return path.rstrip("/")


def _with_path(base: str, path: str) -> str:
    parsed = urlsplit(base)
    return urlunsplit((parsed.scheme, parsed.netloc, path, parsed.query, ""))


def _candidate_urls(cfg: dict[str, Any]) -> tuple[str, list[str]]:
    provider = str(cfg.get("provider") or "").strip().lower()
    base = normalize_base_url(str(cfg.get("base_url") or "https://api.deepseek.com"))
    parsed = urlsplit(base)
    host = parsed.netloc.lower()
    path = parsed.path.rstrip("/")

    if provider == "deepseek" or host.endswith("deepseek.com"):
        root = _strip_version(path)
        return "deepseek", [_with_path(base, f"{root}/user/balance")]

    if provider == "openrouter" or "openrouter.ai" in host:
        if path.endswith("/api/v1"):
            url = _with_path(base, f"{path}/credits")
        elif path.endswith("/v1"):
            url = _with_path(base, f"{_strip_version(path)}/api/v1/credits")
        else:
            url = _with_path(base, f"{path}/api/v1/credits")
        return "openrouter", [url]

    if provider == "moonshot" or "moonshot" in host:
        suffix = "/users/me/balance" if path.endswith("/v1") else "/v1/users/me/balance"
        return "moonshot", [_with_path(base, f"{path}{suffix}")]

    if provider == "siliconflow" or "siliconflow" in host:
        suffix = "/user/info" if path.endswith("/v1") else "/v1/user/info"
        return "siliconflow", [_with_path(base, f"{path}{suffix}")]

    root = _strip_version(path)
    origin = f"{parsed.scheme}://{parsed.netloc}"
    candidates = [
        _with_path(base, f"{root}/user/balance"),
        _with_path(base, f"{path}/users/me/balance" if path.endswith("/v1") else f"{path}/v1/users/me/balance"),
        _with_path(base, f"{path}/user/info" if path.endswith("/v1") else f"{path}/v1/user/info"),
        f"{origin}/api/v1/credits",
        _with_path(base, f"{root}/dashboard/billing/credit_grants"),
    ]
    deduped: list[str] = []
    for url in candidates:
        if url not in deduped:
            deduped.append(url)
    return "generic", deduped


def _balance_entry(
    currency: str,
    total: float | None,
    granted: float | None = None,
    topped_up: float | None = None,
    **extra: Any,
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "currency": (currency or "CNY").upper()[:8],
        "total_balance": _num(total),
        "granted_balance": _num(granted),
        "topped_up_balance": _num(topped_up),
    }
    for key, value in extra.items():
        if value is not None:
            out[key] = _num(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else value
    return out


def _parse_deepseek(data: Any) -> dict[str, Any] | None:
    if not isinstance(data, dict):
        return None
    infos = data.get("balance_infos")
    if not isinstance(infos, list):
        return None
    entries: list[dict[str, Any]] = []
    for item in infos:
        if not isinstance(item, dict):
            continue
        entries.append(
            _balance_entry(
                str(item.get("currency") or "CNY"),
                _num(item.get("total_balance")),
                _num(item.get("granted_balance")),
                _num(item.get("topped_up_balance")),
            )
        )
    if not entries:
        return None
    available = data.get("is_available")
    return {
        "balances": entries,
        "is_available": bool(available) if isinstance(available, bool) else None,
        "detail": "账户可用" if available is True else ("账户余额不足或不可用" if available is False else ""),
    }


def _parse_openrouter(data: Any) -> dict[str, Any] | None:
    root = data.get("data") if isinstance(data, dict) and isinstance(data.get("data"), dict) else data
    if not isinstance(root, dict):
        return None
    credits = _num(root.get("total_credits"))
    usage = _num(root.get("total_usage"))
    if credits is None and usage is None:
        return None
    credits_v = credits or 0.0
    usage_v = usage or 0.0
    remaining = round(credits_v - usage_v, 4)
    return {
        "balances": [
            _balance_entry(
                "USD",
                remaining,
                extra={"total_credits": credits_v, "total_usage": usage_v},
            )
        ],
        "is_available": remaining > 0,
        "detail": f"总额 ${credits_v:.2f} · 已用 ${usage_v:.2f}",
    }


def _parse_moonshot(data: Any) -> dict[str, Any] | None:
    root = data.get("data") if isinstance(data, dict) and isinstance(data.get("data"), dict) else data
    if not isinstance(root, dict):
        return None
    available = _num(root.get("available_balance"))
    if available is None:
        return None
    currency = str(root.get("currency") or "CNY")
    return {
        "balances": [
            _balance_entry(
                currency,
                available,
                _num(root.get("voucher_balance")),
                _num(root.get("cash_balance")),
            )
        ],
        "is_available": available > 0,
        "detail": "",
    }


def _parse_siliconflow(data: Any) -> dict[str, Any] | None:
    root = data.get("data") if isinstance(data, dict) and isinstance(data.get("data"), dict) else data
    if not isinstance(root, dict):
        return None
    total = _num(root.get("totalBalance"))
    if total is None:
        total = _num(root.get("balance"))
    if total is None:
        return None
    currency = str(root.get("currency") or "CNY")
    return {
        "balances": [
            _balance_entry(
                currency,
                total,
                _num(root.get("balance")),
                _num(root.get("chargeBalance")),
            )
        ],
        "is_available": total > 0,
        "detail": "",
    }


def _parse_credit_grants(data: Any) -> dict[str, Any] | None:
    if not isinstance(data, dict):
        return None
    granted = _num(data.get("total_granted"))
    used = _num(data.get("total_used"))
    available = _num(data.get("total_available"))
    if granted is None and used is None and available is None:
        return None
    remaining = available if available is not None else round((granted or 0.0) - (used or 0.0), 4)
    return {
        "balances": [_balance_entry("USD", remaining, granted, None)],
        "is_available": remaining > 0,
        "detail": f"已用 ${used or 0.0:.2f}",
    }


def _parse_generic(data: Any) -> dict[str, Any] | None:
    root = data.get("data") if isinstance(data, dict) and isinstance(data.get("data"), dict) else data
    if not isinstance(root, dict):
        return None
    for parser in (_parse_deepseek, _parse_moonshot, _parse_siliconflow, _parse_openrouter, _parse_credit_grants):
        parsed = parser(data)
        if parsed is not None:
            return parsed
    if "total_balance" in root and _num(root.get("total_balance")) is not None:
        currency = str(root.get("currency") or root.get("currency_code") or "CNY")
        return {
            "balances": [
                _balance_entry(
                    currency,
                    _num(root.get("total_balance")),
                    _num(root.get("granted_balance")),
                    _num(root.get("topped_up_balance")),
                )
            ],
            "is_available": (_num(root.get("total_balance")) or 0.0) > 0,
            "detail": "",
        }
    return None


def _parse_for_kind(kind: str, data: Any) -> dict[str, Any] | None:
    if kind == "deepseek":
        return _parse_deepseek(data)
    if kind == "openrouter":
        return _parse_openrouter(data)
    if kind == "moonshot":
        return _parse_moonshot(data)
    if kind == "siliconflow":
        return _parse_siliconflow(data)
    return _parse_generic(data)


def _detail_from_body(status: int, text: str) -> str:
    detail = ""
    try:
        obj = json.loads(text)
        if isinstance(obj, dict):
            err = obj.get("error")
            if isinstance(err, dict):
                detail = str(err.get("message") or err.get("code") or "")
            elif isinstance(err, str):
                detail = err
            if not detail:
                detail = str(obj.get("message") or obj.get("detail") or "")
    except Exception:
        detail = (text or "").strip()
    detail = " ".join(detail.split())[:180]
    return detail


def _failure(cfg: dict[str, Any], code: str, message: str, supported: bool = True) -> dict[str, Any]:
    return {
        "ok": False,
        "supported": supported,
        "provider": provider_label(cfg),
        "is_available": None,
        "balances": [],
        "detail": "",
        "message": message,
        "code": code,
        "checked_at": time.time(),
    }


def _success(cfg: dict[str, Any], parsed: dict[str, Any], kind: str) -> dict[str, Any]:
    entries = parsed.get("balances") or []
    primary = next((b for b in entries if b.get("currency") == "CNY"), entries[0] if entries else {})
    available = parsed.get("is_available")
    detail = str(parsed.get("detail") or "")
    label = _short_label(cfg)
    msg = f"{label} 账户余额已更新"
    if available is True:
        msg = f"{label} 账户可用"
    elif available is False:
        msg = f"{label} 账户余额不足或不可用"
    return {
        "ok": True,
        "supported": True,
        "provider": provider_label(cfg),
        "source": kind,
        "is_available": available,
        "balances": entries,
        "currency": primary.get("currency") if primary else None,
        "total_balance": primary.get("total_balance") if primary else None,
        "granted_balance": primary.get("granted_balance") if primary else None,
        "topped_up_balance": primary.get("topped_up_balance") if primary else None,
        "detail": detail,
        "message": msg,
        "code": "",
        "checked_at": time.time(),
    }


async def fetch_balance(
    cfg: dict[str, Any],
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    """Query the account balance for the configured provider.

    Always returns a unified JSON-serialisable dict; network/HTTP failures set
    ``ok`` to False with a user-facing ``message``.
    """
    key = str(cfg.get("api_key") or "").strip()
    if not key and provider_key_required(cfg):
        return _failure(cfg, "no_api_key", "还没有配置 API Key，请先填写后再查询余额。")

    kind, urls = _candidate_urls(cfg)
    headers = {
        "Accept": "application/json",
        "User-Agent": USER_AGENT,
    }
    if key:
        headers["Authorization"] = f"Bearer {key}"

    last_detail = ""
    last_status = 0
    async with httpx.AsyncClient(timeout=TIMEOUT, transport=transport) as client:
        for index, url in enumerate(urls):
            try:
                resp = await client.get(url, headers=headers)
            except httpx.TimeoutException:
                return _failure(cfg, "timeout", "查询余额超时，请检查网络后重试。")
            except httpx.RequestError:
                return _failure(cfg, "network_error", "无法连接到 API 服务，请检查网络或 API 地址。")
            if resp.status_code == 200:
                try:
                    data = resp.json()
                except Exception:
                    last_detail = "余额接口返回了无法解析的内容"
                    continue
                parsed = _parse_for_kind(kind, data)
                if parsed is not None:
                    return _success(cfg, parsed, kind)
                last_detail = "余额接口返回格式暂不支持"
                continue

            last_status = resp.status_code
            detail = _detail_from_body(resp.status_code, resp.text)
            last_detail = detail
            if resp.status_code in (401, 403):
                return _failure(cfg, "auth_error", "API Key 无效或没有查询账户余额的权限，请检查 Key 后重试。")
            if resp.status_code == 429:
                return _failure(cfg, "rate_limited", "查询余额太频繁，请稍后再试。")
            if kind == "generic" and resp.status_code in (400, 404, 405, 406, 501):
                # Custom endpoints differ widely; try the next common balance path.
                continue
            if resp.status_code == 404:
                return _failure(
                    cfg,
                    "unsupported",
                    f"{_short_label(cfg)} 暂未开放余额查询接口。",
                    supported=False,
                )
            msg = f"查询余额失败（HTTP {resp.status_code}）"
            if detail:
                msg += f"：{detail}"
            return _failure(cfg, "http_error", msg)

    if kind == "generic":
        detail_part = f"：{last_detail}" if last_detail and last_detail != "余额接口返回格式暂不支持" else ""
        return _failure(
            cfg,
            "unsupported",
            f"{_short_label(cfg)} 暂不支持自动查询余额（已尝试常见余额接口）{detail_part}",
            supported=False,
        )
    return _failure(cfg, "unsupported", f"{_short_label(cfg)} 暂未开放余额查询接口。", supported=False)
