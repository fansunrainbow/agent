import os
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field

from .provider import OpenAICompatibleProvider


class LLMConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: str = "unavailable"
    model: str | None = None
    temperature: float = Field(default=0.0, ge=0, le=2)


def load_llm_provider() -> OpenAICompatibleProvider | None:
    mode = os.getenv("LLM_PROVIDER", "").strip().lower()
    if mode in {"", "disabled"}:
        return None
    if mode != "openai_compatible":
        raise ValueError("LLM_PROVIDER 必须为 disabled 或 openai_compatible。")

    base_url = os.getenv("LLM_BASE_URL", "").strip()
    model = os.getenv("LLM_MODEL", "").strip()
    api_key = os.getenv("LLM_API_KEY", "").strip()
    endpoint = urlsplit(base_url)
    local = endpoint.hostname in {"127.0.0.1", "localhost", "::1"}
    if not endpoint.hostname or endpoint.username is not None or endpoint.query or endpoint.fragment:
        raise ValueError("LLM_BASE_URL 必须是模型服务的 API 根地址。")
    if endpoint.scheme != "https" and not (endpoint.scheme == "http" and local):
        raise ValueError("模型服务须使用 HTTPS，本机回环地址可使用 HTTP。")
    if not model or (not local and not api_key):
        raise ValueError("请配置 LLM_MODEL，远程模型还需要 LLM_API_KEY。")
    try:
        timeout = float(os.getenv("LLM_TIMEOUT_SECONDS", "30"))
    except ValueError:
        timeout = 0
    if not 0 < timeout <= 120:
        raise ValueError("LLM_TIMEOUT_SECONDS 必须大于 0 且不超过 120。")
    return OpenAICompatibleProvider(base_url=base_url, model=model, api_key=api_key, timeout=timeout)

