"""Tests for OpenClaw-style global memory and custom personas (2.4.0)."""

from __future__ import annotations

import json
import queue
import threading
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from config import ConfigError, ConfigStore
from memory import (
    BUILTIN_PERSONAS,
    DEFAULT_PERSONA_ID,
    MAX_MEMORIES,
    MAX_MEMORY_CHARS,
    MEMORY_EXTRACTION_MARKER,
    MemoryError as MemoryStoreError,
    MemoryStore,
    PersonaError,
    PersonaStore,
    build_memory_extraction_prompt,
    compose_system_prompt,
    extract_explicit_memory,
    parse_memory_ops,
)
from server import create_app
from test_server import FakeEngine

HEADERS = {"X-App-Token": "secret"}


def make_app(tmp_path: Path, handler=None):
    store = ConfigStore(tmp_path)
    engine = FakeEngine()
    transport = httpx.MockTransport(handler) if handler else None
    from llm import DeepSeekClient

    llm = DeepSeekClient(transport=transport)
    app = create_app(store, engine, llm, token="secret")
    return app, store


def sse_text(text: str) -> httpx.Response:
    payload = json.dumps(
        {"choices": [{"index": 0, "delta": {"content": text}, "finish_reason": "stop"}]},
        ensure_ascii=False,
    )
    return httpx.Response(
        200,
        text=f"data: {payload}\n\ndata: [DONE]\n\n",
        headers={"content-type": "text/event-stream"},
    )


def recv_until(ws, types: set[str], timeout: float = 6.0) -> list[dict]:
    q: queue.Queue = queue.Queue()

    def reader():
        while True:
            try:
                msg = ws.receive_json()
            except Exception as exc:  # pragma: no cover
                q.put({"_error": repr(exc)})
                return
            q.put(msg)
            if msg.get("type") in types:
                return

    t = threading.Thread(target=reader, daemon=True)
    t.start()
    events: list[dict] = []
    while True:
        try:
            msg = q.get(timeout=timeout)
        except queue.Empty:
            raise AssertionError(f"timed out waiting for {types}, got {[e.get('type') for e in events]}")
        assert "_error" not in msg, msg
        events.append(msg)
        if msg.get("type") in types:
            return events


# ---------------------------------------------------------------------------
# MemoryStore
# ---------------------------------------------------------------------------


def test_memory_store_crud_persistence_and_markdown(tmp_path: Path):
    store = MemoryStore(tmp_path)
    assert store.list() == [] and store.stats()["total"] == 0
    assert store.prompt_block() == ""

    first = store.add("用户叫林舟", category="用户画像", pinned=True)
    assert first["id"].startswith("mem_") and first["pinned"] is True
    second = store.add("用户喜欢喝无糖乌龙茶", category="偏好")
    assert second["id"] != first["id"]

    # Duplicate content (ignoring punctuation/spacing) is rejected.
    with pytest.raises(MemoryStoreError, match="相同"):
        store.add(" 用户叫林舟。 ")

    # Validation: empty / too long / bad type.
    with pytest.raises(MemoryStoreError, match="不能为空"):
        store.add("   ")
    with pytest.raises(MemoryStoreError, match="300"):
        store.add("长" * (MAX_MEMORY_CHARS + 1))
    with pytest.raises(MemoryStoreError, match="文字"):
        store.add(123)  # type: ignore[arg-type]

    # Update, pin toggle, unknown category normalized.
    updated = store.update(second["id"], {"content": "用户喜欢喝乌龙茶", "pinned": True, "category": "不存在"})
    assert updated["content"] == "用户喜欢喝乌龙茶" and updated["pinned"] is True and updated["category"] == "其他"
    with pytest.raises(MemoryStoreError, match="相同"):
        store.update(second["id"], {"content": "用户叫林舟"})
    with pytest.raises(MemoryStoreError, match="找不到"):
        store.update("mem_missing", {"content": "x"})

    # Persistence + MEMORY.md mirror.
    reloaded = MemoryStore(tmp_path)
    items = reloaded.list()
    assert [m["content"] for m in items] == ["用户喜欢喝乌龙茶", "用户叫林舟"]
    assert all(m["pinned"] is True for m in items)
    assert (tmp_path / "memory" / "memories.json").exists()
    md = (tmp_path / "memory" / "MEMORY.md").read_text(encoding="utf-8")
    assert "# 语聊 · 全局记忆" in md and "用户叫林舟" in md and "## 置顶" in md

    # Stats and prompt block (pinned first, tagged).
    stats = reloaded.stats()
    assert stats["total"] == 2 and stats["pinned"] == 2 and stats["manual"] == 2
    block = reloaded.prompt_block()
    assert "## 全局记忆" in block and "[置顶]" in block
    assert block.index("用户喜欢喝乌龙茶") < block.index("用户叫林舟")

    # Remove and clear.
    removed = reloaded.remove(first["id"])
    assert removed["id"] == first["id"]
    with pytest.raises(MemoryStoreError, match="找不到"):
        reloaded.remove(first["id"])
    assert reloaded.clear() == 1
    assert reloaded.list() == [] and reloaded.stats()["total"] == 0


