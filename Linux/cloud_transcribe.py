#!/usr/bin/env python3
"""OpenRouter speech-to-text, shared by the dictation engine and `whispertype transcribe FILE`."""

import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import requests

OPENROUTER_API = "https://openrouter.ai/api/v1"
MODEL = os.environ.get("WHISPERTYPE_CLOUD_MODEL", "")
LANGUAGE = "en"
SESSION = requests.Session()


def openrouter_key():
    """Return the approved company key, or rag's shared OpenRouter key.

    OPENROUTER_API_KEY is deliberately not a fallback: it is Masih's personal
    key in some shells, while WhisperType is approved for rag's key only.
    """
    company = os.environ.get("OPENROUTER_API_KEY_COMPANY", "").strip()
    if company:
        return company
    try:
        config = json.loads((Path.home() / ".config" / "rag" / "config.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    key = config.get("embed_api_key") if isinstance(config, dict) else None
    return key.strip() if isinstance(key, str) else ""


def headers():
    key = openrouter_key()
    if not key:
        raise RuntimeError("OpenRouter is unavailable: configure rag's embed_api_key or OPENROUTER_API_KEY_COMPANY.")
    # Reused proxy tunnels intermittently stalled and failed with TLS errors.
    return {"Authorization": f"Bearer {key}",
            "Connection": "close"}


def warm():
    """Preflight the proxy and service without retaining a tunnel for transcription."""
    try:
        SESSION.get(f"{OPENROUTER_API}/key", headers=headers(), timeout=10)
    except Exception:
        pass


def encode_audio(path):
    """FLAC is smaller than WAV, so it uploads faster; use the original file without ffmpeg."""
    fd, flac_path = tempfile.mkstemp(prefix="whispertype-", suffix=".flac")
    os.close(fd)
    try:
        subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-i", path, "-ac", "1", "-ar", "16000",
             "-compression_level", "0", flac_path],
            capture_output=True, check=True,
        )
        with open(flac_path, "rb") as f:
            return f.read(), "flac"
    except (OSError, subprocess.CalledProcessError):
        with open(path, "rb") as f:
            return f.read(), os.path.splitext(path)[1].lstrip(".").lower() or "wav"
    finally:
        if os.path.exists(flac_path):
            os.remove(flac_path)


def transcribe(path, model=None):
    """Return the transcription text; raise on any request failure."""
    chosen_model = model or MODEL
    if not chosen_model:
        raise RuntimeError("Select a model with whispertype models, or set WHISPERTYPE_CLOUD_MODEL for OpenRouter. Whisper Medium is local only in this setup.")
    audio, audio_format = encode_audio(path)
    response = SESSION.post(
        f"{OPENROUTER_API}/audio/transcriptions",
        headers=headers(),
        json={"model": chosen_model, "language": LANGUAGE,
              "input_audio": {"data": base64.b64encode(audio).decode(), "format": audio_format}},
        timeout=60,
    )
    response.raise_for_status()
    return response.json().get("text", "").strip()


def main(source, transcriber=None):
    """Transcribe a file, or with "-" read audio from stdin after warming the connection."""
    transcribe_audio = transcriber.transcribe if transcriber else transcribe
    warm_connection = transcriber.warm if transcriber else warm
    model = transcriber.MODEL if transcriber else MODEL
    if source == "-":
        warm_connection()  # runs while the caller is still recording
        path = os.path.join(tempfile.mkdtemp(prefix="whispertype-"), "clip")
        with open(path, "wb") as f:
            f.write(sys.stdin.buffer.read())
    else:
        path = source
    started = time.time()  # speech end: the audio is complete
    try:
        text = transcribe_audio(path)
    except Exception as error:
        print(json.dumps({"error": str(error), "model": model}))
        return 1
    finally:
        if source == "-":
            shutil.rmtree(os.path.dirname(path), ignore_errors=True)
    print(json.dumps({"text": text, "seconds": round(time.time() - started, 3), "model": model}))
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: cloud_transcribe.py AUDIO_FILE|-")
    sys.exit(main(sys.argv[1]))
