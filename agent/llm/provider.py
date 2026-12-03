from __future__ import annotations

from copy import deepcopy
import json
from typing import Any, TypeVar
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from pydantic import BaseModel

from .base import StructuredLLMProvider


T = TypeVar("T", bound=BaseModel)


class UnavailableProvider(StructuredLLMProvider):
    def generate_structured(self, **_: Any) -> T:
        raise RuntimeError("未配置 LLM Provider；未伪造在线调用结果。")


class _NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class OpenAICompatibleProvider(StructuredLLMProvider):
    requires_grounded_plan = True

    def __init__(self, *, base_url: str, model: str, api_key: str, timeout: float):
        self.endpoint = f"{base_url.rstrip('/')}/chat/completions"
        self.model = model
        self._api_key = api_key
        self.timeout = timeout

    def generate_structured(
        self,
        *,
        system_prompt: str,
        payload: dict[str, Any],
        response_model: type[T],
        temperature: float = 0.0,
    ) -> T:
        body = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system_prompt + "\nReturn exactly one JSON object."},
                {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
            ],
            "response_format": {"type": "json_object"},
        }
        if temperature:
            body["temperature"] = temperature
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        request = Request(self.endpoint, json.dumps(body, ensure_ascii=False).encode("utf-8"), headers, method="POST")
        try:
            with build_opener(_NoRedirects()).open(request, timeout=self.timeout) as response:
                data = json.load(response)
        except HTTPError as error:
            error.close()
            raise RuntimeError(f"大模型服务返回 HTTP {error.code}。") from None
        except (URLError, OSError):
            raise RuntimeError("无法连接大模型服务，或请求已超时。") from None
        except ValueError:
            raise RuntimeError("大模型服务未返回有效的 JSON 响应。") from None

        try:
            choice = data["choices"][0]
            message = choice["message"]
            if choice.get("finish_reason") != "stop" or message.get("refusal"):
                raise ValueError("Incomplete or refused completion")
            return response_model.model_validate_json(message["content"])
        except (AttributeError, KeyError, IndexError, TypeError, ValueError):
            raise RuntimeError("大模型未返回完整且符合格式的查询计划。") from None


class StaticStructuredProvider(StructuredLLMProvider):
    """Deterministic test provider that returns one preconfigured payload."""

    def __init__(self, response: dict[str, Any]):
        self.response = deepcopy(response)

    def generate_structured(
        self,
        *,
        system_prompt: str,
        payload: dict[str, Any],
        response_model: type[T],
        temperature: float = 0.0,
    ) -> T:
        return response_model.model_validate(deepcopy(self.response))

