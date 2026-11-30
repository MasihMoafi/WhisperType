#!/usr/bin/env python3
"""ChatGPT dictation using the saved Codex sign-in, as used by Cloudroom."""

import base64
import json
import os
from pathlib import Path
import sys
import time

import requests

from cloud_transcribe import encode_audio, main

API = "https://chatgpt.com/backend-api/transcribe"
MODEL = "gpt-transcribe"
LANGUAGE = os.environ.get("WHISPERTYPE_LANGUAGE") or "en"
SESSION = requests.Session()


def auth_paths():
    """Return sign-in files in priority order, with Elpis as the shared ChatGPT sign-in."""
    configured = os.environ.get("CODEX_HOME")
    if configured:
        return [Path(configured) / "auth.json"]
    return [Path.home() / ".codex" / "auth.json",
            Path.home() / ".elpis-next" / "auth.json"]


def headers():
    expired = False
    for auth_path in auth_paths():
        try:
            auth = json.loads(auth_path.read_text(encoding="utf-8"))
            if not isinstance(auth, dict) or auth.get("auth_mode") not in (None, "chatgpt"):
                raise ValueError
            tokens = auth.get("tokens")
            if not isinstance(tokens, dict):
                raise ValueError
            token, account = tokens.get("access_token"), tokens.get("account_id")
            if not all(isinstance(value, str) and value.strip() for value in (token, account)):
                raise ValueError
        except (OSError, ValueError):
            continue

        try:
            payload = token.split(".")[1]
            claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
            expires = claims.get("exp") if isinstance(claims, dict) else None
        except (IndexError, ValueError, UnicodeDecodeError):
            expires = None
        if isinstance(expires, (int, float)) and expires <= time.time():
            expired = True
            continue

        return {"Authorization": f"Bearer {token}", "chatgpt-account-id": account,
                "originator": "whispertype", "User-Agent": "whispertype"}

    if expired:
        raise RuntimeError("Codex sign-in expired. Run codex login or sign in to Elpis again.")
    raise RuntimeError("Codex ChatGPT sign-in is unavailable. Run codex login or sign in to Elpis.")


def warm():
    try:
        SESSION.head(API, headers=headers(), timeout=(5, 5), allow_redirects=False)
    except (requests.RequestException, RuntimeError):
        pass


def transcribe(path):
    auth_headers = headers()
    audio, audio_format = encode_audio(path)
    try:
        response = SESSION.post(
            API, headers=auth_headers,
            files={"file": (f"clip.{audio_format}", audio, f"audio/{audio_format}")},
            data={"model": MODEL, "language": LANGUAGE},
            timeout=(10, 60), allow_redirects=False,
        )
    except requests.RequestException:
        raise RuntimeError("Codex transcription connection failed or timed out.") from None
    if response.status_code != 200:
        advice = " Run codex login." if response.status_code == 401 else ""
        raise RuntimeError(f"Codex transcription failed (HTTP {response.status_code}).{advice}")
    try:
        payload = response.json()
        text = payload.get("text") if isinstance(payload, dict) else None
    except ValueError:
        text = None
    if not isinstance(text, str) or not text.strip():
        raise RuntimeError("Codex returned no usable transcript.")
    return text.strip()


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: codex_transcribe.py AUDIO_FILE|-")
    sys.exit(main(sys.argv[1], transcriber=sys.modules[__name__]))
