<div align="center">

<img src="whispertype-elpis.png" alt="WhisperType" width="760">

<br>

**Dictate into your active editor or terminal.**

[![Linux](https://img.shields.io/badge/Linux-supported-2ea44f?style=flat-square)](#quick-start--linux)
[![Transcription](https://img.shields.io/badge/transcription-Codex%20%7C%20OpenRouter-blue?style=flat-square)](#transcription-profiles)
[![Refinement](https://img.shields.io/badge/Gemini-optional-blueviolet?style=flat-square)](#configuration)
[![License](https://img.shields.io/badge/license-MIT-blue?style=flat-square)](LICENSE)

[Install](#quick-start--linux) • [Use](#use) • [How it works](#how-it-works) • [Status](#current-state)

</div>

## What is WhisperType

> *Speak instead of typing.*

WhisperType lets you dictate into a Linux editor or terminal. The current launcher
sends your recording to Codex or OpenRouter for transcription. It keeps a copy
of the audio on your computer. [Check where recordings go](#recordings-and-privacy)
before you start.

The short command is `vc`. The keyboard shortcut pastes the provider’s
transcript into the active app. The separate [MCP tool](#configuration) can
send the transcript to Gemini for editing.

The installer creates an isolated Python environment from [`requirements.lock`](requirements.lock), installs the `whispertype`/`vc` commands, adds an Applications-menu launcher, and checks that at least one online transcription backend is available. There is no prebuilt bundle today.

## Quick start — Linux

Requirements:

- Linux with microphone access
- Python 3.12
- A saved Codex/ChatGPT sign-in, or an approved OpenRouter key in `OPENROUTER_API_KEY_COMPANY`

Clone and install:

```bash
git clone https://github.com/MasihMoafi/WhisperType.git
cd WhisperType
./install.sh
```

For Codex/ChatGPT transcription, sign in first if needed:

```bash
codex login
```

Check the online setup:

```bash
./Linux/test_setup.sh
```

Start WhisperType from the Applications menu, or run either command:

```bash
whispertype
# Short form:
vc
```

## Use

To check the provider before speaking, run `vc status` in another terminal. If you want a specific provider, select it explicitly in `whispertype models`.

Run `whispertype start` or choose **A** in the menu for automatic selection. Auto tries Codex first, then OpenRouter Parakeet, skipping anything unavailable. Override that order with `WHISPERTYPE_AUTO_BACKENDS` (comma-separated `codex` and `openrouter-parakeet`).

Run `whispertype models` or `whispertype /model` for the picker. Direct selections are:

```bash
whispertype model auto       # automatic online selection
whispertype model codex      # saved Codex/ChatGPT sign-in
whispertype model parakeet   # OpenRouter nvidia/parakeet-tdt-0.6b-v3
whispertype model whisper    # OpenRouter openai/whisper-large-v3-turbo
```

Useful shortcuts:

| Command | Action |
| --- | --- |
| `vc` | Open the control menu |
| `vc 1` | Start OpenRouter Parakeet |
| `vc 2` | Start Codex/ChatGPT |
| `vc 3` | Start OpenRouter Whisper Large v3 Turbo |
| `vc1` | Automatic online selection |
| `vc2` | OpenRouter Parakeet |
| `vc status` | Show the running engine |
| `vc stop` | Stop dictation |

The retired local choices `vc 4` and `vc 5` now refuse to start.

To transcribe an existing audio file without microphone capture:

```bash
WHISPERTYPE_BACKEND=codex whispertype transcribe AUDIO.wav
# or, with an explicit OpenRouter model:
WHISPERTYPE_CLOUD_MODEL=nvidia/parakeet-tdt-0.6b-v3 whispertype transcribe AUDIO.wav
```

One session handles the recording shortcuts. Check it with `vc status` and stop it with `vc stop`. Choose a provider from the `vc` menu or with any selection command above. If dictation is already running, the next recording uses that choice, even with `--background`. A recording already in progress keeps its original provider.

To start a new session in the background, run `whispertype model codex --background`. If you upgrade while dictating, finish the recording and stop the old session once before switching.

Press **F8**, **F9**, or **Right Ctrl** to start or stop recording. WhisperType copies the transcription and pastes it into the active application.

On Wayland, automatic paste uses a local virtual keyboard so it does not open GNOME's screen-sharing indicator. Run `whispertype setup-paste` to grant your user access to `/dev/uinput` through an administrator prompt. This grant lasts until the device is recreated or the system reboots. Without it, transcription is copied and the app asks you to paste manually. Undo the grant with `pkexec setfacl -x u:$(id -u) /dev/uinput`.

## Recordings and privacy

Every recording is streamed to a private local WAV while you speak and is kept after transcription, whether transcription succeeds or fails. This protects long dictations from transcription crashes. `whispertype recordings` lists the newest files.

The default directory is `~/.local/state/whispertype/recordings`; override it with `WHISPERTYPE_RECORDINGS_DIR`. Recordings are user-private (`0700` directory, `0600` files) and are never written to this public repository.

The selected provider receives your audio. The keyboard shortcut copies the returned text to your clipboard and tries to paste it. If you enable refinement in the [MCP tool](#configuration), Gemini also receives the transcript.

Bluetooth headsets use the system’s dynamic input rather than a pinned device, so the headset microphone can activate only while recording. Because the A2DP/HFP profile switch can briefly make the headset output disappear, WhisperType temporarily suppresses WirePlumber’s pause-playback behavior while recording and for a short settle period afterward. Set `WHISPERTYPE_PAUSE_GUARD=0` to disable that workaround or `WHISPERTYPE_PAUSE_GUARD_SECONDS` to change the settle period.

## Transcription profiles

### Codex/ChatGPT

`whispertype codex` uses the saved Codex or Elpis ChatGPT sign-in and requests `gpt-transcribe` with English selected. It needs no separate API key and never falls back to paid API access. The endpoint does not report its actual model and may change. If sign-in is missing or expired, run `codex login` or sign in to Elpis again. `CODEX_HOME` selects a non-default Codex sign-in directory.

### OpenRouter

OpenRouter profiles use `OPENROUTER_API_KEY_COMPANY`, falling back to rag's approved `embed_api_key` from `~/.config/rag/config.json`; the ordinary `OPENROUTER_API_KEY` environment variable is not used. Supply an explicit model with `WHISPERTYPE_CLOUD_MODEL` or choose a profile in the model picker.

## How it works

The Linux launcher follows this path when you use a recording shortcut.

```text
microphone
   ↓
16 kHz audio capture
   ↓
Codex/ChatGPT or OpenRouter online transcription
   ↓
transcript
   ↓
clipboard
   ↓
active terminal/editor
```

The current Linux implementation:

- Records microphone audio with `sounddevice`.
- Streams recordings to private persistent WAV files.
- Uploads audio as FLAC when `ffmpeg` is available, otherwise uploads the original audio.
- Pastes with `Ctrl+V` or `Ctrl+Shift+V`. The focused application and `VC_PASTE_MODE` determine the paste keys. On Wayland it reads hotkeys through evdev and pastes through a reusable local virtual keyboard.

## Configuration

**Keyboard dictation.** `VC_PASTE_MODE` defaults to `auto`. Use `ctrl_v` or
`ctrl_shift_v` to choose a paste shortcut explicitly.

**Optional text refinement.** The [MCP server](voice_mcp_server.py) exposes
`transcribe_audio`. Its `refine_prompt` option defaults to `false`. To edit
the transcript with Gemini, set `GEMINI_API_KEY` in the server environment and
pass `refine_prompt=true` in the tool call. Choose `plain`, `xml` or `json`
with `VC_LLM_FORMAT`. The default is `xml`. Without a Gemini key, the tool
returns the original transcript.

## Current state

### Implemented

- Linux microphone recording and hotkey control, on X11 and GNOME Wayland.
- Persistent private recording retention, including crash-readable partial WAV files.
- OpenRouter transcription with an explicit model, including the Parakeet TDT 0.6B v3 profile.
- English transcription with saved Codex/ChatGPT sign-in.
- The `whispertype` command: a menu, `status`, `stop`, `start --background`, and one shared engine at a time.
- Clipboard insertion into the active application.
- Terminal-aware paste-key selection on X11.
- Optional Gemini text refinement in the MCP tool.
- Online setup diagnostics in [`Linux/test_setup.sh`](Linux/test_setup.sh).

### Implemented but not continuously verified

- The repository has local diagnostic/test scripts, but no CI currently proves end-to-end microphone → transcription → paste behavior on a clean machine.
- Desktop/window behavior depends on the local Linux environment. The terminal-detection helper is specifically X11-aware.

### Planned / unresolved

- A prebuilt binary/package with clean-machine CI verification.
- Broader platform acceptance testing.
- Broader language support beyond English.
- Additional refinement-provider options only when there is a maintained implementation path.

### Not claimed as supported today

- Local Whisper, whisper.cpp, Parakeet, or other local speech-to-text models.
- A small standalone binary/package.
- Verified macOS support.
- Verified Windows end-to-end support.

There are Windows-specific files in the repository, but this README does not present them as a verified release path without current acceptance evidence.

## Checks

Run the setup diagnostic:

```bash
./Linux/test_setup.sh
```

It checks Python, required Python imports, and whether at least one online transcription backend is available. It does not inspect or install local transcription models.

What that proves: the runtime dependencies are present and an online transcription backend is configured.

What it does **not** prove: microphone quality, transcription accuracy, Gemini availability, paste behavior in every desktop environment, or cross-platform support.

`Linux/test_llm_integration.py` targets an older Ollama/Qwen refinement path and should not be treated as verification of the current Gemini path.

## Example of MCP text refinement

```text
Input:  "um so like I want to [NOISE] create a function that uh calculates fibonacci"
Output: <prompt><task>Create a function that calculates the Fibonacci sequence</task></prompt>
```

This is an example of the refinement transformation, not a guaranteed output for every model response.

## License

MIT — see [LICENSE](LICENSE).

<!-- more-projects:start -->
## More projects

- [Elpis](https://github.com/MasihMoafi/Elpis): a coding agent for the terminal and desktop, with explicit context control
- [Rustidian](https://github.com/MasihMoafi/rustidian): a native Markdown notebook for Linux that opens Obsidian-format vaults
- [rag-mcp](https://github.com/MasihMoafi/rag-mcp): local hybrid search over your documents, as a CLI and MCP server
- [Skills](https://github.com/MasihMoafi/skills): SKILL.md workflows for coding agents
- [Read Aloud](https://github.com/MasihMoafi/read-aloud): select text, press Super+R, hear it in a local voice
