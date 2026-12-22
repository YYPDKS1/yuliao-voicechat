"""Catalog of built-in LLM API providers and protocol helpers.

Every built-in entry only contains public endpoint metadata.  The list is
intentionally data-driven so the settings UI can render it directly and new
providers can be added without touching the client code.
"""

from __future__ import annotations

from typing import Any

PROTOCOLS = ("openai", "anthropic")
OPENAI_COMPATIBLE = "openai"
ANTHROPIC_NATIVE = "anthropic"

# NOTE: Keep base URLs at the API root that is meant to be followed by
# `/chat/completions` (OpenAI protocol) or `/v1/messages` (Anthropic protocol).
# Providers occasionally move endpoints; users can always edit Base URL or pick
# "自定义 API".
API_PROVIDERS: list[dict[str, Any]] = [
    # ------------------------------------------------------------- international
    {
        "id": "deepseek",
        "name": "DeepSeek",
        "group": "热门",
        "protocol": OPENAI_COMPATIBLE,
        "base_url": "https://api.deepseek.com",
        "api_key_url": "https://platform.deepseek.com/api_keys",
        "key_required": True,
        "key_placeholder": "sk-...",
        "desc": "DeepSeek 官方 API，支持视觉与电脑模式（推荐 Flash）。",
        "default_models": ["deepseek-flash", "deepseek-v4-pro"],
    },
    {
        "id": "openai",
        "name": "OpenAI",
        "group": "热门",
        "protocol": OPENAI_COMPATIBLE,
        "base_url": "https://api.openai.com/v1",
        "api_key_url": "https://platform.openai.com/api-keys",
        "key_required": True,
        "key_placeholder": "sk-...",
        "desc": "OpenAI 官方 API，支持 GPT 系列与推理模型。",
        "default_models": ["gpt-4o", "gpt-4o-mini"],
    },
    {
        "id": "anthropic",
        "name": "Anthropic Claude（原生协议）",
        "group": "热门",
        "protocol": ANTHROPIC_NATIVE,
        "base_url": "https://api.anthropic.com",
        "api_key_url": "https://console.anthropic.com/settings/keys",
        "key_required": True,
        "key_placeholder": "sk-ant-...",
        "desc": "Anthropic 原生 Messages API，支持 Claude 系列、流式与工具调用。",
        "default_models": ["claude-sonnet-4-5", "claude-haiku-4-5"],
    },
    {
        "id": "gemini",
        "name": "Google Gemini（OpenAI 兼容）",
        "group": "热门",
        "protocol": OPENAI_COMPATIBLE,
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "api_key_url": "https://aistudio.google.com/app/apikey",
        "key_required": True,
        "key_placeholder": "AIza...",
        "desc": "通过 Gemini 官方 OpenAI 兼容端点接入，支持图片理解。",
        "default_models": ["gemini-2.5-flash", "gemini-2.5-pro"],
    },
    {
        "id": "openrouter",
        "name": "OpenRouter",
        "group": "聚合平台",
        "protocol": OPENAI_COMPATIBLE,
        "base_url": "https://openrouter.ai/api/v1",
        "api_key_url": "https://openrouter.ai/keys",
        "key_required": True,
        "key_placeholder": "sk-or-v1-...",
        "desc": "一个 Key 聚合数百个模型（OpenAI、Claude、Gemini、DeepSeek 等）。",
        "default_models": [],
    },
    {
        "id": "xai",
        "name": "xAI Grok",
        "group": "热门",
        "protocol": OPENAI_COMPATIBLE,
        "base_url": "https://api.x.ai/v1",
        "api_key_url": "https://console.x.ai/",
        "key_required": True,
        "key_placeholder": "xai-...",
        "desc": "xAI 官方 API，Grok 系列模型。",
        "default_models": ["grok-3-mini", "grok-4"],
    },
    {
        "id": "groq",
        "name": "Groq",
        "group": "热门",
        "protocol": OPENAI_COMPATIBLE,
        "base_url": "https://api.groq.com/openai/v1",
        "api_key_url": "https://console.groq.com/keys",
        "key_required": True,
        "key_placeholder": "gsk_...",
        "desc": "超低延迟推理云，适合语音对话。",
        "default_models": [],
    },
    {
        "id": "mistral",
        "name": "Mistral AI",
        "group": "国际服务",
        "protocol": OPENAI_COMPATIBLE,
        "base_url": "https://api.mistral.ai/v1",
        "api_key_url": "https://console.mistral.ai/api-keys/",
        "key_required": True,
        "key_placeholder": "...",
        "desc": "Mistral 官方 API，支持视觉模型 Pixtral。",
        "default_models": [],
    },
    {
        "id": "together",
        "name": "Together AI",
        "group": "聚合平台",
        "protocol": OPENAI_COMPATIBLE,
        "base_url": "https://api.together.xyz/v1",
        "api_key_url": "https://api.together.ai/settings/api-keys",
        "key_required": True,
        "key_placeholder": "...",
        "desc": "开源模型托管与推理平台。",
        "default_models": [],
    },
    {
        "id": "fireworks",
        "name": "Fireworks AI",
        "group": "聚合平台",
        "protocol": OPENAI_COMPATIBLE,
        "base_url": "https://api.fireworks.ai/inference/v1",
        "api_key_url": "https://fireworks.ai/account/api-keys",
        "key_required": True,
        "key_placeholder": "fw_...",
        "desc": "高速开源模型推理平台。",
        "default_models": [],
    },
    {
        "id": "perplexity",
        "name": "Perplexity",
        "group": "国际服务",
        "protocol": OPENAI_COMPATIBLE,
        "base_url": "https://api.perplexity.ai",
        "api_key_url": "https://www.perplexity.ai/settings/api",
        "key_required": True,
        "key_placeholder": "pplx-...",
        "desc": "带联网搜索能力的 Sonar 模型。",
        "default_models": ["sonar", "sonar-pro"],
    },
    {
        "id": "deepinfra",
        "name": "DeepInfra",
        "group": "聚合平台",
        "protocol": OPENAI_COMPATIBLE,
        "base_url": "https://api.deepinfra.com/v1/openai",
        "api_key_url": "https://deepinfra.com/dash/api_keys",
        "key_required": True,
        "key_placeholder": "...",
        "desc": "高性价比开源模型 API。",
        "default_models": [],
    },
    # ------------------------------------------------------------------ domestic
    {
        "id": "siliconflow",
        "name": "硅基流动 SiliconFlow",
        "group": "国内服务",
        "protocol": OPENAI_COMPATIBLE,
        "base_url": "https://api.siliconflow.cn/v1",
        "api_key_url": "https://cloud.siliconflow.cn/account/ak",
        "key_required": True,
        "key_placeholder": "sk-...",
        "desc": "国内聚合平台，包含 DeepSeek、Qwen、GLM 等模型。",
        "default_models": [],
    },
    {
        "id": "dashscope",
        "name": "阿里云百炼（通义千问）",
        "group": "国内服务",
        "protocol": OPENAI_COMPATIBLE,
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "api_key_url": "https://bailian.console.aliyun.com/?apiKey=1",
        "key_required": True,
        "key_placeholder": "sk-...",
        "desc": "阿里云 DashScope 兼容模式，通义千问全系模型。",
        "default_models": ["qwen-plus", "qwen-max", "qwen-vl-plus"],
    },
    {
        "id": "moonshot",
        "name": "月之暗面 Kimi",
        "group": "国内服务",
        "protocol": OPENAI_COMPATIBLE,
        "base_url": "https://api.moonshot.cn/v1",
        "api_key_url": "https://platform.moonshot.cn/console/api-keys",
        "key_required": True,
        "key_placeholder": "sk-...",
        "desc": "Moonshot 官方 API，Kimi 系列模型。",
        "default_models": ["kimi-k2-turbo-preview", "moonshot-v1-auto"],
    },
    {
        "id": "zhipu",
        "name": "智谱 AI（BigModel）",
        "group": "国内服务",
        "protocol": OPENAI_COMPATIBLE,
        "base_url": "https://open.bigmodel.cn/api/paas/v4",
        "api_key_url": "https://open.bigmodel.cn/usercenter/apikeys",
        "key_required": True,
        "key_placeholder": "...",
        "desc": "GLM 系列模型，支持视觉与工具调用。",
        "default_models": ["glm-4-plus", "glm-4-flash", "glm-4v-plus"],
    },
    {
        "id": "ark",
        "name": "火山方舟（豆包）",
        "group": "国内服务",
        "protocol": OPENAI_COMPATIBLE,
        "base_url": "https://ark.cn-beijing.volces.com/api/v3",
        "api_key_url": "https://console.volcengine.com/ark/region:cn-beijing/apiKey",
        "key_required": True,
        "key_placeholder": "...",
        "desc": "火山引擎方舟平台，豆包大模型；模型名可填推理接入点 ID。",
        "default_models": [],
    },
    {
        "id": "qianfan",
        "name": "百度智能云千帆",
        "group": "国内服务",
        "protocol": OPENAI_COMPATIBLE,
        "base_url": "https://qianfan.baidubce.com/v2",
        "api_key_url": "https://console.bce.baidu.com/iam/#/iam/apikey/list",
        "key_required": True,
        "key_placeholder": "bce-v3/...",
        "desc": "千帆 V2 OpenAI 兼容接口，文心等模型。",
        "default_models": ["ernie-4.5-turbo-128k", "ernie-speed-128k"],
    },
    {
        "id": "hunyuan",
        "name": "腾讯混元",
        "group": "国内服务",
        "protocol": OPENAI_COMPATIBLE,
        "base_url": "https://api.hunyuan.cloud.tencent.com/v1",
        "api_key_url": "https://console.cloud.tencent.com/hunyuan/api-key",
        "key_required": True,
        "key_placeholder": "sk-...",
        "desc": "腾讯混元 OpenAI 兼容接口。",
        "default_models": ["hunyuan-turbos-latest", "hunyuan-t1-latest"],
    },
    {
        "id": "minimax",
        "name": "MiniMax",
        "group": "国内服务",
        "protocol": OPENAI_COMPATIBLE,
        "base_url": "https://api.minimaxi.com/v1",
        "api_key_url": "https://platform.minimaxi.com/user-center/basic-information/interface-key",
        "key_required": True,
        "key_placeholder": "...",
        "desc": "MiniMax 开放平台 OpenAI 兼容接口。",
        "default_models": [],
    },
    {
        "id": "spark",
        "name": "讯飞星火",
        "group": "国内服务",
        "protocol": OPENAI_COMPATIBLE,
        "base_url": "https://spark-api-open.xf-yun.com/v1",
        "api_key_url": "https://console.xfyun.cn/",
        "key_required": True,
        "key_placeholder": "...",
        "desc": "讯飞星火 OpenAI 兼容接口；模型名可填控制台中的服务版本。",
        "default_models": [],
    },
    {
        "id": "stepfun",
        "name": "阶跃星辰 StepFun",
        "group": "国内服务",
        "protocol": OPENAI_COMPATIBLE,
        "base_url": "https://api.stepfun.com/v1",
        "api_key_url": "https://platform.stepfun.com/interface-key",
        "key_required": True,
        "key_placeholder": "...",
        "desc": "阶跃星辰 Step 系列模型。",
        "default_models": [],
    },
    {
        "id": "lingyi",
        "name": "零一万物 01.AI",
        "group": "国内服务",
        "protocol": OPENAI_COMPATIBLE,
        "base_url": "https://api.lingyiwanwu.com/v1",
        "api_key_url": "https://platform.lingyiwanwu.com/apikeys",
        "key_required": True,
        "key_placeholder": "...",
        "desc": "Yi 系列大模型。",
        "default_models": [],
    },
    {
        "id": "baichuan",
        "name": "百川智能",
        "group": "国内服务",
        "protocol": OPENAI_COMPATIBLE,
        "base_url": "https://api.baichuan-ai.com/v1",
        "api_key_url": "https://platform.baichuan-ai.com/console/apikey",
        "key_required": True,
        "key_placeholder": "sk-...",
        "desc": "Baichuan 系列模型。",
        "default_models": [],
    },
    # --------------------------------------------------------------------- local
    {
        "id": "ollama",
        "name": "Ollama（本地）",
        "group": "本地部署",
        "protocol": OPENAI_COMPATIBLE,
        "base_url": "http://127.0.0.1:11434/v1",
        "api_key_url": "https://ollama.com/download",
        "key_required": False,
        "key_placeholder": "本地服务无需 Key，留空即可",
        "desc": "连接本机 Ollama 的 OpenAI 兼容接口，可自动读取已下载模型。",
        "default_models": [],
    },
    {
        "id": "lmstudio",
        "name": "LM Studio（本地）",
        "group": "本地部署",
        "protocol": OPENAI_COMPATIBLE,
        "base_url": "http://127.0.0.1:1234/v1",
        "api_key_url": "https://lmstudio.ai/",
        "key_required": False,
        "key_placeholder": "本地服务无需 Key，留空即可",
        "desc": "连接 LM Studio 本地服务器的 OpenAI 兼容接口。",
        "default_models": [],
    },
    {
        "id": "vllm",
        "name": "vLLM（本地 / 自建）",
        "group": "本地部署",
        "protocol": OPENAI_COMPATIBLE,
        "base_url": "http://127.0.0.1:8000/v1",
        "api_key_url": "",
        "key_required": False,
        "key_placeholder": "未启用鉴权可留空",
        "desc": "连接 vLLM、SGLang、llama.cpp 等自建 OpenAI 兼容服务。",
        "default_models": [],
    },
    # -------------------------------------------------------------------- custom
    {
        "id": "custom",
        "name": "自定义 API",
        "group": "自定义",
        "protocol": OPENAI_COMPATIBLE,
        "base_url": "",
        "api_key_url": "",
        "key_required": False,
        "key_placeholder": "填写你的 API Key（本地服务可留空）",
        "desc": "连接任意 OpenAI 兼容或 Anthropic 兼容接口，可自定义 Base URL 和模型名。",
        "default_models": [],
    },
]

