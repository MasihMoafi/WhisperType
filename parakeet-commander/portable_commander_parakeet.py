#!/usr/bin/env python3
"""WhisperType — parakeet.cpp backend (CUDA-only, no LLM).

Hotkeys: F8 / F9 / Right Ctrl — toggle recording.
Transcribed text is pasted directly at the cursor, no refinement step.

Setup: bash parakeet-commander/setup.sh  (from repo root)
"""

import os
import re
import subprocess
import sys
import threading
import wave

import pyperclip
import sounddevice as sd
from pynput import keyboard

# ── PATHS ─────────────────────────────────────────────────────────────────────
SCRIPT_DIR   = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT    = os.path.dirname(SCRIPT_DIR)
PARAKEET_DIR = os.path.join(REPO_ROOT, "parakeet.cpp")
sys.path.insert(0, os.path.join(REPO_ROOT, "Linux"))
from desktop_input import (
    StreamingWavWriter,
    listen_for_hotkeys,
    new_recording_path,
    open_audio_input,
    recordings_directory,
    send_wayland_paste,
    write_engine_state,
)

_CLI_A = os.path.join(PARAKEET_DIR, "build", "bin", "parakeet-cli")
_CLI_B = os.path.join(PARAKEET_DIR, "build", "examples", "cli", "parakeet-cli")
PARAKEET_EXECUTABLE = _CLI_A if os.path.exists(_CLI_A) else _CLI_B
PARAKEET_MODEL_PATH = os.path.join(PARAKEET_DIR, "models", "tdt-0.6b-v2-f16.gguf")

WHISPER_CPP_DIR = os.path.join(REPO_ROOT, "whisper.cpp")
_WHISPER_BUILD_A = os.path.join(WHISPER_CPP_DIR, "build-whispertype", "bin", "whisper-cli")
_WHISPER_BUILD_B = os.path.join(WHISPER_CPP_DIR, "build", "bin", "whisper-cli")
WHISPER_EXECUTABLE = _WHISPER_BUILD_A if os.path.exists(_WHISPER_BUILD_A) else _WHISPER_BUILD_B
WHISPER_MODEL_PATH = os.path.join(WHISPER_CPP_DIR, "models", "ggml-medium.en.bin")

# Library paths for CUDA / GGML
_LIB_A = os.path.join(PARAKEET_DIR, "build", "third_party", "ggml", "src")
_LIB_B = os.path.join(PARAKEET_DIR, "build", "third_party", "ggml", "src", "ggml-cuda")
for _lp in [_LIB_A, _LIB_B]:
    if os.path.exists(_lp) and _lp not in os.environ.get("LD_LIBRARY_PATH", ""):
        os.environ["LD_LIBRARY_PATH"] = _lp + ":" + os.environ.get("LD_LIBRARY_PATH", "")

HOTKEYS    = [keyboard.Key.f8, keyboard.Key.f9, keyboard.Key.ctrl_r]
SAMPLERATE = 16000

# ── HELPERS ───────────────────────────────────────────────────────────────────

def verify_setup() -> bool:
    ok = True
    if not subprocess.run(["nvidia-smi"], capture_output=True).returncode == 0:
        print("ERROR: No NVIDIA GPU detected. This script is CUDA-only.")
        ok = False
    if not os.path.exists(PARAKEET_EXECUTABLE):
        print(f"ERROR: parakeet-cli not found: {PARAKEET_EXECUTABLE}")
        print("       Run: bash parakeet-commander/setup.sh")
        ok = False
    if not os.path.exists(PARAKEET_MODEL_PATH):
        print(f"ERROR: Model not found: {PARAKEET_MODEL_PATH}")
        print("       Run: bash parakeet-commander/setup.sh")
        ok = False
    return ok


# Common spoken filler words / vocal hesitations (case-insensitive)
FILLER_WORDS_RE = re.compile(
    r"\b(um+s?|uh+s?|ah+s?|er+s?|hm+s?|hmm+s?|mhm+s?)\b",
    re.IGNORECASE,
)

def strip_filler_words(text: str) -> str:
    cleaned = FILLER_WORDS_RE.sub("", text)
    return re.sub(r"\s+", " ", cleaned).strip()

# Commonly mistranscribed words -> intended word (case-insensitive)
WORD_REPLACEMENTS = {}

def apply_word_replacements(text: str) -> str:
    for misheard, correct in WORD_REPLACEMENTS.items():
        pattern = re.compile(rf"\b{re.escape(misheard)}\b", re.IGNORECASE)
        text = pattern.sub(correct, text)
    return text

