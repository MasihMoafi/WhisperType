"""Global dictation hotkeys for X11 and Wayland."""

import atexit
from contextlib import suppress
import json
import os
import select
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time

import numpy as np
from pynput import keyboard


_paste_keyboard = None
_paste_lock = threading.Lock()


def _close_paste_keyboard():
    global _paste_keyboard
    if _paste_keyboard is not None:
        with suppress(OSError):
            _paste_keyboard.close()
        _paste_keyboard = None


atexit.register(_close_paste_keyboard)


def send_wayland_paste(use_shift):
    """Send local keys without creating a remote desktop session."""
    global _paste_keyboard
    if os.environ.get("XDG_SESSION_TYPE", "").lower() != "wayland":
        return False
    from evdev import UInput, ecodes
    from evdev.uinput import UInputError

    with _paste_lock:
        try:
            if _paste_keyboard is None:
                # A standard keyboard layout lets udev/libinput recognize the device.
                capabilities = {ecodes.EV_KEY: list(range(ecodes.KEY_ESC, ecodes.KEY_CAPSLOCK + 1))}
                _paste_keyboard = UInput(capabilities, name="whispertype-virtual-keyboard")
                time.sleep(0.15)  # Give the compositor time to attach to a new device.
            keys = [ecodes.KEY_LEFTCTRL]
            if use_shift:
                keys.append(ecodes.KEY_LEFTSHIFT)
            keys.append(ecodes.KEY_V)
            pressed = []
            try:
                for key in keys:
                    _paste_keyboard.write(ecodes.EV_KEY, key, 1)
                    pressed.append(key)
                _paste_keyboard.syn()
                time.sleep(0.02)
            finally:
                release_failed = False
                for key in reversed(pressed):
                    try:
                        _paste_keyboard.write(ecodes.EV_KEY, key, 0)
                    except OSError:
                        release_failed = True
                try:
                    _paste_keyboard.syn()
                except OSError:
                    release_failed = True
                if release_failed:
                    raise OSError("Could not release paste keys")
        except (OSError, UInputError):
            _close_paste_keyboard()
            shortcut = "Ctrl+Shift+V" if use_shift else "Ctrl+V"
            print(f"Automatic paste unavailable. Press {shortcut} to paste. Run whispertype setup-paste to enable local keyboard access.", flush=True)
            return False
    return True


def _keyboard_devices():
    from evdev import InputDevice, ecodes, list_devices

    devices = {}
    required = {ecodes.KEY_A, ecodes.KEY_Z, ecodes.KEY_SPACE, ecodes.KEY_ENTER}
    hotkeys = {ecodes.KEY_F8, ecodes.KEY_F9, ecodes.KEY_RIGHTCTRL}
    for path in list_devices():
        device = None
        try:
            device = InputDevice(path)
            keys = set(device.capabilities().get(ecodes.EV_KEY, []))
            if (required <= keys and keys & hotkeys
                    and ecodes.BTN_MOUSE not in keys
                    and not device.name.startswith("whispertype-")):
                devices[path] = device
                continue
        except OSError:
            pass
        if device is not None:
            device.close()
    return devices


def listen_for_hotkeys(on_press):
    if os.environ.get("XDG_SESSION_TYPE", "").lower() != "wayland":
        with keyboard.Listener(on_press=on_press) as listener:
            listener.join()
        return

    from evdev import ecodes

    keymap = {
        ecodes.KEY_F8: keyboard.Key.f8,
        ecodes.KEY_F9: keyboard.Key.f9,
        ecodes.KEY_RIGHTCTRL: keyboard.Key.ctrl_r,
    }
    devices = _keyboard_devices()
    if not devices:
        raise RuntimeError(
            "No readable keyboard devices. Wayland hotkeys require read access "
            "to your keyboard in /dev/input/event*."
        )
    print("Wayland hotkeys: " + ", ".join(d.name for d in devices.values()), flush=True)
    refresh_at = time.monotonic() + 2
    try:
        while True:
            ready, _, _ = select.select(list(devices.values()), [], [], 1)
            for device in ready:
                try:
                    for event in device.read():
                        # Only key-down events. Releases, repeats and mouse events
                        # must never toggle the recorder.
                        if event.type == ecodes.EV_KEY and event.value == 1:
                            key = keymap.get(event.code)
                            if key is not None:
                                on_press(key)
                except OSError:
                    devices.pop(device.path, None)
                    device.close()
            if time.monotonic() >= refresh_at:
                discovered = _keyboard_devices()
                for path, device in discovered.items():
                    if path in devices:
                        device.close()
                    else:
                        devices[path] = device
                        print(f"Keyboard connected: {device.name}", flush=True)
                refresh_at = time.monotonic() + 2
    finally:
        for device in devices.values():
            device.close()