PROVIDER_BY_ID: dict[str, dict[str, Any]] = {p["id"]: p for p in API_PROVIDERS}
DEFAULT_PROVIDER_ID = "deepseek"
CUSTOM_PROVIDER_ID = "custom"


def public_providers() -> list[dict[str, Any]]:
    """Return a copy safe to serialize in API responses."""
    return [dict(p, default_models=list(p.get("default_models") or [])) for p in API_PROVIDERS]


def provider_by_id(provider_id: Any) -> dict[str, Any] | None:
    if not isinstance(provider_id, str):
        return None
    return PROVIDER_BY_ID.get(provider_id.strip().lower())


def normalize_protocol(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    proto = value.strip().lower()
    return proto if proto in PROTOCOLS else None


def provider_protocol(cfg: dict[str, Any]) -> str:
    """Effective wire protocol for a config dict."""
    pid = str(cfg.get("provider") or "").strip().lower()
    if pid == CUSTOM_PROVIDER_ID:
        return normalize_protocol(cfg.get("protocol")) or OPENAI_COMPATIBLE
    prov = PROVIDER_BY_ID.get(pid)
    if prov:
        return str(prov["protocol"])
    explicit = normalize_protocol(cfg.get("protocol"))
    if explicit:
        return explicit
    base = str(cfg.get("base_url") or "").lower()
    if "anthropic" in base:
        return ANTHROPIC_NATIVE
    return OPENAI_COMPATIBLE


def provider_label(cfg: dict[str, Any]) -> str:
    """Human-readable provider name used in messages and error hints."""
    pid = str(cfg.get("provider") or "").strip().lower()
    prov = PROVIDER_BY_ID.get(pid)
    if prov:
        return str(prov["name"])
    base = str(cfg.get("base_url") or "").lower()
    model = str(cfg.get("model") or "").lower()
    if "deepseek" in base or model.startswith("deepseek"):
        return "DeepSeek"
    if "anthropic" in base:
        return "Anthropic"
    return "API"


def provider_key_required(cfg: dict[str, Any]) -> bool:
    pid = str(cfg.get("provider") or "").strip().lower()
    prov = PROVIDER_BY_ID.get(pid)
    if prov is None:
        return True
    return bool(prov.get("key_required", True))