#!/usr/bin/env python3
"""Compare local Whisper Medium and Parakeet on the bundled speech fixture."""
import os
import subprocess
import sys
import time

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURE = os.path.join(BASE_DIR, "parakeet.cpp", "tests", "fixtures", "speech.wav")


def timed(name, command, env):
    print(f"[{name}] {' '.join(command[:2])} ...")
    started = time.perf_counter()
    result = subprocess.run(command, capture_output=True, text=True, env=env)
    seconds = time.perf_counter() - started
    if result.returncode != 0:
        print(result.stderr.strip())
        raise SystemExit(f"{name} failed with exit {result.returncode}")
    transcript = " ".join(result.stdout.split())
    return seconds, transcript


def main():
    if not os.path.exists(FIXTURE):
        raise SystemExit(f"missing speech fixture: {FIXTURE}")

    whisper_exe = os.path.join(BASE_DIR, "whisper.cpp", "build-whispertype", "bin", "whisper-cli")
    if not os.path.exists(whisper_exe):
        whisper_exe = os.path.join(BASE_DIR, "whisper.cpp", "build", "bin", "whisper-cli")
    whisper_model = os.path.join(BASE_DIR, "whisper.cpp", "models", "ggml-medium.en.bin")

    parakeet_exe = os.path.join(BASE_DIR, "parakeet.cpp", "build", "bin", "parakeet-cli")
    if not os.path.exists(parakeet_exe):
        parakeet_exe = os.path.join(BASE_DIR, "parakeet.cpp", "build", "examples", "cli", "parakeet-cli")
    parakeet_model = os.path.join(BASE_DIR, "parakeet.cpp", "models", "tdt-0.6b-v2-f16.gguf")

    env = os.environ.copy()
    env["CUDA_VISIBLE_DEVICES"] = "0"
    whisper_env = env.copy()
    whisper_lib = os.path.dirname(whisper_exe)
    whisper_env["LD_LIBRARY_PATH"] = whisper_lib + ":" + whisper_env.get("LD_LIBRARY_PATH", "")

    parakeet_env = env.copy()
    parakeet_env["PARAKEET_DEVICE"] = "CUDA0"
    ggml = os.path.join(BASE_DIR, "parakeet.cpp", "build", "third_party", "ggml", "src")
    cuda = os.path.join(ggml, "ggml-cuda")
    parakeet_env["LD_LIBRARY_PATH"] = ggml + ":" + cuda + ":" + parakeet_env.get("LD_LIBRARY_PATH", "")

    print("=== WhisperType GPU benchmark: bundled 7-second speech fixture ===")
    whisper_seconds, whisper_text = timed(
        "whisper", [whisper_exe, "-m", whisper_model, "-f", FIXTURE, "-nt", "-l", "en"], whisper_env)
    parakeet_seconds, parakeet_text = timed(
        "parakeet", [parakeet_exe, "transcribe", "--model", parakeet_model, "--input", FIXTURE], parakeet_env)

    print("\n" + "=" * 45)
    print(f"Whisper Medium (GPU) : {whisper_seconds:.2f} s")
    print(f"Parakeet 0.6B (GPU)  : {parakeet_seconds:.2f} s")
    print(f"Speedup ratio        : {whisper_seconds / max(parakeet_seconds, 0.01):.2f}x")
    print("=" * 45)
    print("\nWhisper transcript:")
    print(whisper_text)
    print("\nParakeet transcript:")
    print(parakeet_text)


if __name__ == "__main__":
    sys.exit(main())
