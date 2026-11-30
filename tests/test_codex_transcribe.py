import base64
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Linux"))

import cloud_transcribe


def load_codex():
    spec = importlib.util.spec_from_file_location("codex_transcribe", ROOT / "Linux/codex_transcribe.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def auth(token="test-secret"):
    return json.dumps({"auth_mode": "chatgpt", "tokens": {"access_token": token, "account_id": "test-account"}})


class CodexTranscriptionTests(unittest.TestCase):
    def setUp(self):
        with patch.dict(os.environ, WHISPERTYPE_LANGUAGE="en"):
            self.codex = load_codex()

    def test_reads_saved_sign_in_and_honors_codex_home(self):
        with patch.dict(os.environ, CODEX_HOME="/tmp/whispertype-auth-test"), \
                patch.object(Path, "read_text", autospec=True, return_value=auth()) as read:
            headers = self.codex.headers()
        self.assertEqual(headers["Authorization"], "Bearer test-secret")
        self.assertEqual(headers["chatgpt-account-id"], "test-account")
        read.assert_called_once_with(Path("/tmp/whispertype-auth-test/auth.json"), encoding="utf-8")

    def test_api_key_codex_home_falls_back_to_elpis_chatgpt_sign_in(self):
        with tempfile.TemporaryDirectory() as home:
            home_path = Path(home)
            codex_home = home_path / ".codex"
            elpis_home = home_path / ".elpis-next"
            codex_home.mkdir()
            elpis_home.mkdir()
            (codex_home / "auth.json").write_text('{"auth_mode":"apikey"}', encoding="utf-8")
            (elpis_home / "auth.json").write_text(auth(), encoding="utf-8")
            with patch.dict(os.environ, CODEX_HOME=""), \
                    patch.object(Path, "home", return_value=home_path):
                headers = self.codex.headers()
        self.assertEqual(headers["chatgpt-account-id"], "test-account")

    def test_explicit_codex_home_does_not_silently_use_another_sign_in(self):
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as explicit:
            home_path = Path(home)
            elpis_home = home_path / ".elpis-next"
            elpis_home.mkdir()
            (elpis_home / "auth.json").write_text(auth(), encoding="utf-8")
            with patch.dict(os.environ, CODEX_HOME=explicit), \
                    patch.object(Path, "home", return_value=home_path):
                with self.assertRaisesRegex(RuntimeError, "codex login"):
                    self.codex.headers()

    def test_missing_malformed_or_api_key_auth_requires_sign_in(self):
        for value in [None, "invalid", "[]", "{}", '{"tokens": []}',
                      '{"auth_mode":"apikey","OPENAI_API_KEY":"test-secret"}',
                      '{"tokens":{"access_token":"test-secret"}}']:
            with self.subTest(value=value), \
                    patch.object(Path, "read_text", **({"side_effect": FileNotFoundError} if value is None else {"return_value": value})):
                with self.assertRaisesRegex(RuntimeError, "codex login") as error:
                    self.codex.headers()
                self.assertNotIn("test-secret", str(error.exception))

    def test_expired_sign_in_is_detected_before_upload(self):
        payload = base64.urlsafe_b64encode(json.dumps({"exp": time.time() - 10}).encode()).decode().rstrip("=")
        with patch.object(Path, "read_text", return_value=auth("header." + payload + ".signature")), \
                patch.object(self.codex.SESSION, "post") as post:
            with self.assertRaisesRegex(RuntimeError, "expired.*codex login"):
                self.codex.transcribe("clip.wav")
        post.assert_not_called()

    def test_transcribes_english_using_multipart_and_never_follows_redirects(self):
        response = Mock(status_code=200, json=Mock(return_value={"text": " Hello, world. "}))
        with patch.object(Path, "read_text", return_value=auth()), \
                patch.object(self.codex, "encode_audio", return_value=(b"audio", "flac")), \
                patch.object(self.codex.SESSION, "post", return_value=response) as post:
            self.assertEqual(self.codex.transcribe("clip.wav"), "Hello, world.")
        self.assertEqual(post.call_args.args, ("https://chatgpt.com/backend-api/transcribe",))
        request = post.call_args.kwargs
        self.assertEqual(request["data"], {"model": "gpt-transcribe", "language": "en"})
        self.assertEqual(request["files"]["file"], ("clip.flac", b"audio", "audio/flac"))
        self.assertFalse(request["allow_redirects"])
        self.assertEqual(request["timeout"], (10, 60))

    def test_farsi_requests_persian_and_preserves_persian_text(self):
        text = "سلام، این یک آزمایش فارسی است. Codex"
        response = Mock(status_code=200, json=Mock(return_value={"text": f" {text} "}))
        with patch.dict(os.environ, WHISPERTYPE_LANGUAGE="fa"):
            codex = load_codex()
        with patch.object(Path, "read_text", return_value=auth()), \
                patch.object(codex, "encode_audio", return_value=(b"audio", "flac")), \
                patch.object(codex.SESSION, "post", return_value=response) as post:
            self.assertEqual(codex.transcribe("clip.wav"), text)
        self.assertEqual(post.call_args.kwargs["data"], {"model": "gpt-transcribe", "language": "fa"})

    def test_each_request_reads_current_credentials(self):
        response = Mock(status_code=200, json=Mock(return_value={"text": "hello"}))
        with patch.object(Path, "read_text", side_effect=[auth("first"), auth("second")]), \
                patch.object(self.codex, "encode_audio", return_value=(b"audio", "wav")), \
                patch.object(self.codex.SESSION, "post", return_value=response) as post:
            self.codex.transcribe("clip.wav")
            self.codex.transcribe("clip.wav")
        self.assertEqual([call.kwargs["headers"]["Authorization"] for call in post.call_args_list],
                         ["Bearer first", "Bearer second"])

    def test_http_failures_do_not_expose_response_secrets(self):
        for status in (302, 401, 403, 429, 500):
            response = Mock(status_code=status, text="test-secret", json=Mock(return_value={"error": "test-secret"}))
            with self.subTest(status=status), \
                    patch.object(Path, "read_text", return_value=auth()), \
                    patch.object(self.codex, "encode_audio", return_value=(b"audio", "wav")), \
                    patch.object(self.codex.SESSION, "post", return_value=response):
                with self.assertRaises(RuntimeError) as error:
                    self.codex.transcribe("clip.wav")
                self.assertIn(str(status), str(error.exception))
                self.assertNotIn("test-secret", str(error.exception))

    def test_network_failures_do_not_expose_headers(self):
        with patch.object(Path, "read_text", return_value=auth()), \
                patch.object(self.codex, "encode_audio", return_value=(b"audio", "wav")), \
                patch.object(self.codex.SESSION, "post", side_effect=self.codex.requests.Timeout("test-secret")):
            with self.assertRaisesRegex(RuntimeError, "connection|timed out") as error:
                self.codex.transcribe("clip.wav")
            self.assertNotIn("test-secret", str(error.exception))

    def test_invalid_transcripts_fail_instead_of_becoming_pasted_text(self):
        for payload in ({}, [], {"text": None}, {"text": 123}, {"text": " "}):
            with self.subTest(payload=payload), \
                    patch.object(Path, "read_text", return_value=auth()), \
                    patch.object(self.codex, "encode_audio", return_value=(b"audio", "wav")), \
                    patch.object(self.codex.SESSION, "post", return_value=Mock(status_code=200, json=Mock(return_value=payload))):
                with self.assertRaisesRegex(RuntimeError, "transcript"):
                    self.codex.transcribe("clip.wav")

    def test_file_cli_uses_selected_provider_and_preserves_model_metadata(self):
        provider = Mock(MODEL="gpt-transcribe", transcribe=Mock(return_value="Hello."))
        with patch("sys.stdout", new_callable=io.StringIO) as output:
            self.assertEqual(cloud_transcribe.main("clip.wav", transcriber=provider), 0)
        self.assertEqual(json.loads(output.getvalue())["model"], "gpt-transcribe")
        provider.transcribe.assert_called_once_with("clip.wav")

    def test_openrouter_never_uploads_without_an_explicit_model(self):
        with patch.object(cloud_transcribe, "MODEL", ""), patch.object(cloud_transcribe.SESSION, "post") as post:
            with self.assertRaisesRegex(RuntimeError, "Select a model"):
                cloud_transcribe.transcribe("clip.wav")
        post.assert_not_called()


if __name__ == "__main__":
    unittest.main()