_TIMESTAMP_RE = re.compile(r"\[\d{2}:\d{2}:\d{2}[.,]\d{3}\s*-->\s*\d{2}:\d{2}:\d{2}[.,]\d{3}\]")

def _clean(raw: str) -> str:
    """Strip ggml log noise, timestamp prefixes, and spoken filler words."""
    lines = []
    for line in raw.splitlines():
        line_str = line.strip()
        if any(line_str.startswith(p) for p in ["ggml_", "[parakeet]", "pk::", "system_info:"]):
            continue
        if "CUDA graph warmup" in line_str or "VRAM:" in line_str:
            continue
        cleaned_line = _TIMESTAMP_RE.sub("", line_str).strip()
        if cleaned_line:
            lines.append(cleaned_line)
    cleaned_text = " ".join(lines).strip()
    cleaned_text = strip_filler_words(cleaned_text)
    return apply_word_replacements(cleaned_text)


def _get_active_wm_classes():
    try:
        win_id = subprocess.check_output(
            ["xprop", "-root", "_NET_ACTIVE_WINDOW"], text=True
        ).strip().split()[-1]
        if win_id == "0x0":
            return []
        line = subprocess.check_output(["xprop", "-id", win_id, "WM_CLASS"], text=True)
        return [c.strip().strip('"').lower() for c in line.split("=", 1)[1].split(",")]
    except Exception:
        return []

_TERMINALS = {
    "gnome-terminal", "org.gnome.terminal", "gnome-terminal-server",
    "alacritty", "kitty", "konsole", "yakuake", "terminator",
    "xfce4-terminal", "mate-terminal", "tilix", "guake",
    "wezterm", "foot", "xterm", "urxvt", "st",
}

def _terminal_focused() -> bool:
    if os.environ.get("XDG_SESSION_TYPE", "").lower() != "x11":
        return False
    return any(c in _TERMINALS for c in _get_active_wm_classes())


def send_paste(ctrl: keyboard.Controller = None):
    import time
    time.sleep(0.05)
    mode = os.environ.get("VC_PASTE_MODE", "auto").strip().lower()
    if mode not in {"auto", "ctrl_v", "ctrl_shift_v"}:
        mode = "auto"
    use_shift = (
        mode == "ctrl_shift_v"
        or (mode == "auto" and sys.platform.startswith("linux") and _terminal_focused())
    )

    if os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland":
        return send_wayland_paste(use_shift)

    # 1. Try kernel-level uinput injection via evdev (works on Wayland and X11)
    try:
        from evdev import UInput, ecodes
        cap = {ecodes.EV_KEY: [ecodes.KEY_LEFTCTRL, ecodes.KEY_LEFTSHIFT, ecodes.KEY_V]}
        with UInput(cap, name="whispertype-virtual-keyboard") as ui:
            ui.write(ecodes.EV_KEY, ecodes.KEY_LEFTCTRL, 1)
            if use_shift:
                ui.write(ecodes.EV_KEY, ecodes.KEY_LEFTSHIFT, 1)
            ui.syn()
            time.sleep(0.01)

            ui.write(ecodes.EV_KEY, ecodes.KEY_V, 1)
            ui.syn()
            time.sleep(0.01)
            ui.write(ecodes.EV_KEY, ecodes.KEY_V, 0)
            ui.syn()
            time.sleep(0.01)

            if use_shift:
                ui.write(ecodes.EV_KEY, ecodes.KEY_LEFTSHIFT, 0)
            ui.write(ecodes.EV_KEY, ecodes.KEY_LEFTCTRL, 0)
            ui.syn()
            return
    except Exception:
        pass

    # 2. Try ydotool if installed
    try:
        env = os.environ.copy()
        uid = os.getuid()
        for sock in [f"/run/user/{uid}/ydotoold.socket", "/tmp/.ydotool_socket"]:
            if os.path.exists(sock):
                env["YDOTOOL_SOCKET"] = sock
                break
        keys = ["29:1", "42:1", "47:1", "47:0", "42:0", "29:0"] if use_shift else ["29:1", "47:1", "47:0", "29:0"]
        if subprocess.run(["ydotool", "key"] + keys, capture_output=True, env=env).returncode == 0:
            return
    except Exception:
        pass

    # 3. Fallback to pynput
    if ctrl is None:
        ctrl = keyboard.Controller()
    if use_shift:
        with ctrl.pressed(keyboard.Key.ctrl, keyboard.Key.shift):
            ctrl.press("v"); ctrl.release("v")
    else:
        with ctrl.pressed(keyboard.Key.ctrl):
            ctrl.press("v"); ctrl.release("v")