def test_memory_store_limit_and_prompt_budget(tmp_path: Path):
    store = MemoryStore(tmp_path)
    for i in range(MAX_MEMORIES):
        store.add(f"第{i}条记忆", category="其他")
    with pytest.raises(MemoryStoreError, match="上限"):
        store.add("再来一条")
    # Prompt block is bounded.
    store2 = MemoryStore(tmp_path / "budget")
    for i in range(40):
        store2.add(("很长的记忆内容" * 12) + str(i), category="偏好")
    block = store2.prompt_block()
    assert len(block) < 2400 and "全局记忆" in block


def test_memory_apply_ops_and_parsers(tmp_path: Path):
    store = MemoryStore(tmp_path)
    existing = store.add("用户叫林舟", category="用户画像")
    ops = {
        "add": [
            {"content": "用户喜欢黑色", "category": "偏好", "pinned": True},
            {"content": "用户叫林舟"},  # duplicate -> skipped
            "用户养了一只猫",
            {"content": ""},
        ],
        "update": [{"id": existing["id"], "content": "用户叫林舟，在读大学"}],
        "remove": ["mem_doesnotexist"],
    }
    result = store.apply_ops(ops, conversation_id="c1", conversation_title="测试会话")
    assert result["added"] == ["用户喜欢黑色", "用户养了一只猫"]
    assert result["updated"] == ["用户叫林舟，在读大学"]
    assert result["removed"] == []
    items = {m["content"]: m for m in store.list()}
    assert items["用户喜欢黑色"]["pinned"] is True and items["用户喜欢黑色"]["source"] == "auto"
    assert items["用户喜欢黑色"]["conversation_title"] == "测试会话"
    assert items["用户养了一只猫"]["category"] == "其他"

    # Remove works and clears the markdown mirror.
    result2 = store.apply_ops({"remove": [items["用户养了一只猫"]["id"]]})
    assert result2["removed"] == [items["用户养了一只猫"]["id"]]
    assert "用户养了一只猫" not in (tmp_path / "memory" / "MEMORY.md").read_text(encoding="utf-8")


def test_explicit_memory_and_ops_parsing():
    assert extract_explicit_memory("记住：我对花生过敏") == "我对花生过敏"
    assert extract_explicit_memory("请记住，我叫林舟。") == "我叫林舟。"
    assert extract_explicit_memory("帮我记住 我每周三晚上有课") == "我每周三晚上有课"
    assert extract_explicit_memory("记住我叫林舟") == "我叫林舟"
    assert extract_explicit_memory("你还记住吗？") is None
    assert extract_explicit_memory("今天天气不错") is None

    parsed = parse_memory_ops('```json\n{"add":[{"content":"用户喜欢黑色","category":"偏好"}],"update":[],"remove":[]}\n```')
    assert parsed and parsed["add"][0]["content"] == "用户喜欢黑色"
    assert parse_memory_ops("这不是 JSON") is None
    assert parse_memory_ops('{"add": "not-a-list"}') == {"add": [], "update": [], "remove": []}

    prompt = build_memory_extraction_prompt("我叫林舟", "你好林舟", [{"id": "mem_1", "category": "用户画像", "pinned": True, "content": "用户叫林舟"}])
    assert "mem_1" in prompt and "最新一轮对话" in prompt and "用户叫林舟" in prompt


