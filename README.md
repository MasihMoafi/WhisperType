<div align="center">

<img src="whispertype-elpis.png" alt="WhisperType" width="760">

<br>

**Voice input for developers: speak, transcribe in about a second, and paste at the cursor.**

[![Linux](https://img.shields.io/badge/Linux-NVIDIA%20GPU-2ea44f?style=flat-square)](#quick-start--linux--nvidia-gpu)
[![Transcription](https://img.shields.io/badge/transcription-OpenRouter%20%7C%20whisper.cpp-blue?style=flat-square)](#how-it-works)
[![Refinement](https://img.shields.io/badge/Gemini-optional-blueviolet?style=flat-square)](#configuration)
[![License](https://img.shields.io/badge/license-MIT-blue?style=flat-square)](LICENSE)

[Install](#quick-start--linux--nvidia-gpu) • [How it works](#how-it-works) • [Status](#current-state)

</div>

## What is WhisperType

> *Speak instead of typing.*

WhisperType records speech, transcribes it, and pastes the result at the active cursor. Choose a transcription profile from its CLI picker. Codex sign-in and OpenRouter provide cloud transcription; `whisper.cpp` and Parakeet provide local NVIDIA GPU transcription. The CLI alias remains **`vc`**.

It runs on Linux. Optional Gemini refinement can remove dictation noise. It can restructure the transcription before WhisperType pastes it.

**Proof available now:** the working Linux implementation, a reproducible source installer and a setup-check script.

The installer creates an isolated Python environment from [`requirements.lock`](requirements.lock). It builds a pinned `whisper.cpp` revision with CUDA. It downloads the expected model. It checks the model checksum. It tests the resulting runtime.

The installer also installs the `whispertype` and `vc` commands. It adds a launcher to the Applications menu. There is no prebuilt bundle today.

## Quick start — Linux + NVIDIA GPU

1. Clone the repository:

   ```bash
   git clone https://github.com/MasihMoafi/WhisperType.git
   ```

2. Enter the repository directory:

   ```bash
   cd WhisperType
   ```

3. Run the installer:

   ```bash
   ./install.sh
   ```

Check the local setup:

```bash
chmod +x Linux/test_setup.sh
./Linux/test_setup.sh
```

Start it from the Applications menu, or run either command:

```bash
whispertype
# Short form:
vc
```

Run `whispertype start` or choose **A** in the menu for automatic selection. Auto is workflow-first: Codex, OpenRouter Parakeet, local Whisper Medium, then local Parakeet GPU, skipping anything unavailable. Override that order with `WHISPERTYPE_AUTO_BACKENDS` (comma-separated `local-parakeet`, `codex`, `openrouter-parakeet`, `local-whisper`). This is a startup choice; automatic transcription quality comparison is not possible without a reference transcript.

Run `whispertype models` (or `whispertype /model`) for a numbered selection. Short commands also work: `whispertype model auto`, `whispertype model codex`, `whispertype model farsi`, `whispertype model whisper`, `whispertype model medium`, and `whispertype model parakeet`. Selection starts that dictation profile. `vc` always opens the control menu. `vc 1` starts OpenRouter Parakeet, `vc 2` starts English Codex, `vc 3` starts OpenRouter Whisper Large v3 Turbo, `vc 4` starts Farsi Codex, `vc 5` selects local GPU Whisper Medium, and `vc 6` selects local GPU Parakeet. The menu uses the same order and queries the NVIDIA driver on each opening (two-second limit). GPU labels indicate detection only; each engine still checks its setup at startup. `vc stop` stops dictation and `vc status` reports its state. `vc1` uses automatic selection unless a backend or cloud model is explicitly configured. No Large model is selected automatically. `vc2` retains OpenRouter Parakeet.

The Medium profile uses the installed local English model, `ggml-medium.en.bin`. It needs an enabled NVIDIA GPU. The menu checks GPU detection at runtime rather than assuming this machine’s GPU state. OpenRouter's [live transcription catalog](https://openrouter.ai/api/v1/models?output_modalities=transcription) does not list Whisper Medium. OpenRouter profiles use `OPENROUTER_API_KEY_COMPANY`, falling back only to rag's approved `embed_api_key` from `~/.config/rag/config.json`; a personal `OPENROUTER_API_KEY` is not used. An explicit model ID can still be supplied through `WHISPERTYPE_CLOUD_MODEL`.

Run `whispertype codex` to test dictation through your saved Codex/ChatGPT sign-in. This uses the same ChatGPT transcription endpoint as Cloudroom and requests `gpt-transcribe` with English selected. It needs no separate API key and never falls back to paid API access. The endpoint does not report its actual model, so this mode is not presented as verified Whisper. It is a private ChatGPT endpoint and may change. If sign-in is missing or expired, run `codex login`. `CODEX_HOME` selects a non-default Codex sign-in directory.

For Farsi dictation, run `vc farsi` (or `vc 4`, `whispertype codex-fa`, or `whispertype model farsi`). This requests language `fa` using the same saved sign-in. Press Right Ctrl, F8, or F9 to start and stop recording; the Persian transcript is pasted at the cursor. If dictation is already running, run `vc stop` before switching profiles. `vc status` labels this profile `Farsi`. A [native Persian pronunciation sample](https://commons.wikimedia.org/wiki/File:Sal%C4%81m.ogg) returned `سلام.` on 20 October 2026; the synthetic Persian test was misrecognized, so this does not establish accuracy on longer speech.

For a file test without microphone capture, run `WHISPERTYPE_BACKEND=codex whispertype transcribe AUDIO.wav`. For OpenRouter, explicitly supply `WHISPERTYPE_CLOUD_MODEL`. The Codex CLI path transcribed the public 11-second JFK fixture in 1.97 s (15 Oct 2026, one request). This is a connection check, not an accuracy benchmark on your speech.

For a Farsi file, use `WHISPERTYPE_BACKEND=codex WHISPERTYPE_LANGUAGE=fa whispertype transcribe AUDIO.wav`.

`whispertype status` and `whispertype stop` control one shared engine; a second engine is refused, so speech is never pasted twice. To start detached, supply a profile, such as `whispertype model codex --background`. The Elpis desktop app's WhisperType section uses the same CLI.

Every recording is streamed to a private local WAV while you speak and is kept after transcription, whether transcription succeeds or fails. This protects long dictations from transcription crashes. `whispertype recordings` lists the newest files. The default directory is `~/.local/state/whispertype/recordings`; override it with `WHISPERTYPE_RECORDINGS_DIR`. Recordings are user-private (`0700` directory, `0600` files) and are never written to this public repository.

Bluetooth headsets use the system’s dynamic input rather than a pinned device, so the headset microphone can activate only while recording. Because the A2DP/HFP profile switch can briefly make the headset output disappear, WhisperType temporarily suppresses WirePlumber’s pause-playback behavior while recording and for a short settle period afterward; this prevents media players from being left paused. The normal setting is then restored. Set `WHISPERTYPE_PAUSE_GUARD=0` to disable that workaround or `WHISPERTYPE_PAUSE_GUARD_SECONDS` to change the settle period.

If your shell path excludes `~/.local/bin`, open a new terminal. You can also start `./run-whisper.sh` directly.

Press **F8**, **F9**, or **Right Ctrl** to start or stop recording.

Expected result: WhisperType copies the transcription. It pastes the transcription into the active application.

On Wayland, automatic paste uses a local virtual keyboard so it does not open GNOME's screen-sharing indicator. Run `whispertype setup-paste` to grant your user access to `/dev/uinput` through an administrator prompt. This grant lasts until the device is recreated or the system reboots. Without it, transcription is copied and the app asks you to paste manually. Undo the grant with `pkexec setfacl -x u:$(id -u) /dev/uinput`.

## Ultra-Fast Engine: Parakeet 0.6B (`vc2`)

For sub-second, ultra-fast local transcription on NVIDIA GPUs, WhisperType supports **parakeet.cpp** running the NVIDIA Parakeet TDT 0.6B model (`vc2`).

### Quick Setup (`vc2`)

```bash
bash parakeet-commander/setup.sh
python parakeet-commander/portable_commander_parakeet.py
```
*(Or invoke via your `vc2` shell alias).*

### Benchmark vs Whisper Medium (GPU)

Current local measurement on the bundled 7-second public speech fixture, repeated on an RTX 3070 Laptop GPU: Parakeet 1.72–1.88 seconds; Whisper Medium 3.15–3.20 seconds. Parakeet is faster; Whisper produced better punctuation and the correct name spelling on this fixture. This small fixture compares speed and visible output, not word-error rate.

To run the live benchmark suite locally:
```bash
python parakeet-commander/benchmark.py
```

## The problem

For long prompts, notes, and terminal instructions, typing can become the slowest part of getting an idea into an agent or editor. General dictation tools also tend to preserve filler words and transcription artifacts that are inconvenient in technical prompts.

WhisperType removes that specific friction by combining local speech-to-text with direct cursor insertion and optional post-processing.

## How it works

```text
microphone
   ↓
16 kHz audio capture
   ↓
Codex sign-in / OpenRouter  or  whisper.cpp / Parakeet on the local GPU
   ↓
raw transcription
   ↓
optional Gemini refinement
   ↓
clipboard
   ↓
active terminal/editor
```

The current Linux implementation:

- It records microphone audio with `sounddevice`.
- Cloud profiles upload audio as FLAC over a pre-warmed connection.
- The local engines invoke the locally built `whisper-cli` or `parakeet.cpp`. Whisper requires an NVIDIA GPU. After a Parakeet CUDA memory-allocation failure, WhisperType retries bounded GPU attention. It never falls back to CPU silently: a desktop prompt offers the approved fallbacks, and automatic mode can offer local Whisper GPU or approved cloud transcription. Explicit local Parakeet offers only CPU or keeping the recording, so it cannot upload speech unexpectedly. `WHISPERTYPE_GPU_FALLBACK=whisper|cloud|cpu|none` preselects the fallback.
- It can send the **transcribed text** to Gemini when you enable refinement.
- It pastes with `Ctrl+V` or `Ctrl+Shift+V`. The focused application and `VC_PASTE_MODE` determine the paste keys. On Wayland it reads hotkeys through evdev and pastes through a reusable local virtual keyboard.

## Configuration

Copy the example environment file:

```bash
cp .env.example .env
```

For optional Gemini refinement:

```bash
GEMINI_API_KEY=your-api-key-here
VC_ENABLE_LLM=true
VC_LLM_FORMAT=xml
```

Supported output-format values in the current Linux script:

| Variable | Values | Purpose |
| --- | --- | --- |
| `VC_ENABLE_LLM` | `true` / `false` | Enable or disable Gemini post-processing |
| `VC_LLM_FORMAT` | `plain` / `xml` / `json` | Shape of refined text |
| `GEMINI_API_KEY` | API key | Required only when you enable refinement |
| `VC_PASTE_MODE` | `auto` / `ctrl_v` / `ctrl_shift_v` | Paste-key behavior |

Without `GEMINI_API_KEY`, the Linux implementation falls back to the local Whisper transcription.

## Current state

### Implemented

- Linux microphone recording and hotkey control, on X11 and GNOME Wayland.
- Persistent private recording retention, including crash-readable partial WAV files.
- OpenRouter transcription with an explicit model, including the Parakeet TDT 0.6B v3 profile.
- English and Farsi transcription with saved Codex/ChatGPT sign-in, using Cloudroom's endpoint.
- CUDA-backed local `whisper.cpp` transcription using `ggml-medium.en.bin`, and local Parakeet.
- The `whispertype` command: a menu, `status`, `stop`, `start --background`, and one shared engine at a time.
- Clipboard insertion into the active application.
- Terminal-aware paste-key selection on X11.
- Optional Gemini text refinement with plain/XML/JSON output modes.
- Local setup diagnostics in [`Linux/test_setup.sh`](Linux/test_setup.sh).

### Implemented but not continuously verified

- The repository has local diagnostic/test scripts, but no CI currently proves end-to-end microphone → Whisper → refinement → paste behavior on a clean machine.
- Desktop/window behavior depends on the local Linux environment. The terminal-detection helper is specifically X11-aware.

### Planned / unresolved

- A prebuilt binary/package. The source installer is reproducible, but still compiles `whisper.cpp` locally and downloads the model.
- Broader platform acceptance testing.
- Broader language support beyond the English and Farsi Codex profiles.
- Additional refinement-provider options only when there is a maintained implementation path.

### Not claimed as supported today

- A small standalone binary/package.
- Verified macOS support.
- Verified Windows end-to-end support.
- Silent or automatic CPU fallback in the primary Linux GPU scripts.

There are Windows-specific files in the repository, but this README does not present them as a verified release path without current acceptance evidence.

## What sets the design apart

These are implementation choices, not novelty claims:

- **Cloud or local transcription:** choose Codex sign-in or OpenRouter, or use `whisper.cpp`/Parakeet on the local GPU.
- **Optional refinement:** WhisperType sends only the transcription text to Gemini when you enable refinement.
- **Cursor-first workflow:** the design aims to place output where the developer is already typing. It aims to avoid a separate transcription UI.
- **Fail-closed GPU path:** the local GPU engines explicitly check for NVIDIA availability rather than silently changing execution mode.

## Evals and test series

Run the setup diagnostic:

```bash
./Linux/test_setup.sh
```

It checks Python, required Python imports, NVIDIA/CUDA availability, the compiled Whisper executable, and the expected model file.

What that proves: the required local pieces are present and the expected GPU executable/model paths exist.

What it does **not** prove: microphone quality, transcription accuracy, Gemini availability, paste behavior in every desktop environment, or cross-platform support.

`Linux/test_llm_integration.py` targets an older Ollama/Qwen refinement path and should not be treated as verification of the current Gemini path.

The smallest useful missing test is an automated smoke test with a fixed WAV fixture. It should check Whisper output and the current refinement adapter. It should require no live microphone input.

## Example

```text
Input:  "um so like I want to [NOISE] create a function that uh calculates fibonacci"
Output: <prompt><task>Create a function that calculates the Fibonacci sequence</task></prompt>
```

This is an example of the refinement transformation, not a guaranteed output for every model response.

## Future development

The next useful distribution step is a prebuilt package with clean-machine CI verification before expanding the product surface.

## License

MIT — see [LICENSE](LICENSE).

<!-- more-projects:start -->
## More projects

- [Elpis](https://github.com/MasihMoafi/Elpis): a coding agent for the terminal and desktop, with explicit context control
- [Rustidian](https://github.com/MasihMoafi/rustidian): a native Markdown notebook for Linux that opens Obsidian-format vaults
- [rag-mcp](https://github.com/MasihMoafi/rag-mcp): local hybrid search over your documents, as a CLI and MCP server
- [Skills](https://github.com/MasihMoafi/skills): SKILL.md workflows for coding agents
- [Read Aloud](https://github.com/MasihMoafi/read-aloud): select text, press Super+R, hear it in a local voice
- [Love Spot](https://github.com/MasihMoafi/love-spot): a shared drawing board where characters talk, draw and compete with you
- [SVG Studio](https://svg.masihmoafi.com): high-quality image vectorization
- [Pin](https://github.com/MasihMoafi/pin): an always-on-top priority note, saved as plain Markdown
- [Clocki](https://github.com/MasihMoafi/clocki): a floating desktop timer for tracking focus hours

All of them: [masihmoafi.com](https://masihmoafi.com/projects)
<!-- more-projects:end -->