def recordings_directory():
    """Return the private, persistent directory used for every dictated recording."""
    configured = os.environ.get("WHISPERTYPE_RECORDINGS_DIR", "").strip()
    if configured:
        directory = os.path.expanduser(configured)
    else:
        state_home = os.environ.get("XDG_STATE_HOME") or os.path.join(os.path.expanduser("~"), ".local", "state")
        directory = os.path.join(state_home, "whispertype", "recordings")
    os.makedirs(directory, mode=0o700, exist_ok=True)
    with suppress(OSError):
        os.chmod(directory, 0o700)
    return directory


def new_recording_path():
    """Create a private persistent WAV path; recordings are never deleted after transcription."""
    directory = recordings_directory()
    prefix = time.strftime("recording-%Y%m%d-%H%M%S-")
    fd, path = tempfile.mkstemp(prefix=prefix, suffix=".wav", dir=directory)
    os.close(fd)
    return path


class StreamingWavWriter:
    """Crash-safe mono 16-bit WAV writer for microphone chunks.

    The RIFF sizes are patched after every chunk, so a recording remains a
    valid WAV even if the Python process crashes before a clean close.
    """

    def __init__(self, path, samplerate, channels=1):
        self.path = path
        self.samplerate = samplerate
        self.channels = channels
        self.data_bytes = 0
        self.closed = False
        self.fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            self._write_all(self._header())
        except Exception:
            os.close(self.fd)
            self.closed = True
            raise

    def _header(self):
        sample_width = 2
        block_align = self.channels * sample_width
        byte_rate = self.samplerate * block_align
        return struct.pack(
            "<4sI4s4sIHHIIHH4sI",
            b"RIFF", 36, b"WAVE", b"fmt ", 16, 1,
            self.channels, self.samplerate, byte_rate, block_align,
            sample_width * 8, b"data", 0,
        )

    def _write_all(self, data):
        view = memoryview(data)
        while view:
            written = os.write(self.fd, view)
            view = view[written:]

    def _patch_header(self):
        os.pwrite(self.fd, struct.pack("<I", 36 + self.data_bytes), 4)
        os.pwrite(self.fd, struct.pack("<I", self.data_bytes), 40)

    def write(self, chunk):
        if self.closed:
            raise ValueError("recording writer is closed")
        data = np.asarray(chunk, dtype="<i2").tobytes(order="C")
        if not data:
            return
        self._write_all(data)
        self.data_bytes += len(data)
        self._patch_header()

    @property
    def frames(self):
        return self.data_bytes // (2 * self.channels)

    def close(self):
        if not self.closed:
            self._patch_header()
            os.close(self.fd)
            self.closed = True


def audio_input_device():
    """Optional input override; normally use PipeWire's dynamic default."""
    return os.environ.get("WHISPERTYPE_AUDIO_DEVICE") or None


_PAUSE_GUARD_TIMEOUT = 6 * 60 * 60
_PAUSE_GUARD_WATCHDOG = r"""
import os
import select
import subprocess
import sys

fd = int(sys.argv[1])
delay = float(sys.argv[2])
wpctl = sys.argv[3]
try:
    select.select([fd], [], [], int(sys.argv[4]))
    clean_close = bool(os.read(fd, 1024))
    if not clean_close:
        select.select([], [], [], delay)
        subprocess.run(
            [wpctl, "settings", "linking.pause-playback", "true"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=3,
        )
except Exception:
    pass
"""


def _pause_guard_delay():
    try:
        return max(0.0, float(os.environ.get("WHISPERTYPE_PAUSE_GUARD_SECONDS", "8")))
    except ValueError:
        return 8.0