# ---------------------------------------------------------------------------
# PersonaStore
# ---------------------------------------------------------------------------


def test_persona_store_builtins_and_custom_crud(tmp_path: Path):
    store = PersonaStore(tmp_path)
    builtins = store.list()
    assert len(builtins) == len(BUILTIN_PERSONAS) >= 5
    assert builtins[0]["id"] == DEFAULT_PERSONA_ID
    assert {p["name"] for p in builtins} >= {"语聊助手", "晚晚", "南栀", "小满", "书言"}
    assert store.prompt_block(store.get(DEFAULT_PERSONA_ID)) == ""
    yujie_block = store.prompt_block(store.get("builtin_yujie"))
    assert "当前人设：晚晚" in yujie_block and "成熟" in yujie_block and "角色边界" in yujie_block

    # Built-ins are read-only.
    with pytest.raises(PersonaError, match="内置人设不可修改"):
        store.update("builtin_yujie", {"name": "x", "system_prompt": "y"})
    with pytest.raises(PersonaError, match="内置人设不可删除"):
        store.remove("builtin_yujie")

    # Create a custom persona.
    created = store.add(
        {
            "name": "林间",
            "tagline": "冷静的机械师",
            "description": "说话简短，喜欢用比喻。",
            "system_prompt": "你叫林间，是一名冷静的机械师，说话干脆，喜欢用机械比喻解释事情。",
            "speaking_style": "短句，语速平稳。",
            "boundaries": "不替用户做危险决定。",
            "greeting": "说吧，哪里卡住了？",
        }
    )
    assert created["id"].startswith("persona_") and len(created["id"]) == 18 and created["builtin"] is False

    # Validation.
    with pytest.raises(PersonaError, match="名称"):
        store.add({"name": " ", "system_prompt": "设定"})
    with pytest.raises(PersonaError, match="24"):
        store.add({"name": "名" * 25, "system_prompt": "设定"})
    with pytest.raises(PersonaError, match="性格与设定"):
        store.add({"name": "空设定", "system_prompt": "  "})
    with pytest.raises(PersonaError, match="同名"):
        store.add({"name": "林间", "system_prompt": "另一份设定"})

    # Update + persistence.
    updated = store.update(created["id"], {**created, "tagline": "冷静的机械师 · 改"})
    assert updated["tagline"] == "冷静的机械师 · 改"
    reloaded = PersonaStore(tmp_path)
    assert reloaded.get(created["id"])["tagline"] == "冷静的机械师 · 改"
    assert len(reloaded.ids()) == len(BUILTIN_PERSONAS) + 1

    # SOUL.md export mirrors the active persona.
    reloaded.export_soul(reloaded.get(created["id"]), "基础提示词")
    soul = (tmp_path / "personas" / "SOUL.md").read_text(encoding="utf-8")
    assert "# SOUL.md" in soul and "## 林间" in soul and "机械师" in soul and "基础提示词" in soul

    # Delete.
    removed = reloaded.remove(created["id"])
    assert removed["id"] == created["id"]
    assert reloaded.get(created["id"]) is None
    with pytest.raises(PersonaError, match="找不到"):
        reloaded.remove(created["id"])


def test_compose_system_prompt_orders_blocks(tmp_path: Path):
    memory_store = MemoryStore(tmp_path)
    persona_store = PersonaStore(tmp_path)
    memory_store.add("用户叫林舟", category="用户画像")
    persona = persona_store.add({"name": "林间", "system_prompt": "你叫林间，是一名机械师。"})
    cfg = {"system_prompt": "基础规则", "persona_id": persona["id"], "memory_enabled": True}
    prompt = compose_system_prompt(cfg, memory_store, persona_store, ["【场景】语音通话"])
    assert prompt.index("基础规则") < prompt.index("当前人设：林间") < prompt.index("全局记忆") < prompt.index("【场景】语音通话")
    assert "用户叫林舟" in prompt

    # Memory disabled hides the memory block only.
    off = compose_system_prompt({**cfg, "memory_enabled": False}, memory_store, persona_store)
    assert "当前人设：林间" in off and "用户叫林舟" not in off

    # Default persona adds no persona block.
    default = compose_system_prompt({**cfg, "persona_id": DEFAULT_PERSONA_ID}, MemoryStore(tmp_path / "empty"), persona_store)
    assert "当前人设" not in default and "全局记忆" not in default