# ── TRANSCRIPTION WITH MEMORY FALLBACK ────────────────────────────────────────

def _run_parakeet(wav, env_extra=None, extra_args=None):
    env = os.environ.copy()
    env["CUDA_VISIBLE_DEVICES"] = "0"   # first GPU, mirrors whisper variant
    env["PARAKEET_DEVICE"] = "CUDA0"    # explicit CUDA selection
    if env_extra:
        env.update(env_extra)
    command = [PARAKEET_EXECUTABLE, "transcribe",
               "--model", PARAKEET_MODEL_PATH,
               "--input", wav]
    if extra_args:
        command.extend(extra_args)
    return subprocess.run(command, capture_output=True, text=True, env=env)


def _gpu_memory_failure(result):
    output = (result.stdout + "\n" + result.stderr).lower()
    return any(fragment in output for fragment in (
        "out of memory", "cudamalloc failed", "alloc_graph failed",
    ))


def _wav_seconds(wav):
    try:
        with wave.open(wav, "rb") as clip:
            rate = clip.getframerate()
            return clip.getnframes() / rate if rate else 0
    except (OSError, wave.Error):
        try:
            return max(0, os.path.getsize(wav) - 44) / (SAMPLERATE * 2)
        except OSError:
            return 0


def _full_attention_limit_seconds():
    try:
        return float(os.environ.get("WHISPERTYPE_PARAKEET_FULL_ATTENTION_SECONDS", "300"))
    except ValueError:
        return 300.0


def transcribe_parakeet(wav):
    """Transcribe on GPU, using bounded attention before long clips can OOM.

    CPU is deliberately not tried here: silently moving a GPU failure to a much
    slower path hides the problem from Masih. The caller must ask first.
    """
    bounded_gpu = ("GPU bounded attention", {"PARAKEET_ATT_CONTEXT": "128"}, [])
    attempts = [bounded_gpu] if _wav_seconds(wav) > _full_attention_limit_seconds() else [("GPU", {}, []), bounded_gpu]
    result = None
    for index, (label, env_extra, extra_args) in enumerate(attempts):
        if index:
            print(f"Retrying with {label}...")
        result = _run_parakeet(wav, env_extra, extra_args)
        if result.returncode == 0 or not _gpu_memory_failure(result):
            return result
    return result


def transcribe_parakeet_cpu(wav):
    """Transcribe with bounded CPU attention after explicit approval."""
    print("Transcribing with approved CPU bounded attention...")
    return _run_parakeet(
        wav,
        {"PARAKEET_DEVICE": "cpu", "PARAKEET_ATT_CONTEXT": "128"},
        ["--threads", "4"],
    )


def whisper_fallback_available():
    return os.path.exists(WHISPER_EXECUTABLE) and os.path.exists(WHISPER_MODEL_PATH)


def transcribe_whisper_fallback(wav):
    """Use local Whisper Medium on GPU as a smaller-memory CUDA fallback."""
    if not whisper_fallback_available():
        raise RuntimeError("local Whisper GPU fallback is unavailable")
    env = os.environ.copy()
    env["CUDA_VISIBLE_DEVICES"] = "0"
    result = subprocess.run(
        [WHISPER_EXECUTABLE, "-m", WHISPER_MODEL_PATH, "-f", wav, "-nt", "-l", "en"],
        capture_output=True, text=True, env=env,
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or f"whisper-cli exited {result.returncode}")
    text = result.stdout.strip()
    if not text:
        raise RuntimeError("local Whisper produced no transcript")
    return text, "Whisper Medium GPU fallback"


def transcribe_cloud_fallback(wav):
    """Try the approved cloud transcribers after explicit approval."""
    errors = []
    try:
        import codex_transcribe
        return codex_transcribe.transcribe(wav), "Codex"
    except Exception as error:
        errors.append(f"Codex: {error}")
    try:
        import cloud_transcribe
        if not cloud_transcribe.openrouter_key():
            raise RuntimeError("OpenRouter key unavailable")
        return (cloud_transcribe.transcribe(wav, model="nvidia/parakeet-tdt-0.6b-v3"),
                "OpenRouter Parakeet")
    except Exception as error:
        errors.append(f"OpenRouter: {error}")
    raise RuntimeError("; ".join(errors))


