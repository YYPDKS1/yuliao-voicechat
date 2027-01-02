"""Tiny local DeepSeek-compatible mock server used for end-to-end tests.

It mimics POST /chat/completions (streaming and non-streaming, including
multimodal computer-mode tool calls) and is NEVER bundled into the installer.
"""

from __future__ import annotations

import argparse
import asyncio
import io
import json
import math
import re
import struct
import time
import wave
from typing import Any

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse

app = FastAPI()

DEFAULT_REPLY = "好的，这是一次完整的语音链路测试。目前识别、对话和朗读都已经打通了，还有什么想聊的吗？"

COMPUTER_FINAL = "已经帮你打开计算器，并输入了测试文字。电脑模式测试完成。"

MULTI_MOUSE_FINAL = "多鼠标并发完成：主鼠标与 4 个子鼠标已同时移动到目标位置。"

UIA_FINAL = "UIA 结构测试完成：已在测试窗口填写输入框并点击确认。"

SEARCH_REPLY = "宁波今天晴，气温约 12℃到 18℃。"
SEARCH_QUERY = "宁波今天天气"
SEARCH_SOURCES = [
    {
        "type": "url",
        "url": "https://weather.example/nb",
        "title": "宁波天气预报",
        "snippet": "宁波今天晴，气温 12℃到 18℃，空气质量良。",
        "site_name": "宁波气象",
        "site_icon": "https://weather.example/favicon.ico",
        "published_at": "2026-12-30",
    },
    {
        "type": "url",
        "url": "https://forecast.example/nb",
        "title": "宁波一周天气与出行建议",
        "snippet": "今天晴到多云，偏北风 3 级，昼夜温差较大。",
        "site_name": "城市天气网",
        "site_icon": "",
        "published_at": "2026-12-30",
    },
]
SEARCH_ANNOTATIONS = [
    {
        "type": "url_citation",
        "url_citation": {
            "url": "https://weather.example/nb",
            "title": "宁波天气预报",
            "start_index": 0,
            "end_index": 5,
        },
    },
    {
        "type": "url_citation",
        "url_citation": {
            "url": "https://forecast.example/nb",
            "title": "宁波一周天气与出行建议",
            "start_index": 6,
            "end_index": 13,
        },
    },
]

STATE: dict[str, Any] = {"requests": [], "balance_requests": [], "tts_requests": [], "stt_requests": []}

MOCK_BALANCE = {
    "is_available": True,
    "balance_infos": [
        {
            "currency": "CNY",
            "total_balance": "88.60",
            "granted_balance": "8.60",
            "topped_up_balance": "80.00",
        }
    ],
}


def _make_wav(seconds: float = 0.45, rate: int = 24000) -> bytes:
    frames = int(rate * seconds)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        samples = [
            int(9000 * math.sin(2 * math.pi * 520 * i / rate) * min(1.0, i / 240, (frames - i) / 240))
            for i in range(frames)
        ]
        wf.writeframes(b"".join(struct.pack("<h", s) for s in samples))
    return buf.getvalue()


MOCK_TTS_WAV = _make_wav()


