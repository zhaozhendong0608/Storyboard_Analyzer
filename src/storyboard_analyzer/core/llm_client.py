"""统一大模型（OpenAI / DeepSeek 兼容协议）调用客户端。

职责边界：
- 提供同步 `chat_completion` 与流式 `stream_chat_completion` 两种标准调用方式；
- 内置基础超时控制、可重试网络错误重试、以及统一的中文异常提示；
- 自动兼容 `base_url` 是否自带 `/v1` 后缀；
- 严禁依赖 `web/` 或具体业务模块。
"""

from __future__ import annotations

import json
import logging
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

from .settings import resolve_llm_config

logger = logging.getLogger("framemind.core.llm_client")


class LLMClientError(RuntimeError):
    """大模型调用统一异常（携带可读的中文错误信息与可选 HTTP 状态码）。"""

    def __init__(self, message: str, *, status_code: int | None = None, detail: str = "") -> None:
        super().__init__(message)
        self.status_code = status_code
        self.detail = detail


@dataclass(frozen=True)
class LLMConfig:
    """单次大模型调用配置。"""

    api_key: str
    base_url: str
    model: str
    timeout: float = 120.0
    max_retries: int = 2

    @classmethod
    def from_settings(
        cls,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        timeout: float = 120.0,
        max_retries: int = 2,
        settings: dict[str, Any] | None = None,
    ) -> "LLMConfig":
        """从统一配置中心解析并构造 `LLMConfig`。"""
        resolved = resolve_llm_config(
            api_key=api_key,
            base_url=base_url,
            model=model,
            settings=settings,
        )
        return cls(
            api_key=resolved.api_key,
            base_url=resolved.base_url,
            model=resolved.model,
            timeout=timeout,
            max_retries=max_retries,
        )


def _build_chat_endpoint(base_url: str) -> str:
    """规范化 OpenAI 兼容 Chat Completions 接口地址。"""
    clean = (base_url or "").strip().rstrip("/")
    if not clean:
        raise LLMClientError("大模型接口地址（base_url）不能为空，请检查配置。")
    if clean.endswith("/chat/completions"):
        return clean
    if clean.endswith("/v1"):
        return f"{clean}/chat/completions"
    return f"{clean}/v1/chat/completions"


def _build_request(
    config: LLMConfig,
    messages: list[dict[str, Any]],
    *,
    stream: bool,
    temperature: float | None = None,
    max_tokens: int | None = None,
    extra_body: dict[str, Any] | None = None,
) -> urllib.request.Request:
    """构造标准 OpenAI 兼容 HTTP 请求对象。"""
    if not config.api_key:
        raise LLMClientError("未配置大模型 API Key，请在「设置」或环境变量中填写后再试。")

    endpoint = _build_chat_endpoint(config.base_url)
    payload: dict[str, Any] = {
        "model": config.model,
        "messages": messages,
        "stream": stream,
    }
    if temperature is not None:
        payload["temperature"] = temperature
    if max_tokens is not None:
        payload["max_tokens"] = max_tokens
    if extra_body:
        payload.update(extra_body)

    body_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    return urllib.request.Request(
        endpoint,
        data=body_bytes,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {config.api_key}",
        },
        method="POST",
    )


def _format_http_error(exc: urllib.error.HTTPError) -> LLMClientError:
    """将 HTTPError 转换为统一的中文 LLMClientError。"""
    detail = ""
    try:
        detail = exc.read().decode("utf-8", errors="ignore")[:500]
    except Exception:
        detail = ""
    return LLMClientError(
        f"大模型接口返回异常（HTTP {exc.code}）：{detail or exc.reason}",
        status_code=exc.code,
        detail=detail,
    )


def chat_completion(
    messages: list[dict[str, Any]],
    *,
    config: LLMConfig | None = None,
    temperature: float | None = None,
    max_tokens: int | None = None,
    extra_body: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """同步调用大模型，返回完整文本、思考内容与原始响应。

    返回结构：
    `{"content": str, "reasoning": str, "usage": dict, "raw": dict}`
    """
    cfg = config or LLMConfig.from_settings()
    req = _build_request(
        cfg,
        messages,
        stream=False,
        temperature=temperature,
        max_tokens=max_tokens,
        extra_body=extra_body,
    )

    last_error: Exception | None = None
    attempts = max(1, cfg.max_retries + 1)
    for attempt in range(1, attempts + 1):
        try:
            with urllib.request.urlopen(req, timeout=cfg.timeout) as resp:
                raw_text = resp.read().decode("utf-8")
            parsed = json.loads(raw_text)
            choice = (parsed.get("choices") or [{}])[0]
            msg = choice.get("message") or {}
            return {
                "content": str(msg.get("content") or ""),
                "reasoning": str(msg.get("reasoning_content") or ""),
                "usage": parsed.get("usage") or {},
                "raw": parsed,
            }
        except urllib.error.HTTPError as exc:
            err = _format_http_error(exc)
            # 仅对 429 限流或 5xx 服务端错误进行重试
            if exc.code in (429, 500, 502, 503, 504) and attempt < attempts:
                logger.warning("大模型调用触发 HTTP %s，第 %d/%d 次重试…", exc.code, attempt, attempts)
                time.sleep(min(2.0 * attempt, 5.0))
                last_error = err
                continue
            raise err from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            last_error = exc
            if attempt < attempts:
                logger.warning("大模型网络请求超时或中断（%s），第 %d/%d 次重试…", exc, attempt, attempts)
                time.sleep(min(2.0 * attempt, 5.0))
                continue
            raise LLMClientError(f"大模型网络连接失败：{exc}") from exc
        except json.JSONDecodeError as exc:
            raise LLMClientError(f"大模型返回内容不是合法 JSON：{exc}") from exc

    raise LLMClientError(f"大模型调用失败：{last_error}")


def stream_chat_completion(
    messages: list[dict[str, Any]],
    *,
    config: LLMConfig | None = None,
    temperature: float | None = None,
    max_tokens: int | None = None,
    extra_body: dict[str, Any] | None = None,
) -> Iterator[dict[str, str]]:
    """流式调用大模型，逐块产出增量字典。

    每个产出项格式为：
    - `{"type": "reasoning", "text": "..."}`（思考过程，如 DeepSeek R1）
    - `{"type": "content", "text": "..."}`（正文增量）
    """
    cfg = config or LLMConfig.from_settings()
    req = _build_request(
        cfg,
        messages,
        stream=True,
        temperature=temperature,
        max_tokens=max_tokens,
        extra_body=extra_body,
    )

    try:
        with urllib.request.urlopen(req, timeout=cfg.timeout) as resp:
            for raw_line in resp:
                line = raw_line.decode("utf-8", errors="ignore").strip()
                if not line or not line.startswith("data:"):
                    continue
                data_str = line[5:].strip()
                if data_str == "[DONE]":
                    break
                try:
                    chunk = json.loads(data_str)
                except json.JSONDecodeError:
                    continue
                choices = chunk.get("choices") or []
                if not choices:
                    continue
                delta = choices[0].get("delta") or {}
                reasoning = delta.get("reasoning_content")
                if reasoning:
                    yield {"type": "reasoning", "text": str(reasoning)}
                content = delta.get("content")
                if content:
                    yield {"type": "content", "text": str(content)}
    except urllib.error.HTTPError as exc:
        raise _format_http_error(exc) from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise LLMClientError(f"大模型流式连接中断：{exc}") from exc