def choose_gpu_fallback():
    """Ask which fallback to use after a GPU memory failure.

    Automatic mode offers cloud because Masih approved those backends. The
    explicit local Parakeet profile offers only local CPU or keeping the file,
    so choosing a local engine never silently uploads speech.
    """
    configured = os.environ.get("WHISPERTYPE_GPU_FALLBACK", "").strip().lower()
    if configured in {"whisper", "cloud", "cpu", "none"}:
        return configured
    automatic = os.environ.get("WHISPERTYPE_AUTO", "").strip().lower() in {"1", "true", "yes"}
    entries = []
    if automatic and whisper_fallback_available():
        entries.extend(["TRUE", "whisper", "local Whisper GPU fallback"])
    if automatic:
        entries.extend(["FALSE", "cloud", "Codex/OpenRouter cloud fallback"])
    entries.extend([
        "FALSE" if automatic else "TRUE", "cpu", "local CPU fallback (much slower)",
        "FALSE", "none", "do not transcribe now; keep the recording",
    ])
    try:
        choice = subprocess.run(
            ["zenity", "--list", "--radiolist", "--modal",
             "--title", "WhisperType GPU memory failure",
             "--text", "GPU transcription ran out of memory. Choose how to handle this recording.",
             "--width", "560", "--height", "240", "--print-column", "2",
             "--column", "", "--column", "Fallback", "--column", "Meaning"] + entries,
            capture_output=True, text=True, timeout=120,
        )
    except (OSError, subprocess.TimeoutExpired):
        return "none"
    if choice.returncode != 0:
        return "none"
    selected = choice.stdout.strip().lower()
    return selected if selected in {"whisper", "cloud", "cpu", "none"} else "none"


# ── RECORDER ──────────────────────────────────────────────────────────────────

class Recorder:
    def __init__(self):
        self.recording = False
        self.lock = threading.Lock()
        self.writer = None
        self.wav_path = None
        self._thread = None

    def start(self):
        with self.lock:
            if self.recording:
                return
            wav = new_recording_path()
            try:
                writer = StreamingWavWriter(wav, SAMPLERATE)
            except OSError as error:
                print(f"Could not create the recording file: {error}")
                return
            print(">>> Recording... (F8/F9/Right Ctrl to stop)")
            self.recording = True
            self.writer = writer
            self.wav_path = wav
            record_thread = threading.Thread(target=self._record_loop, args=(writer,), daemon=True)
            self._thread = record_thread
            record_thread.start()

    def stop_and_process(self):
        with self.lock:
            if not self.recording:
                return
            print(">>> Stopped. Transcribing...")
            self.recording = False
            writer = self.writer
            wav = self.wav_path
            record_thread = self._thread
        threading.Thread(
            target=self._after_stop,
            args=(writer, wav, record_thread),
            daemon=True,
        ).start()

    def _after_stop(self, writer, wav, record_thread):
        record_thread.join()
        if writer is not None:
            try:
                writer.close()
            except OSError as error:
                print(f"Could not finish the recording file cleanly: {error}")
            with self.lock:
                if self.writer is writer:
                    self.writer = None
                    self.wav_path = None
        if writer is None or writer.frames == 0:
            print("No audio.")
            if wav:
                try:
                    os.remove(wav)
                except OSError:
                    pass
            return
        self._process(wav)

    def _record_loop(self, writer):
        try:
            with open_audio_input(samplerate=SAMPLERATE, channels=1, dtype="int16") as s:
                while True:
                    with self.lock:
                        if not self.recording:
                            break
                    chunk, _ = s.read(1600)  # 100 ms
                    writer.write(chunk)
        except Exception as error:
            print(f"Recording input failed: {error}")
            print("Press the hotkey again to transcribe the audio already saved.")

    def _process(self, wav):
        try:
            result = transcribe_parakeet(wav)
        except Exception as error:
            print(f"parakeet transcription could not start: {error}")
            print(f"Transcription failed; audio kept locally at: {wav}")
            return

        text = ""
        source = "Parakeet GPU"
        if result.returncode == 0:
            text = _clean(result.stdout) or _clean(result.stderr)

        if not text and result.returncode != 0 and _gpu_memory_failure(result):
            print("GPU transcription ran out of memory; no silent CPU fallback was used.")
            fallback = choose_gpu_fallback()
            if fallback == "cpu":
                try:
                    result = transcribe_parakeet_cpu(wav)
                    if result.returncode == 0:
                        text = _clean(result.stdout) or _clean(result.stderr)
                        source = "Parakeet CPU (approved fallback)"
                except Exception as error:
                    print(f"CPU fallback could not start: {error}")
            elif fallback == "whisper":
                try:
                    text, source = transcribe_whisper_fallback(wav)
                    print(f"Using approved fallback: {source}")
                except Exception as error:
                    print(f"Whisper GPU fallback failed: {error}")
            elif fallback == "cloud":
                try:
                    text, source = transcribe_cloud_fallback(wav)
                    print(f"Using approved cloud fallback: {source}")
                except Exception as error:
                    print(f"Cloud fallback failed: {error}")
            else:
                print("Fallback declined or unavailable; keeping the recording without transcription.")

        if not text:
            if result.returncode != 0:
                print(f"parakeet-cli error (exit {result.returncode}):\n{result.stderr}")
            else:
                print("No transcription produced.")
            print(f"Transcription failed; audio kept locally at: {wav}")
            return

        print(f"[{source}]")
        print(f"Transcribed: {text}")
        command_text = text.lower().strip().rstrip("!.,;:")
        ctrl = keyboard.Controller()

        if command_text == "copy":
            print("Executing: Copy")
            with ctrl.pressed(keyboard.Key.ctrl):
                ctrl.press('c'); ctrl.release('c')
            with ctrl.pressed(keyboard.Key.ctrl, keyboard.Key.shift):
                ctrl.press('c'); ctrl.release('c')
        elif command_text == "paste":
            print("Executing: Paste")
            send_paste(ctrl)
        elif command_text in ("tab", "tap"):
            print("Executing: Alt+Tab")
            with ctrl.pressed(keyboard.Key.alt):
                ctrl.press(keyboard.Key.tab); ctrl.release(keyboard.Key.tab)
        elif command_text == "dash":
            print("Executing: Alt+-")
            with ctrl.pressed(keyboard.Key.alt):
                ctrl.press('-'); ctrl.release('-')
        elif command_text == "switch":
            print("Executing: Ctrl+PageDown (Next Terminal Tab)")
            with ctrl.pressed(keyboard.Key.ctrl):
                ctrl.press(keyboard.Key.page_down); ctrl.release(keyboard.Key.page_down)
        elif command_text == "desktop":
            print("Executing: Super+D (Show Desktop)")
            with ctrl.pressed(keyboard.Key.cmd):
                ctrl.press('d'); ctrl.release('d')
        elif command_text == "exit":
            print("Executing: Ctrl+D")
            with ctrl.pressed(keyboard.Key.ctrl):
                ctrl.press('d'); ctrl.release('d')
        elif command_text == "enter":
            print("Executing: Enter")
            ctrl.press(keyboard.Key.enter); ctrl.release(keyboard.Key.enter)
        elif command_text == "delete":
            print("Executing: Delete")
            ctrl.press(keyboard.Key.delete); ctrl.release(keyboard.Key.delete)
        elif command_text == "escape":
            print("Executing: Escape")
            ctrl.press(keyboard.Key.esc); ctrl.release(keyboard.Key.esc)
        else:
            pyperclip.copy(text)
            print("Pasting...")
            send_paste(ctrl)