class _PausePlaybackSuppression:
    """Temporarily stop WirePlumber from pausing players during BT profile switches.

    Bluetooth microphone use can briefly remove the headset sink while PipeWire
    changes A2DP/HFP profiles. WirePlumber otherwise interprets that as the
    headphones disappearing and sends MPRIS pause. The suppression remains for a
    short grace period after recording so the return to A2DP is covered too. A
    watchdog restores the setting even if this recorder process crashes.
    """

    def __init__(self):
        self.lock = threading.Lock()
        self.depth = 0
        self.write_fd = None
        self.watchdog = None
        self.wpctl = None
        self.restore_timer = None

    @staticmethod
    def _wpctl():
        return shutil.which("wpctl")

    @staticmethod
    def _pause_playback_enabled(wpctl):
        try:
            result = subprocess.run(
                [wpctl, "settings", "linking.pause-playback"],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=2,
            )
        except (OSError, subprocess.SubprocessError):
            return False
        return result.returncode == 0 and "Value: true" in result.stdout

    def acquire(self):
        with self.lock:
            if self.depth:
                self.depth += 1
                return
            self.depth = 1
            if self.restore_timer is not None:
                self.restore_timer.cancel()
                self.restore_timer = None
                return
            if os.environ.get("WHISPERTYPE_PAUSE_GUARD", "1").strip().lower() in {"0", "false", "no"}:
                return
            wpctl = self._wpctl()
            if not wpctl or not self._pause_playback_enabled(wpctl):
                return
            read_fd = write_fd = watchdog = None
            try:
                read_fd, write_fd = os.pipe()
                watchdog = subprocess.Popen(
                    [sys.executable, "-c", _PAUSE_GUARD_WATCHDOG,
                     str(read_fd), str(_pause_guard_delay()), wpctl, str(_PAUSE_GUARD_TIMEOUT)],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    pass_fds=(read_fd,),
                    start_new_session=True,
                )
                os.close(read_fd)
                read_fd = None
                subprocess.run(
                    [wpctl, "settings", "linking.pause-playback", "false"],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=2,
                    check=True,
                )
                self.write_fd = write_fd
                self.watchdog = watchdog
                self.wpctl = wpctl
            except (OSError, subprocess.SubprocessError):
                if read_fd is not None:
                    with suppress(OSError):
                        os.close(read_fd)
                if write_fd is not None:
                    with suppress(OSError):
                        os.close(write_fd)
                if watchdog is not None:
                    with suppress(OSError):
                        watchdog.terminate()

    def release(self):
        with self.lock:
            if not self.depth:
                return
            self.depth -= 1
            if self.depth or self.write_fd is None or self.restore_timer is not None:
                return
            timer = threading.Timer(_pause_guard_delay(), lambda: self._finish_grace(timer))
            self.restore_timer = timer
            timer.daemon = True
            timer.start()

    def _finish_grace(self, timer):
        with self.lock:
            if self.depth or self.restore_timer is not timer:
                return
            self.restore_timer = None
            write_fd, self.write_fd = self.write_fd, None
            watchdog, self.watchdog = self.watchdog, None
            wpctl, self.wpctl = self.wpctl, None
        if write_fd is None:
            return
        with suppress(OSError):
            os.write(write_fd, b"1")
        with suppress(OSError):
            os.close(write_fd)
        if wpctl:
            with suppress(OSError, subprocess.SubprocessError):
                subprocess.run(
                    [wpctl, "settings", "linking.pause-playback", "true"],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=2,
                )
        if watchdog is not None:
            threading.Thread(target=self._reap_watchdog, args=(watchdog,), daemon=True).start()

    @staticmethod
    def _reap_watchdog(watchdog):
        try:
            watchdog.wait(timeout=3)
        except subprocess.TimeoutExpired:
            pass


_pause_playback_suppression = _PausePlaybackSuppression()

class _GuardedAudioInput:
    def __init__(self, stream):
        self.stream = stream

    def __enter__(self):
        return self.stream.__enter__()

    def __exit__(self, exc_type, exc, traceback):
        try:
            return self.stream.__exit__(exc_type, exc, traceback)
        finally:
            _pause_playback_suppression.release()

    def __getattr__(self, name):
        return getattr(self.stream, name)


def open_audio_input(samplerate, channels, dtype):
    """Open the preferred input, falling back to the system default if it vanished."""
    import sounddevice as sd
    device = audio_input_device()
    _pause_playback_suppression.acquire()
    try:
        if device:
            try:
                return _GuardedAudioInput(sd.InputStream(samplerate=samplerate, channels=channels, dtype=dtype, device=device))
            except Exception as error:
                print(f"Preferred input {device} is unavailable; using the system default. ({error})")
        return _GuardedAudioInput(sd.InputStream(samplerate=samplerate, channels=channels, dtype=dtype, device=None))
    except Exception:
        _pause_playback_suppression.release()
        raise


def write_engine_state(backend, model):
    """Record the running engine for `whispertype status`; the launcher sets the directory."""
    state_dir = os.environ.get("WHISPERTYPE_STATE_DIR")
    if state_dir:
        with open(os.path.join(state_dir, "engine.json"), "w") as f:
            json.dump({"backend": backend, "model": model}, f)