def _text_of(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text" and isinstance(block.get("text"), str):
                parts.append(block["text"])
        return "\n".join(parts)
    return ""


def _image_count(messages: list[Any]) -> int:
    count = 0
    for m in messages:
        if not isinstance(m, dict):
            continue
        content = m.get("content")
        if isinstance(content, list):
            for block in content:
                if isinstance(block, dict):
                    iu = block.get("image_url")
                    if block.get("type") == "image_url" and iu:
                        count += 1
    return count


@app.post("/chat/completions")
async def chat_completions(request: Request):
    body: dict[str, Any] = await request.json()
    model = body.get("model", "deepseek-flash")
    stream = bool(body.get("stream"))
    thinking = isinstance(body.get("thinking"), dict) and body["thinking"].get("type") == "enabled"
    messages = body.get("messages") or []
    tools = body.get("tools") if isinstance(body.get("tools"), list) else []
    function_tools = [t for t in tools if isinstance(t, dict) and isinstance(t.get("function"), dict)]
    server_tools = [
        t.get("type")
        for t in tools
        if isinstance(t, dict) and not isinstance(t.get("function"), dict) and isinstance(t.get("type"), str)
    ]
    has_tools = bool(function_tools)
    web_search_declared = "deepseek_web_search" in server_tools
    tool_count = sum(1 for m in messages if isinstance(m, dict) and m.get("role") == "tool")
    system_text = "\n".join(
        _text_of(m.get("content")) for m in messages if isinstance(m, dict) and m.get("role") == "system"
    )

    last_user = ""
    for m in reversed(messages):
        if isinstance(m, dict) and m.get("role") == "user":
            last_user = _text_of(m.get("content"))
            break
    all_user_text = "\n".join(
        _text_of(m.get("content")) for m in messages if isinstance(m, dict) and m.get("role") == "user"
    )
    multi_mouse_task = "多鼠标并发测试" in all_user_text
    uia_task = "UIA结构测试" in all_user_text
    memory_extract = "【长期记忆整理】" in system_text or "【长期记忆整理】" in last_user

    STATE["requests"].append(
        {
            "model": model,
            "stream": stream,
            "thinking": thinking,
            "has_tools": has_tools,
            "tools_declared": bool(tools),
            "server_tools": server_tools,
            "web_search_declared": web_search_declared,
            "tool_count": tool_count,
            "tool_names": [
                t.get("function", {}).get("name")
                for t in function_tools
            ],
            "image_count": _image_count(messages),
            "computer_prompt": "电脑模式" in system_text,
            "voice_call_prompt": "实时语音通话" in system_text,
            "memory_prompt": "## 全局记忆" in system_text,
            "persona_prompt": "## 当前人设" in system_text,
            "memory_extract": memory_extract,
            "system_text": system_text[:6000],
            "last_user": last_user[:200],
            "all_user_text": all_user_text[:2000],
            "time": time.time(),
        }
    )
    if len(STATE["requests"]) > 200:
        STATE["requests"] = STATE["requests"][-200:]

    if not stream:
        return JSONResponse(
            {
                "id": "mock-chatcmpl-1",
                "object": "chat.completion",
                "created": int(time.time()),
                "model": model,
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "你好，我是测试回复。"},
                        "finish_reason": "stop",
                    }
                ],
            }
        )

    if "报错" in last_user and tool_count == 0:
        async def err_stream():
            payload = {"error": {"message": "模拟的服务端错误", "type": "server_error"}}
            yield f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"

        return StreamingResponse(err_stream(), media_type="text/event-stream")

    if memory_extract:
        ops: dict[str, Any] = {"add": [], "update": [], "remove": []}
        if "我叫林舟" in last_user:
            ops["add"].append({"content": "用户叫林舟", "category": "用户画像", "pinned": True})
        if "黑色" in last_user:
            ops["add"].append({"content": "用户喜欢黑色极简风格", "category": "偏好", "pinned": False})
        extracted_reply = json.dumps(ops, ensure_ascii=False)
    else:
        extracted_reply = ""

    computer_mode = has_tools or tool_count > 0
    search_requested = (
        web_search_declared
        and not memory_extract
        and not computer_mode
        and any(k in last_user for k in ("联网搜索", "搜索一下", "帮我搜索"))
    )
    reply = DEFAULT_REPLY
    if memory_extract:
        reply = extracted_reply
    elif search_requested:
        reply = SEARCH_REPLY
    elif computer_mode:
        if uia_task:
            reply = UIA_FINAL
        elif multi_mouse_task:
            reply = MULTI_MOUSE_FINAL
        else:
            reply = COMPUTER_FINAL
    elif "简短" in last_user:
        reply = "好的，这是简短回复。"
    reasoning = "用户正在测试语音链路，我需要给出一个清晰、口语化而且适合朗读的回答。"

    async def gen():
        async def send(
            delta: dict[str, Any],
            finish: str | None = None,
            server_tool_event: dict[str, Any] | None = None,
        ):
            choice: dict[str, Any] = {"index": 0, "delta": delta, "finish_reason": finish}
            if server_tool_event is not None:
                choice["server_tool_event"] = server_tool_event
            chunk = {
                "id": "mock-chatcmpl-1",
                "object": "chat.completion.chunk",
                "created": int(time.time()),
                "model": model,
                "choices": [choice],
            }
            return f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n"

        async def finish_stream():
            usage = {
                "prompt_tokens": 42,
                "completion_tokens": 60,
                "total_tokens": 102,
                "prompt_cache_hit_tokens": 32,
                "prompt_cache_miss_tokens": 10,
                "prompt_tokens_details": {"cached_tokens": 32},
            }
            if search_requested:
                usage["server_tool_use"] = {"tool_search": 1, "tool_fetch": 0, "tool_image_search": 0}
            payload = {
                "id": "mock-chatcmpl-1",
                "object": "chat.completion.chunk",
                "created": int(time.time()),
                "model": model,
                "choices": [],
                "usage": usage,
            }
            yield f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"
            yield "data: [DONE]\n\n"

        async def send_tool_call(call_id: str, name: str, args: dict[str, Any]):
            raw = json.dumps(args, ensure_ascii=False)
            if thinking:
                yield await send({"reasoning_content": f"接下来需要执行 {name} 来完成用户的请求。"})
                await asyncio.sleep(0.05)
            yield await send(
                {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {"index": 0, "id": call_id, "type": "function", "function": {"name": name, "arguments": ""}}
                    ],
                }
            )
            await asyncio.sleep(0.06)
            mid = len(raw) // 2
            for piece in (raw[:mid], raw[mid:]):
                yield await send({"tool_calls": [{"index": 0, "function": {"arguments": piece}}]})
                await asyncio.sleep(0.04)
            yield await send({}, finish="tool_calls")
            async for item in finish_stream():
                yield item

        if computer_mode and uia_task:
            if has_tools and tool_count == 0:
                async for item in send_tool_call(
                    "call_uia_1", "observe", {"window": "VoiceChat UIA Fixture", "max_elements": 40}
                ):
                    yield item
                return
            if has_tools and tool_count == 1:
                tree = ""
                for m in messages:
                    if isinstance(m, dict) and m.get("role") == "tool":
                        try:
                            payload = json.loads(m.get("content") or "{}")
                        except Exception:
                            continue
                        if isinstance(payload, dict) and payload.get("tree"):
                            tree = payload["tree"]
                refs = {}
                for line in tree.splitlines():
                    parts = line.split('"')
                    if len(parts) >= 3 and parts[1] in ("InputBox", "ConfirmButton"):
                        refs[parts[1]] = line.split()[0]
                if len(refs) == 2:
                    steps = [
                        {"action": "type", "ref": refs["InputBox"], "text": "冻结UIA中文测试"},
                        {"action": "click", "ref": refs["ConfirmButton"]},
                    ]
                else:
                    # Surface the raw tree in the error path if the frozen backend failed to observe.
                    steps = [{"action": "type", "ref": "missing", "text": "冻结UIA中文测试"}]
                async for item in send_tool_call("call_uia_2", "computer_batch", {"steps": steps}):
                    yield item
                return
            # tool_count >= 2, or force_final without tools: deliver the summary.
        elif computer_mode and multi_mouse_task:
            if has_tools and tool_count == 0:
                actions = [
                    {"mouse": "sub-1", "action": "move", "x": 220, "y": 260, "duration_ms": 900},
                    {"mouse": "sub-2", "action": "move", "x": 820, "y": 300, "duration_ms": 900},
                    {"mouse": "sub-3", "action": "move", "x": 1350, "y": 620, "duration_ms": 900},
                    {"mouse": "sub-4", "action": "move", "x": 980, "y": 780, "duration_ms": 900},
                ]
                async for item in send_tool_call("call_multi_1", "multi_mouse", {"actions": actions}):
                    yield item
                return
            if has_tools and tool_count == 1:
                await asyncio.sleep(0.15)
                async for item in send_tool_call("call_multi_2", "mouse_channels", {"action": "list"}):
                    yield item
                return
            # tool_count >= 2, or force_final without tools: deliver the summary.
        elif computer_mode:
            if has_tools and tool_count == 0:
                async for item in send_tool_call("call_mock_1", "launch_app", {"name": "calc"}):
                    yield item
                return
            if has_tools and tool_count == 1:
                await asyncio.sleep(0.25)
                async for item in send_tool_call("call_mock_2", "type_text", {"text": "语聊电脑模式测试"}):
                    yield item
                return
            # tool_count >= 2, or force_final without tools: deliver the summary.

        if search_requested:
            call_started = {
                "index": 0,
                "id": "srvtoolu_mock_search_1",
                "type": "deepseek_web_search",
                "kind": "search",
                "action": {"type": "search", "queries": [SEARCH_QUERY]},
            }
            if thinking:
                for i in range(0, len(reasoning), 8):
                    yield await send({"reasoning_content": reasoning[i : i + 8]})
                    await asyncio.sleep(0.02)
                yield await send({}, server_tool_event={"type": "step_reasoning_done", "step": 1})
            yield await send({}, server_tool_event={"type": "call_started", "step": 1, "call": call_started})
            await asyncio.sleep(0.45)
            call_completed = {
                **call_started,
                "status": "completed",
                "sources": SEARCH_SOURCES,
            }
            yield await send({}, server_tool_event={"type": "call_completed", "step": 1, "call": call_completed})
            await asyncio.sleep(0.12)
            for i in range(0, len(reply), 5):
                yield await send({"content": reply[i : i + 5]})
                await asyncio.sleep(0.03)
            final_delta = {
                "content": "",
                "server_tool_calls": [
                    {
                        "index": 0,
                        "reasoning_content": "",
                        "calls": [
                            {
                                **call_completed,
                                "index": 0,
                            }
                        ],
                    }
                ],
                "annotations": SEARCH_ANNOTATIONS,
            }
            yield await send(final_delta, finish="stop")
            async for item in finish_stream():
                yield item
            return

        if thinking:
            for i in range(0, len(reasoning), 8):
                yield await send({"reasoning_content": reasoning[i : i + 8]})
                await asyncio.sleep(0.02)
        chunk_delay = 0.25 if "慢速" in last_user else 0.03
        for i in range(0, len(reply), 5):
            yield await send({"content": reply[i : i + 5]})
            await asyncio.sleep(chunk_delay)
        yield await send({"content": ""}, finish="stop")
        async for item in finish_stream():
            yield item

    return StreamingResponse(gen(), media_type="text/event-stream")