# ---------------------------------------------------------------------------
# Config + REST API + WebSocket integration
# ---------------------------------------------------------------------------


def test_config_persona_validation_and_fallback(tmp_path: Path):
    store = ConfigStore(tmp_path)
    assert store.get()["persona_id"] == DEFAULT_PERSONA_ID
    assert store.get()["memory_enabled"] is True and store.get()["memory_auto_capture"] is True
    with pytest.raises(ConfigError, match="人设"):
        store.update({"persona_id": "persona_0123456789"})
    store.update({"persona_id": "builtin_yujie", "memory_enabled": False, "memory_auto_capture": False})
    assert store.get()["persona_id"] == "builtin_yujie"
    assert store.get()["memory_enabled"] is False and store.get()["memory_auto_capture"] is False
    # Sync with a store that no longer contains the active custom persona -> fallback.
    cid = "persona_0123456789"
    store2 = ConfigStore(tmp_path / "custom", persona_ids=[DEFAULT_PERSONA_ID, cid])
    store2.update({"persona_id": cid})
    assert store2.get()["persona_id"] == cid
    store2.set_persona_ids([DEFAULT_PERSONA_ID, "builtin_yujie"])
    assert store2.get()["persona_id"] == DEFAULT_PERSONA_ID


def test_memory_and_persona_api_lifecycle(tmp_path: Path):
    app, store = make_app(tmp_path)
    with TestClient(app) as client:
        assert client.get("/api/memory").status_code == 401

        cfg = client.get("/api/config", headers=HEADERS).json()
        assert cfg["version"] == "2.10.0"
        assert len(cfg["personas"]) == len(BUILTIN_PERSONAS)
        assert cfg["config"]["persona_id"] == DEFAULT_PERSONA_ID
        assert cfg["memories"] == [] and cfg["memory_stats"]["total"] == 0
        assert "用户画像" in cfg["memory_categories"]
        assert (tmp_path / "personas" / "SOUL.md").exists()

        # ---- memory CRUD
        r = client.post("/api/memory", headers=HEADERS, json={"content": "用户叫林舟", "category": "用户画像", "pinned": True})
        assert r.status_code == 200
        mem = r.json()["memory"]
        assert mem["source"] == "manual" and mem["pinned"] is True
        dup = client.post("/api/memory", headers=HEADERS, json={"content": "用户叫林舟"})
        assert dup.status_code == 400 and "相同" in dup.json()["detail"]
        r = client.put(f"/api/memory/{mem['id']}", headers=HEADERS, json={"content": "用户叫林舟，大二", "pinned": False})
        assert r.status_code == 200 and r.json()["memory"]["content"] == "用户叫林舟，大二"
        assert client.put("/api/memory/mem_nope", headers=HEADERS, json={"content": "x"}).status_code == 404
        listing = client.get("/api/memory", headers=HEADERS).json()
        assert listing["stats"]["total"] == 1 and listing["memories"][0]["content"] == "用户叫林舟，大二"
        r = client.delete(f"/api/memory/{mem['id']}", headers=HEADERS)
        assert r.status_code == 200 and r.json()["memories"] == []
        assert client.delete(f"/api/memory/{mem['id']}", headers=HEADERS).status_code == 404
        client.post("/api/memory", headers=HEADERS, json={"content": "A"})
        client.post("/api/memory", headers=HEADERS, json={"content": "B"})
        cleared = client.delete("/api/memory", headers=HEADERS)
        assert cleared.status_code == 200 and cleared.json()["deleted"] == 2 and cleared.json()["memories"] == []

        # ---- persona CRUD
        payload = {"name": "林间", "tagline": "机械师", "description": "简短比喻", "system_prompt": "你叫林间，是一名机械师。", "speaking_style": "短句", "boundaries": "谨慎", "greeting": "哪里卡住了？"}
        created = client.post("/api/personas", headers=HEADERS, json=payload)
        assert created.status_code == 200
        pid = created.json()["persona"]["id"]
        assert pid.startswith("persona_")
        assert client.put("/api/personas/builtin_yujie", headers=HEADERS, json=payload).status_code == 400
        updated = client.put(f"/api/personas/{pid}", headers=HEADERS, json={**payload, "tagline": "机械师 · 改"})
        assert updated.status_code == 200 and updated.json()["persona"]["tagline"] == "机械师 · 改"
        # Activate custom persona; SOUL.md is exported on save.
        saved = client.put("/api/config", headers=HEADERS, json={"persona_id": pid, "memory_enabled": True})
        assert saved.status_code == 200 and saved.json()["config"]["persona_id"] == pid
        soul = (tmp_path / "personas" / "SOUL.md").read_text(encoding="utf-8")
        assert "## 林间" in soul and "你叫林间" in soul
        assert client.put("/api/config", headers=HEADERS, json={"persona_id": "persona_ffffffffff"}).status_code == 400
        # Deleting the active custom persona falls back to the default persona and updates SOUL.md.
        deleted = client.delete(f"/api/personas/{pid}", headers=HEADERS)
        assert deleted.status_code == 200
        assert deleted.json()["active_id"] == DEFAULT_PERSONA_ID
        assert deleted.json()["config"]["persona_id"] == DEFAULT_PERSONA_ID
        assert all(p["id"] != pid for p in deleted.json()["personas"])
        assert client.get("/api/config", headers=HEADERS).json()["config"]["persona_id"] == DEFAULT_PERSONA_ID
        assert "## 林间" not in (tmp_path / "personas" / "SOUL.md").read_text(encoding="utf-8")


