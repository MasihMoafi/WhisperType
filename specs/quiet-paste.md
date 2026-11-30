# Paste without a remote desktop session

Goal: preserve automatic insertion while removing the GNOME sharing indicator and remote-session overhead reported by Masih.

Acceptance:
- Wayland paste sends Ctrl+V/Ctrl+Shift+V through a local virtual keyboard; it never opens a Mutter RemoteDesktop session.
- Reuse one keyboard per process and serialize key sequences. Release modifiers on errors; close a failed device before retrying.
- If device access is unavailable, keep the transcript on the clipboard and explain how to paste manually. Do not report a failed paste as successful.
- A setup command grants only the current user access to `/dev/uinput`, through a visible administrator prompt, only after Masih authorizes it. It does not change startup or install services.
- Focused tests cover both paste shortcuts, reuse, failed key delivery, and denied access. A real focused test field must receive the sample text before claiming end-to-end success. Visual confirmation of the missing indicator remains required.

Plan: replace the remote-session helper with shared local keyboard injection; add an explicit setup command; test before requesting the device permission needed for a live check.

Local verification: 38 applicable regression tests passed; six optional MCP tests skipped because `mcp` is absent. Shell syntax, diff checks, and `lat check` passed. `alint check` is unavailable for this project because no `.alint.yml` exists. The live input/visual check awaits user authorization for device access. The old running engine still needs a restart to load the new shared helper.

Rollback for the device permission: `pkexec setfacl -x u:$(id -u) /dev/uinput`. The grant also disappears when the device is recreated or the system reboots. Do not change global GNOME privacy indicators, GPU configuration, transcription models, or shell aliases.
