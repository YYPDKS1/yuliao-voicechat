"""Tiny local DeepSeek-compatible mock server used for end-to-end tests.

It mimics POST /chat/completions (streaming and non-streaming, including
multimodal computer-mode tool calls) and is NEVER bundled into the installer.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import time
from typing import Any

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

app = FastAPI()

DEFAULT_REPLY = "好的，这是一次完整的语音链路测试。目前识别、对话和朗读都已经打通了，还有什么想聊的吗？"

COMPUTER_FINAL = "已经帮你打开计算器，并输入了测试文字。电脑模式测试完成。"

MULTI_MOUSE_FINAL = "多鼠标并发完成：主鼠标与 4 个子鼠标已同时移动到目标位置。"

STATE: dict[str, Any] = {"requests": []}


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
    has_tools = bool(tools)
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

    STATE["requests"].append(
        {
            "model": model,
            "stream": stream,
            "thinking": thinking,
            "has_tools": has_tools,
            "tool_count": tool_count,
            "tool_names": [
                t.get("function", {}).get("name")
                for t in tools
                if isinstance(t, dict) and isinstance(t.get("function"), dict)
            ],
            "image_count": _image_count(messages),
            "computer_prompt": "电脑模式" in system_text,
            "voice_call_prompt": "实时语音通话" in system_text,
            "last_user": last_user[:200],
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

    computer_mode = has_tools or tool_count > 0
    reply = DEFAULT_REPLY
    if computer_mode:
        reply = MULTI_MOUSE_FINAL if multi_mouse_task else COMPUTER_FINAL
    elif "简短" in last_user:
        reply = "好的，这是简短回复。"
    reasoning = "用户正在测试语音链路，我需要给出一个清晰、口语化而且适合朗读的回答。"

    async def gen():
        async def send(delta: dict[str, Any], finish: str | None = None):
            chunk = {
                "id": "mock-chatcmpl-1",
                "object": "chat.completion.chunk",
                "created": int(time.time()),
                "model": model,
                "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
            }
            return f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n"

        async def finish_stream():
            usage = {
                "id": "mock-chatcmpl-1",
                "object": "chat.completion.chunk",
                "created": int(time.time()),
                "model": model,
                "choices": [],
                "usage": {"prompt_tokens": 42, "completion_tokens": 60, "total_tokens": 102},
            }
            yield f"data: {json.dumps(usage, ensure_ascii=False)}\n\n"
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

        if computer_mode and multi_mouse_task:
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
    return {"ok": True, "requests": STATE["requests"]}


@app.post("/stats/reset")
async def stats_reset():
    STATE["requests"] = []
    return {"ok": True}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=17999)
    args = parser.parse_args()
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning", access_log=False)


if __name__ == "__main__":
    main()