def _chat_handler(calls: list[dict], extraction_ops: dict | None = None, chat_reply: str = "好的，我记住了。"):
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        calls.append(body)
        system_text = "\n".join(
            m.get("content", "") for m in body.get("messages", []) if m.get("role") == "system" and isinstance(m.get("content"), str)
        )
        if MEMORY_EXTRACTION_MARKER in system_text:
            ops = extraction_ops if extraction_ops is not None else {"add": [], "update": [], "remove": []}
            return sse_text(json.dumps(ops, ensure_ascii=False))
        return sse_text(chat_reply)

    return handler


def test_ws_injects_persona_and_global_memory(tmp_path: Path):
    calls: list[dict] = []
    app, store = make_app(tmp_path, handler=_chat_handler(calls))

    with TestClient(app) as client:
        assert client.post(
            "/api/memory", headers=HEADERS, json={"content": "用户叫林舟", "category": "用户画像", "pinned": True}
        ).status_code == 200
        persona = client.post(
            "/api/personas", headers=HEADERS, json={"name": "林间", "system_prompt": "你叫林间，是一名冷静的机械师。"}
        ).json()["persona"]
        put = client.put("/api/config", headers=HEADERS, json={"api_key": "sk-test", "persona_id": persona["id"]})
        assert put.status_code == 200 and put.json()["config"]["persona_id"] == persona["id"]
        with client.websocket_connect("/ws?token=secret") as ws:
            ws.send_json({"type": "chat", "request_id": "m1", "messages": [{"role": "user", "content": "你好"}]})
            events = recv_until(ws, {"chat_done"})
    assert events[-1]["type"] == "chat_done"
    system_text = [m["content"] for m in calls[0]["messages"] if m["role"] == "system"][0]
    assert "当前人设：林间" in system_text and "冷静的机械师" in system_text
    assert "全局记忆" in system_text and "用户叫林舟" in system_text
    assert "实时语音通话" not in system_text

    # Disabling global memory removes the memory block from the prompt (persona stays).
    calls.clear()
    with TestClient(app) as client:
        client.put("/api/config", headers=HEADERS, json={"api_key": "sk-test", "memory_enabled": False})
        with client.websocket_connect("/ws?token=secret") as ws:
            ws.send_json({"type": "chat", "request_id": "m2", "voice_call": True, "messages": [{"role": "user", "content": "你好"}]})
            recv_until(ws, {"chat_done"})
    system_text = [m["content"] for m in calls[0]["messages"] if m["role"] == "system"][0]
    assert "当前人设：林间" in system_text and "用户叫林舟" not in system_text
    assert "实时语音通话" in system_text


