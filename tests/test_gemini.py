import os
import unittest
from types import SimpleNamespace
from pathlib import Path
from unittest.mock import Mock, patch

import httpx
from google.genai import errors
from streamlit.testing.v1 import AppTest

import assistant_service as assistant
import gemini_client as gemini
from news_service import NewsCollector


def chunk(text, thought=False):
    return SimpleNamespace(candidates=[SimpleNamespace(content=SimpleNamespace(parts=[SimpleNamespace(text=text, thought=thought)]))])


class GeminiTests(unittest.TestCase):
    def test_context_retains_five_complete_turns_and_current_prompt(self):
        history = [{"role": "user" if i % 2 == 0 else "model", "content": str(i)} for i in range(16)]
        contents = assistant.build_contents(history, "new")
        self.assertEqual(len(contents), 11)
        self.assertEqual(contents[0]["role"], "user")
        self.assertEqual(contents[0]["parts"][0]["text"], "6")
        self.assertEqual(contents[-1]["parts"][0]["text"], "new")

    @patch("gemini_client.genai.Client")
    def test_streaming_no_retries_and_timeout(self, factory):
        client = factory.return_value.__enter__.return_value
        client.models.generate_content_stream.return_value = iter([chunk("A"), chunk("ignored", True), chunk("B")])
        with patch.dict(os.environ, {"GEMINI_MODEL": "gemini-3.1-flash-lite"}):
            self.assertEqual("".join(assistant.answer_stream("test-key", [], "질문")), "AB")
        client.models.generate_content_stream.assert_called_once()
        options = factory.call_args.kwargs["http_options"]
        self.assertEqual(options.timeout, 60000)
        self.assertEqual(options.retry_options.attempts, 1)
        self.assertFalse(factory.call_args.kwargs["vertexai"])

    @patch("gemini_client.genai.Client")
    def test_model_configuration_and_validation(self, factory):
        factory.return_value.__enter__.return_value.models.get.return_value = SimpleNamespace(supported_actions=["generateContent"])
        with patch.dict(os.environ, {"GEMINI_MODEL": "gemini-custom"}):
            gemini.validate_key("test-key")
        factory.return_value.__enter__.return_value.models.get.assert_called_once_with(model="gemini-custom")

    def test_auth_quota_model_and_network_errors(self):
        cases = [
            (errors.ClientError(400, {"error": {"message": "bad", "details": [{"reason": "API_KEY_INVALID"}]}}), "authentication"),
            (errors.ClientError(429, {"error": {"message": "quota"}}), "quota"),
            (errors.ClientError(404, {"error": {"message": "model"}}), "model"),
            (httpx.ConnectError("network"), "network"),
            (httpx.ReadTimeout("timeout"), "network"),
        ]
        for error, category in cases:
            with self.subTest(category=category):
                self.assertEqual(gemini._convert_error(error).category, category)
        with self.assertRaises(gemini.GeminiError) as exc:
            gemini._client("")
        self.assertEqual(exc.exception.category, "authentication")

    @patch("gemini_client.genai.Client")
    def test_error_during_stream_is_sanitized_and_not_retried(self, factory):
        client = factory.return_value.__enter__.return_value
        def interrupted():
            yield chunk("partial")
            raise httpx.ReadTimeout("sensitive detail")
        client.models.generate_content_stream.return_value = interrupted()
        stream = gemini.stream_response("test-key", "model", [], "instruction")
        self.assertEqual(next(stream), "partial")
        with self.assertRaises(gemini.GeminiError) as exc:
            next(stream)
        self.assertEqual(exc.exception.category, "network")
        self.assertNotIn("sensitive detail", str(exc.exception))
        client.models.generate_content_stream.assert_called_once()


class ChatUITests(unittest.TestCase):
    def test_session_chat_stream_clear_and_news(self):
        collector = NewsCollector()
        collector.refreshing = False
        with patch.dict(os.environ, {"GEMINI_API_KEY": ""}), patch("news_service.get_collector", return_value=collector):
            app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=20).run()
            next(b for b in app.button if b.label == "비서와 대화").click().run()
            self.assertFalse(app.exception)
            self.assertTrue(app.chat_input[0].disabled)
            self.assertTrue(any("API 키가 없습니다" in w.value for w in app.warning))
            with patch("ui.chat.validate_key"):
                app.text_input[0].input("test-key")
                next(b for b in app.button if b.label == "키 확인 및 연결").click().run()
            self.assertFalse(app.chat_input[0].disabled)
            with patch("ui.chat.answer_stream", return_value=iter(["첫 ", "응답"])) as call:
                app.chat_input[0].set_value("첫 질문").run()
                self.assertEqual(call.call_count, 1)
                app.run()
                self.assertEqual(call.call_count, 1)
            self.assertFalse(app.exception)
            self.assertEqual(len(app.session_state["chat_messages"]), 2)
            self.assertEqual(app.session_state["chat_messages"][1]["content"], "첫 응답")
            next(b for b in app.button if b.label == "대화 내용 지우기").click().run()
            self.assertEqual(app.session_state["chat_messages"], [])
            next(b for b in app.button if b.label == "오늘 뉴스 확인").click().run()
            self.assertFalse(app.exception)
            self.assertEqual(len(app.tabs), 4)

    def test_environment_key_and_stream_failure_preserve_history(self):
        collector = NewsCollector()
        collector.refreshing = False
        with patch.dict(os.environ, {"GEMINI_API_KEY": "env-test-key"}), patch("news_service.get_collector", return_value=collector):
            app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=20).run()
            next(b for b in app.button if b.label == "비서와 대화").click().run()
            self.assertFalse(app.chat_input[0].disabled)
            def interrupted(*args):
                yield "부분 응답"
                raise gemini.GeminiError("한도 초과", category="quota")
            with patch("ui.chat.answer_stream", side_effect=interrupted):
                app.chat_input[0].set_value("질문").run()
            self.assertFalse(app.exception)
            self.assertTrue(any("한도 초과" in error.value for error in app.error))
            self.assertEqual(app.session_state["chat_messages"], [])
            self.assertFalse(app.session_state["chat_inflight"])


if __name__ == "__main__":
    unittest.main()