@app.get("/health")
async def health():
    return {"ok": True}


@app.get("/models")
async def models():
    return {
        "object": "list",
        "data": [
            {"id": "deepseek-flash", "object": "model", "owned_by": "mock"},
            {"id": "deepseek-v4-pro", "object": "model", "owned_by": "mock"},
            {"id": "mock-chat-extra", "object": "model", "owned_by": "mock"},
        ],
    }


@app.get("/stats")
async def stats():
    return {
        "ok": True,
        "requests": STATE["requests"],
        "balance_requests": STATE["balance_requests"],
        "tts_requests": STATE["tts_requests"],
        "stt_requests": STATE["stt_requests"],
    }


@app.post("/stats/reset")
async def stats_reset():
    STATE["requests"] = []
    STATE["balance_requests"] = []
    STATE["tts_requests"] = []
    STATE["stt_requests"] = []
    return {"ok": True}


@app.get("/user/balance")
@app.get("/v1/user/balance")
async def user_balance(request: Request):
    STATE["balance_requests"].append(
        {
            "path": request.url.path,
            "auth": request.headers.get("authorization", ""),
            "time": time.time(),
        }
    )
    if len(STATE["balance_requests"]) > 100:
        STATE["balance_requests"] = STATE["balance_requests"][-100:]
    if request.headers.get("authorization", "") in ("Bearer bad-key", ""):
        return JSONResponse({"error": {"message": "Authentication Fails (invalid api key)"}}, status_code=401)
    return JSONResponse(MOCK_BALANCE)


