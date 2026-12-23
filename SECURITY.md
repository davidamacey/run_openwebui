# Security

Report vulnerabilities privately through [GitHub security advisories](https://github.com/davidamacey/run_openwebui/security/advisories/new) on this repository. Please do not open a public issue for them. Fixes go into the newest release.

## What this stack assumes

- It runs on a trusted home network. Open WebUI is the only service of the base stack meant to be reached from other machines, and it listens on `127.0.0.1` until you set `HEARTH_BIND_ADDR`. It speaks plain HTTP: do not expose it to the internet.
- The model and document services have no authentication and bind `127.0.0.1`. Keep them that way. The optional Gemma 4 overlay is an exception: its port listens on all interfaces.
- Secrets live in `.env` and `edge/`, which git ignores. Never commit them.
- With the Claude connection, chats with the Hearth assistants are sent to Anthropic; what that includes is in [`docs/HEARTH.md`](docs/HEARTH.md). Keep the API key out of git.
- Accounts, groups and what a child account may do are described in [`docs/HEARTH.md`](docs/HEARTH.md).
- One sign-in for the household's apps, with HTTPS, is the separate `hearth-gate` project; [`docs/GATE.md`](docs/GATE.md) says what it trusts and why. It is for the home network only: never route the Cloudflare tunnel to it.
- Phone alerts from away go through the separate `hearth-edge` project; see [`docs/REMOTE_ACCESS.md`](docs/REMOTE_ACCESS.md) before you set it up.
