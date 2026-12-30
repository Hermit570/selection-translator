import io
import json
import os
import unittest
import urllib.error
import urllib.parse
from types import SimpleNamespace as NS
from unittest import mock

import anthropic
import httpx2

from selection_translator.config import Settings
from selection_translator.engines import ClaudeEngine, GoogleEngine, TranslationError, make_engine

MULTI = "First paragraph.\n\n- one\n- two\n\nLast paragraph."


class FakeGoogle:
    def __init__(self, reply=None):
        self.urls, self.reply = [], reply

    def __call__(self, request, timeout):
        self.urls.append(request.full_url)
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(request.full_url).query)["q"][0]
        body = self.reply if self.reply is not None else json.dumps([[q.upper(), "en"]])
        return io.BytesIO(body.encode())


class Google(unittest.TestCase):
    def test_whole_multiline_text_in_one_request(self):
        web = FakeGoogle()
        self.assertEqual(GoogleEngine(web).translate(MULTI, "zh-TW"), MULTI.upper())
        self.assertEqual(len(web.urls), 1)
        self.assertIn("tl=zh-TW", web.urls[0])
        self.assertIn("sl=auto", web.urls[0])

    def test_long_text_is_split_and_complete(self):
        for text in ("Sentence with words. " * 900, "這是很長的中文內容。\n" * 400):
            web = FakeGoogle()
            self.assertEqual(GoogleEngine(web).translate(text, "en"), text.upper())
            self.assertGreater(len(web.urls), 1)
            self.assertLess(max(map(len, web.urls)), 5200)

    def failure(self, opener):
        with self.assertRaises(TranslationError) as c:
            GoogleEngine(opener).translate("private words", "zh-TW")
        self.assertNotIn("private", str(c.exception))
        return str(c.exception)

    def test_errors_are_readable(self):
        self.assertIn("429", self.failure(mock.Mock(side_effect=urllib.error.HTTPError("u", 429, "", None, None))))
        self.assertIn("500", self.failure(mock.Mock(side_effect=urllib.error.HTTPError("u", 500, "", None, None))))
        self.assertIn("網路", self.failure(mock.Mock(side_effect=urllib.error.URLError("dns"))))
        self.assertIn("網路", self.failure(mock.Mock(side_effect=TimeoutError())))
        for reply in ("<html>", "[]", "{}", "null", "[[null]]", '[["",1]]'):
            self.assertIn("格式", self.failure(FakeGoogle(reply)))


def reply(text="譯文", stop="end_turn"):
    return NS(stop_reason=stop, content=[NS(type="thinking"), NS(type="text", text=text)])


def client(**kw):
    c = mock.Mock()
    c.beta.messages.create = mock.Mock(**kw)
    c.messages.create = mock.Mock(**kw)
    return c


class Claude(unittest.TestCase):
    def test_request(self):
        c = client(return_value=reply())
        self.assertEqual(ClaudeEngine(client=c).translate(MULTI, "zh-TW"), "譯文")
        sent = c.beta.messages.create.call_args.kwargs
        self.assertEqual(sent["model"], "claude-opus-5-6")
        self.assertIn(MULTI, sent["messages"][0]["content"])
        self.assertIn("Traditional Chinese", sent["system"])

    def test_real_sdk_accepts_the_request(self):
        """The real SDK, with only the HTTP transport replaced."""
        seen = []

        def handler(request):
            seen.append(json.loads(request.content))
            return httpx2.Response(200, json={
                "id": "msg_1", "type": "message", "role": "assistant", "model": seen[-1]["model"],
                "content": [{"type": "text", "text": "好"}], "stop_reason": "end_turn",
                "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1}})
        sdk = anthropic.Anthropic(api_key="test", http_client=anthropic.DefaultHttpxClient(
            transport=httpx2.MockTransport(handler)))
        for model in ("claude-opus-5-6", "claude-haiku-5-5"):
            self.assertEqual(ClaudeEngine(model, sdk).translate("hi", "zh-TW"), "好")
        self.assertEqual(seen[0]["fallbacks"], "default")
        self.assertNotIn("fallbacks", seen[1])
        self.assertEqual(seen[1]["model"], "claude-haiku-5-5")

    def test_long_text(self):
        c = client(side_effect=lambda **k: reply(k["messages"][0]["content"][14:-15].strip().upper()))
        text = "\n\n".join(f"Paragraph number {i}." for i in range(900))
        self.assertEqual(ClaudeEngine(client=c).translate(text, "en"), text.upper())
        self.assertGreater(c.beta.messages.create.call_count, 1)

    def test_no_key(self):
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": ""}):
            with self.assertRaisesRegex(TranslationError, "ANTHROPIC_API_KEY.*Google"):
                ClaudeEngine().translate("hi", "zh-TW")

    def test_refusal_and_truncation_are_errors(self):
        for stop, word in (("refusal", "拒絕"), ("max_tokens", "截斷")):
            with self.assertRaisesRegex(TranslationError, word):
                ClaudeEngine(client=client(return_value=reply("part", stop))).translate("hi", "zh-TW")

    def test_api_errors(self):
        request = httpx2.Request("POST", "https://example.invalid")
        for cls, code, word in ((anthropic.AuthenticationError, 401, "金鑰"),
                                (anthropic.NotFoundError, 404, "模型"),
                                (anthropic.RateLimitError, 429, "上限"),
                                (anthropic.BadRequestError, 400, "400"),
                                (anthropic.InternalServerError, 500, "500")):
            error = cls("x", response=httpx2.Response(code, request=request), body=None)
            with self.assertRaisesRegex(TranslationError, word):
                ClaudeEngine(client=client(side_effect=error)).translate("hi", "zh-TW")
        with self.assertRaisesRegex(TranslationError, "網路"):
            ClaudeEngine(client=client(side_effect=anthropic.APITimeoutError(request))).translate("hi", "zh-TW")


class Selection(unittest.TestCase):
    def test_make_engine(self):
        self.assertIsInstance(make_engine(Settings()), GoogleEngine)
        engine = make_engine(Settings(engine="claude", claude_model="claude-haiku-5-5"))
        self.assertIsInstance(engine, ClaudeEngine)
        self.assertEqual(engine._model, "claude-haiku-5-5")
