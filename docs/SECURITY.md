# Security notes

Drishti is a local tool for one person. These are the controls it has, and what it does not do.

## What it does

- **Loopback by default.** The bridge binds `127.0.0.1`. For remote use, set `system.auth_token` and put it behind an SSH tunnel or a private network. With a token set, every `/api/*` call must send `X-Drishti-Token`.
- **Hardware allowlist.** Build agents can run only the commands on the broker's allowlist, and only while a build task holds the build pass. Other programs get `403`.
- **Approval before risk.** The PM asks in the chat thread before GPU or NPU heavy work, writes to a device, irreversible actions (deleting data, git beyond new branches) and installing a skill. `agents.require_branch` adds an instruction to every job prompt to work on a `drishti/<job>` branch and never push; it is an instruction to the agent, not a technical block.
- **Read-only by default.** The PM, reviewer, doc generator, SRE and architect run read-only. A production-style box can be marked bench-only so agents may run at most one small benchmark on it.
- **Data-residency wall.** In the CV crew router, calls marked `sensitive` never go to an external provider (`cli`, `gateway`) unless you set `crew.allow_sensitive_external`. They use a local model instead.
- **Vault path checks.** `GET /api/report` resolves paths inside the vault and rejects anything else.
- **No packaged logins.** Agent CLI logins (`claude`, `agy`, `codex login`) are per machine and never included in release archives. `config.yaml`, `state/` and `data/` are git-ignored.
- **Secrets scan before backup.** `backup-data.sh` scans the vault for secrets and refuses to pack until they are removed.
- **SSH uses your own config.** Device access uses `~/.ssh` with BatchMode, so there are no password prompts and no stored passwords.
- **Optional tracing is opt-in.** LangSmith tracing of the crew router is off unless you set the environment variables, sends metadata only by default, and never uploads prompts for sensitive calls.

## What it does not do

- It is not multi-user. There are no accounts or roles, only the optional shared token.
- It does not sandbox the agent CLIs beyond what each CLI provides. Treat the agents as running with your permissions inside the folders you give them.
- The token is sent in a header over plain HTTP unless you add TLS in front of it.
- The agent CLIs send your prompts and the files they read to their own providers. Drishti cannot change that; keep client or regulated material on the local route.

## Reporting a problem

Open an issue on the repository, without secrets, or contact the maintainer privately through the GitHub profile.