def test_ws_auto_memory_extraction_and_next_turn_injection(tmp_path: Path):
    calls: list[dict] = []
    ops = {
        "add": [
            {"content": "用户叫林舟", "category": "用户画像", "pinned": True},
            {"content": "用户喜欢黑色", "category": "偏好"},
        ],
        "update": [],
        "remove": [],
    }
    app, store = make_app(tmp_path, handler=_chat_handler(calls, extraction_ops=ops))
    with TestClient(app) as client:
        client.put("/api/config", headers=HEADERS, json={"api_key": "sk-test"})
        with client.websocket_connect("/ws?token=secret") as ws:
            ws.send_json(
                {
                    "type": "chat",
                    "request_id": "g1",
                    "conversation_id": "conv_1",
                    "conversation_title": "自我介绍",
                    "messages": [{"role": "user", "content": "我叫林舟，最喜欢的颜色是黑色。"}],
                }
            )
            events = recv_until(ws, {"memory_updated"})
            types = [e["type"] for e in events]
            assert types[0] == "chat_start" and types[-2] == "chat_done" and types[-1] == "memory_updated"
            upd = events[-1]
            assert upd["added"] == ["用户叫林舟", "用户喜欢黑色"]
            assert upd["stats"]["total"] == 2 and upd["stats"]["pinned"] == 1
            assert [m["content"] for m in upd["memories"]] == ["用户叫林舟", "用户喜欢黑色"]
            # The second LLM call is the background extraction request with the marker prompt.
            assert len(calls) == 2
            ex_system = [m["content"] for m in calls[1]["messages"] if m["role"] == "system"][0]
            assert MEMORY_EXTRACTION_MARKER in ex_system
            assert calls[1]["thinking"] == {"type": "disabled"}

            # The next turn injects the freshly remembered facts into the system prompt.
            ws.send_json({"type": "chat", "request_id": "g2", "messages": [{"role": "user", "content": "你还记得我吗？"}]})
            recv_until(ws, {"chat_done"})
            system_text = [m["content"] for m in calls[2]["messages"] if m["role"] == "system"][0]
            assert "全局记忆" in system_text and "用户叫林舟" in system_text and "用户喜欢黑色" in system_text
    items = MemoryStore(tmp_path).list()
    assert items[0]["conversation_id"] == "conv_1" and items[0]["conversation_title"] == "自我介绍"
    assert "用户叫林舟" in (tmp_path / "memory" / "MEMORY.md").read_text(encoding="utf-8")


def test_ws_explicit_memory_skips_llm_and_respects_toggle(tmp_path: Path):
    calls: list[dict] = []
    app, store = make_app(tmp_path, handler=_chat_handler(calls))
    with TestClient(app) as client:
        # Explicit "记住：" works even when automatic capture is off, and saves API tokens.
        client.put("/api/config", headers=HEADERS, json={"api_key": "sk-test", "memory_auto_capture": False})
        with client.websocket_connect("/ws?token=secret") as ws:
            ws.send_json({"type": "chat", "request_id": "e1", "messages": [{"role": "user", "content": "记住：我对花生过敏"}]})
            events = recv_until(ws, {"memory_updated"})
        upd = events[-1]
        assert upd["added"] == ["我对花生过敏"] and upd["memories"][0]["source"] == "explicit"
        assert len(calls) == 1  # no extraction LLM call
        assert MemoryStore(tmp_path).list()[0]["content"] == "我对花生过敏"

        # With memory disabled, nothing is injected or saved.
        calls.clear()
        client.put("/api/config", headers=HEADERS, json={"api_key": "sk-test", "memory_enabled": False})
        with client.websocket_connect("/ws?token=secret") as ws:
            ws.send_json({"type": "chat", "request_id": "e2", "messages": [{"role": "user", "content": "记住：我的生日是十一月"}]})
            recv_until(ws, {"chat_done"})
        assert len(calls) == 1
        assert [m["content"] for m in MemoryStore(tmp_path).list()] == ["我对花生过敏"]
