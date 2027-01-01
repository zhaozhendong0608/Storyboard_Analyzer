"""统一 SSE（Server-Sent Events）流式推送工具。

职责边界：
- 统一格式化标准 SSE 帧（`event: ...\ndata: ...\n\n`）；
- 统一提供防反向代理缓冲的响应头；
- 统一封装 FastAPI `StreamingResponse`。
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Iterator
from typing import Any

from fastapi.responses import StreamingResponse

# 标准 SSE 响应头：禁用浏览器缓存与 Nginx/反向代理缓冲
SSE_HEADERS: dict[str, str] = {
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}


def format_sse_event(event: str, data: Any) -> str:
    """将事件名与负载序列化为标准 SSE 文本帧。"""
    payload = json.dumps(data, ensure_ascii=False)
    return f"event: {event}\ndata: {payload}\n\n"


def sse_error_event(message: str, **extra: Any) -> str:
    """生成统一格式的错误事件帧。"""
    body: dict[str, Any] = {"message": message}
    if extra:
        body.update(extra)
    return format_sse_event("error", body)


def sse_response(
    stream: Iterator[str] | AsyncIterator[str],
    *,
    headers: dict[str, str] | None = None,
) -> StreamingResponse:
    """将文本帧生成器包装为标准 SSE `StreamingResponse`。"""
    merged_headers = dict(SSE_HEADERS)
    if headers:
        merged_headers.update(headers)
    return StreamingResponse(
        stream,
        media_type="text/event-stream; charset=utf-8",
        headers=merged_headers,
    )
