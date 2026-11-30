# English dictation with Codex sign-in

Goal: let Masih compare Cloudroom's Codex-authenticated transcription with actual Whisper, using the existing system-wide recording shortcut.

15 Oct steering: do not use Large. Prefer English Medium and expose a numbered model picker plus short CLI or slash-style selection. Medium.en is installed locally; OpenRouter's live transcription catalog has no Medium model. The GPU is disabled (`prime-select query`: intel). Opening the picker requires no default-provider decision. Adding CPU Medium or choosing a provider default awaits Masih's reply. Do not enable the GPU or run Large.

Acceptance:
- `whispertype codex` uses saved ChatGPT sign-in credentials and requests `gpt-transcribe`, matching Cloudroom. It sends English audio to ChatGPT, with no API-key fallback.
- `whispertype models` opens a compact picker. `whispertype model codex|medium|parakeet` and `/model` select the same profiles. Medium selects the installed English model, with its local hardware requirement stated.
- An unconfigured start opens the picker. No Large model is selected automatically. An unconfigured background start or OpenRouter request fails with model-selection instructions before any upload.
- Right Ctrl/F8/F9, cursor insertion, and the single-engine lock retain their behavior.
- Missing/expired credentials, network failures, and invalid transcripts produce clear errors without exposing credentials or pasting error text.
- The one-file transcription command can test Codex without starting microphone capture. Requests have timeouts and do not follow redirects with credentials.
- Focused regression tests pass. A public English audio fixture receives a nonempty transcript from each provider. Fixture results do not establish accuracy on Masih's speech or the actual model behind ChatGPT's endpoint.

Plan: share the existing recording path across providers, add short profile selection and a numbered picker, then verify routing without recording or uploading audio.

Rollback: use `whispertype cloud`; set `WHISPERTYPE_CLOUD_MODEL=openai/gpt-4o-mini-transcribe` to restore the prior OpenRouter model.

Out of scope: UI, subscription/token refresh, shell configuration, automatic startup, installs, and unrelated providers.

Verified 15 Oct 2026: 23 regression tests passed; six optional MCP tests skipped because `mcp` is not installed. Both completed file CLI paths transcribed the 11-second public JFK clip (Codex 1.97 s, Whisper 2.53 s). A three-second Codex startup reached Ready and detected the Wayland keyboards, then was stopped. Microphone capture and pasting into a real application still need Masih's acceptance test.

Picker verification: 30 applicable tests passed; six optional MCP tests skipped. Numbered, named, and slash-style selections agree. Unconfigured starts open the picker, and unselected cloud requests fail before upload. Large was not invoked after the prohibition. Medium inference remains untested with the GPU disabled; CPU/default choice is pending.
