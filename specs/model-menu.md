# Model menu — 16 October 2026

Goal: keep Codex; add Whisper Large v3 Turbo through OpenRouter; put local Whisper and Parakeet GPU profiles last.

Catalog check: OpenRouter currently lists Whisper 1, Large v3 and Large v3 Turbo, but no Medium. Masih explicitly selected Large v3 Turbo and requested keeping Medium as a separate local option.

Acceptance: menu and numbered shortcuts agree; GPU labels refresh on every menu opening using a bounded NVIDIA driver query. Labels describe detection, not full backend readiness. Missing, failed, empty and timed-out queries must not break the menu. Keep named Codex access, existing recorder and paid request behavior.

Plan: test CLI routing and simulated GPU states, update launcher and README, run focused tests, lat check and alint check. Rollback: restore only this session’s menu/routing hunks.

Verified: cloud Turbo and separate local Medium/Parakeet use matching menu and direct shortcuts 3/4/5. No paid request or recorder restart.