@app.post("/audio/speech")
@app.post("/v1/audio/speech")
async def audio_speech(request: Request):
    body: dict[str, Any] = {}
    try:
        body = await request.json()
    except Exception:
        pass
    STATE["tts_requests"].append(
        {
            "path": request.url.path,
            "auth": request.headers.get("authorization", ""),
            "model": body.get("model"),
            "input": body.get("input"),
            "voice": body.get("voice"),
            "response_format": body.get("response_format"),
            "speed": body.get("speed"),
            "time": time.time(),
        }
    )
    if len(STATE["tts_requests"]) > 100:
        STATE["tts_requests"] = STATE["tts_requests"][-100:]
    if request.headers.get("authorization", "") in ("Bearer bad-key", ""):
        return JSONResponse({"error": {"message": "Incorrect API key provided"}}, status_code=401)
    if not body.get("input"):
        return JSONResponse({"error": {"message": "input is required"}}, status_code=400)
    fmt = str(body.get("response_format") or "wav")
    if fmt == "mp3":
        # Minimal MP3-ish header is enough for API path assertions; WAV is used by audio E2E.
        return Response(content=MOCK_TTS_WAV, media_type="audio/wav")
    return Response(content=MOCK_TTS_WAV, media_type="audio/wav")


@app.post("/audio/transcriptions")
@app.post("/v1/audio/transcriptions")
async def audio_transcriptions(request: Request):
    raw = await request.body()
    ctype = request.headers.get("content-type", "")
    fields: dict[str, str] = {}
    filename = ""
    file_bytes = 0
    m = re.search(r'boundary=(?:"([^"]+)"|([^;\s]+))', ctype)
    if m:
        boundary = (m.group(1) or m.group(2) or "").encode("utf-8")
        for part in raw.split(b"--" + boundary):
            if b"\r\n\r\n" not in part:
                continue
            head, body = part.split(b"\r\n\r\n", 1)
            head_text = head.decode("utf-8", "ignore")
            if body.endswith(b"\r\n"):
                body = body[:-2]
            name_m = re.search(r'name="([^"]*)"', head_text)
            if not name_m:
                continue
            name = name_m.group(1)
            file_m = re.search(r'filename="([^"]*)"', head_text)
            if file_m:
                filename = file_m.group(1)
                file_bytes = len(body)
            else:
                fields[name] = body.decode("utf-8", "ignore")
    STATE["stt_requests"].append(
        {
            "path": request.url.path,
            "auth": request.headers.get("authorization", ""),
            "model": fields.get("model", ""),
            "language": fields.get("language", ""),
            "filename": filename,
            "bytes": file_bytes,
            "time": time.time(),
        }
    )
    if len(STATE["stt_requests"]) > 100:
        STATE["stt_requests"] = STATE["stt_requests"][-100:]
    if request.headers.get("authorization", "") in ("Bearer bad-key", ""):
        return JSONResponse({"error": {"message": "Incorrect API key provided"}}, status_code=401)
    if file_bytes <= 0:
        return JSONResponse({"error": {"message": "audio file is required"}}, status_code=400)
    return JSONResponse({"text": "这是 API 语音识别测试"})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=17999)
    args = parser.parse_args()
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning", access_log=False)


if __name__ == "__main__":
    main()