"""公共底座（core/settings、core/sse、core/llm_client、prompts/registry）单元测试。"""

from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from storyboard_analyzer.core.llm_client import (
    LLMClientError,
    LLMConfig,
    _build_chat_endpoint,
    chat_completion,
    stream_chat_completion,
)
from storyboard_analyzer.core.settings import (
    get_deploy_mode,
    load_settings,
    mask_api_key,
    resolve_llm_api_key,
    resolve_llm_config,
    save_settings,
)
from storyboard_analyzer.core.sse import SSE_HEADERS, format_sse_event, sse_error_event, sse_response
from storyboard_analyzer.prompts.registry import (
    get_default_prompt,
    get_prompt,
    list_builtin_prompts,
)


class _FakeHTTPResponse:
    """模拟 urllib.request.urlopen 返回的上下文管理器对象。"""

    def __init__(self, body_bytes: bytes) -> None:
        self._stream = io.BytesIO(body_bytes)

    def read(self) -> bytes:
        return self._stream.read()

    def __iter__(self):
        return iter(self._stream)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        return False


class TestCoreSettings(unittest.TestCase):
    """测试统一配置与环境变量解析。"""

    def test_load_and_save_settings(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            cfg_path = Path(tmpdir) / ".framemind_settings.json"
            self.assertEqual(load_settings(cfg_path), {})
            save_settings({"llm_model": "deepseek-reasoner"}, cfg_path)
            self.assertEqual(load_settings(cfg_path), {"llm_model": "deepseek-reasoner"})

    def test_mask_api_key(self) -> None:
        self.assertEqual(mask_api_key(""), "")
        self.assertEqual(mask_api_key("123456"), "******")
        self.assertEqual(mask_api_key("sk-abcdefgh1234"), "sk-****1234")

    def test_resolve_llm_api_key_priority(self) -> None:
        with patch.dict(os.environ, {"DEEPSEEK_API_KEY": "env-key-123456"}, clear=True):
            key, source = resolve_llm_api_key({"llm_api_key": "file-key-999999"})
            self.assertEqual((key, source), ("file-key-999999", "settings"))

            key2, source2 = resolve_llm_api_key({})
            self.assertEqual((key2, source2), ("env-key-123456", "env"))

    def test_resolve_llm_config_fallback(self) -> None:
        with patch.dict(
            os.environ,
            {
                "FRAMEMIND_LLM_API_KEY": "env-sk-12345678",
                "FRAMEMIND_LLM_BASE_URL": "https://example.com/v1/",
                "FRAMEMIND_LLM_MODEL": "custom-model",
            },
            clear=True,
        ):
            cfg = resolve_llm_config(settings={})
            self.assertEqual(cfg.api_key, "env-sk-12345678")
            self.assertEqual(cfg.api_key_source, "env")
            self.assertEqual(cfg.base_url, "https://example.com/v1")
            self.assertEqual(cfg.model, "custom-model")

    def test_deploy_mode_detection(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(get_deploy_mode(), "local")
        with patch.dict(os.environ, {"FRAMEMIND_DEPLOY_MODE": "public"}, clear=True):
            self.assertEqual(get_deploy_mode(), "public")


class TestCoreSSE(unittest.TestCase):
    """测试统一 SSE 格式化与响应封装。"""

    def test_format_and_error_event(self) -> None:
        frame = format_sse_event("delta", {"text": "你好"})
        self.assertEqual(frame, 'event: delta\ndata: {"text": "你好"}\n\n')

        err_frame = sse_error_event("生成失败", code=500)
        self.assertIn("event: error\n", err_frame)
        self.assertIn('"message": "生成失败"', err_frame)
        self.assertIn('"code": 500', err_frame)

    def test_sse_response_headers(self) -> None:
        resp = sse_response(iter(["event: done\ndata: {}\n\n"]))
        self.assertEqual(resp.media_type, "text/event-stream; charset=utf-8")
        for k, v in SSE_HEADERS.items():
            self.assertEqual(resp.headers.get(k), v)


class TestCoreLLMClient(unittest.TestCase):
    """测试统一大模型同步与流式客户端。"""

    def test_build_chat_endpoint(self) -> None:
        self.assertEqual(
            _build_chat_endpoint("https://api.deepseek.com"),
            "https://api.deepseek.com/v1/chat/completions",
        )
        self.assertEqual(
            _build_chat_endpoint("https://api.deepseek.com/v1/"),
            "https://api.deepseek.com/v1/chat/completions",
        )
        self.assertEqual(
            _build_chat_endpoint("https://api.deepseek.com/v1/chat/completions"),
            "https://api.deepseek.com/v1/chat/completions",
        )

    def test_missing_api_key_raises_chinese_error(self) -> None:
        cfg = LLMConfig(api_key="", base_url="https://api.deepseek.com", model="deepseek-chat")
        with self.assertRaises(LLMClientError) as ctx:
            chat_completion([{"role": "user", "content": "hi"}], config=cfg)
        self.assertIn("API Key", str(ctx.exception))

    def test_chat_completion_sync(self) -> None:
        fake_payload = {
            "choices": [
                {
                    "message": {
                        "content": "分镜拆解完成",
                        "reasoning_content": "先分析景别",
                    }
                }
            ],
            "usage": {"total_tokens": 42},
        }
        cfg = LLMConfig(api_key="sk-test123456", base_url="https://api.deepseek.com", model="deepseek-chat")
        with patch(
            "urllib.request.urlopen",
            return_value=_FakeHTTPResponse(json.dumps(fake_payload).encode("utf-8")),
        ):
            res = chat_completion([{"role": "user", "content": "测试"}], config=cfg)
            self.assertEqual(res["content"], "分镜拆解完成")
            self.assertEqual(res["reasoning"], "先分析景别")
            self.assertEqual(res["usage"]["total_tokens"], 42)

    def test_stream_chat_completion(self) -> None:
        stream_lines = (
            b'data: {"choices":[{"delta":{"reasoning_content":"\xe6\x80\x9d\xe8\x80\x83"}}]}\n'
            b'data: {"choices":[{"delta":{"content":"\xe4\xbd\xa0\xe5\xa5\xbd"}}]}\n'
            b"data: [DONE]\n"
        )
        cfg = LLMConfig(api_key="sk-test123456", base_url="https://api.deepseek.com", model="deepseek-chat")
        with patch("urllib.request.urlopen", return_value=_FakeHTTPResponse(stream_lines)):
            chunks = list(stream_chat_completion([{"role": "user", "content": "测试"}], config=cfg))
            self.assertEqual(
                chunks,
                [
                    {"type": "reasoning", "text": "思考"},
                    {"type": "content", "text": "你好"},
                ],
            )


class TestPromptsRegistry(unittest.TestCase):
    """测试统一提示词注册中心。"""

    def test_list_and_load_builtin_prompts(self) -> None:
        ids = list_builtin_prompts()
        self.assertIn("base_system", ids)
        self.assertIn("script_studio", ids)
        self.assertTrue(len(get_default_prompt("base_system")) > 0)

    def test_settings_override(self) -> None:
        overridden = get_prompt(
            "script_studio",
            settings_override_key="script_studio_prompt",
            settings={"script_studio_prompt": "自定义实拍提示词"},
        )
        self.assertEqual(overridden, "自定义实拍提示词")

        fallback = get_prompt(
            "script_studio",
            settings_override_key="script_studio_prompt",
            settings={"script_studio_prompt": ""},
        )
        self.assertEqual(fallback, get_default_prompt("script_studio"))


if __name__ == "__main__":
    unittest.main()