# ── WIRING ────────────────────────────────────────────────────────────────────

recorder = Recorder()
_last_toggle_time = 0
_toggle_lock = threading.Lock()


def toggle_recording():
    global _last_toggle_time
    import time
    with _toggle_lock:
        now = time.time()
        if now - _last_toggle_time < 0.3:
            return
        _last_toggle_time = now
        if recorder.recording:
            recorder.stop_and_process()
        else:
            recorder.start()


def is_hotkey(key):
    """Accept only explicitly configured pynput keys.

    Avoid raw numeric virtual-key fallbacks: on Linux, mouse/media devices
    can expose keyboard-like key codes and accidentally trigger recording.
    """
    return key in HOTKEYS


def on_press(key):
    if is_hotkey(key):
        toggle_recording()


def main():
    if not verify_setup():
        sys.exit(1)

    model = "parakeet tdt-0.6b-v2"
    if os.environ.get("WHISPERTYPE_AUTO", "").strip().lower() in {"1", "true", "yes"}:
        model += " · auto"
    write_engine_state("local", model)
    print("=" * 55)
    print("WhisperType — parakeet.cpp / CUDA")
    print(f"  binary : {PARAKEET_EXECUTABLE}")
    print(f"  model  : tdt-0.6b-v2-f16.gguf")
    print(f"  device : CUDA0")
    print()
    print("  F8 / F9 / Right Ctrl — record → transcribe → paste")
    print(f"  recordings stay private in: {recordings_directory()}")
    print("  Ctrl+C to exit")
    print("=" * 55)

    listen_for_hotkeys(on_press)


if __name__ == "__main__":
    main()
