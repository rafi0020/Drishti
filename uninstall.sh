#!/usr/bin/env bash
# Remove Drishti from this machine.
#   ./uninstall.sh              remove the service, the `drishti` command, skill links and the venv (keeps your notes and run history)
#   ./uninstall.sh --purge      ALSO delete the vault, run history, config and this folder (back up first: ./backup-data.sh)
#   ./uninstall.sh --yes        do not ask for confirmation
# Never touched: Ollama and its models, the Claude/Codex/Antigravity CLIs, your project repos, datasets and device tools.
set -uo pipefail
cd "$(dirname "$0")"; ROOT="$(pwd)"
PURGE=0; YES=0
for a in "$@"; do case "$a" in --purge) PURGE=1;; --yes) YES=1;; esac; done
VAULT="$( .venv/bin/python -c "import yaml,os;c=yaml.safe_load(open('config.yaml'));print(os.path.expanduser(c['paths']['vault']))" 2>/dev/null || echo "$HOME/Drishti-Vault")"
echo "This will remove:"
echo "  - systemd user service 'drishti' and ~/.local/bin/drishti"
echo "  - skill links in ~/.claude/skills and ~/.codex/skills that point into $ROOT/skills"
echo "  - $ROOT/.venv and $ROOT/models"
[ "$PURGE" = 1 ] && echo "  - EVERYTHING ELSE: $ROOT (config, state, run history) and the vault $VAULT"
if [ "$YES" != 1 ]; then read -r -p "Continue? [y/N] " r; [ "$r" = y ] || [ "$r" = Y ] || { echo "Cancelled."; exit 1; }; fi
systemctl --user disable --now drishti.service 2>/dev/null
rm -f "$HOME/.config/systemd/user/drishti.service"; systemctl --user daemon-reload 2>/dev/null
rm -f "$HOME/.local/bin/drishti"
for d in "$HOME/.claude/skills" "$HOME/.codex/skills"; do
  [ -d "$d" ] && find "$d" -maxdepth 1 -type l | while read -r l; do case "$(readlink "$l")" in "$ROOT"/skills/*) rm -f "$l";; esac; done
done
rm -rf .venv models
if [ "$PURGE" = 1 ]; then
  rm -rf "$VAULT"
  cd / && rm -rf "$ROOT"
  echo "Purged. Left alone: Ollama + models, agent CLIs, your repos and device tools."
else
  echo "Removed the app runtime. Notes ($VAULT) and run history ($ROOT/state) are kept; delete $ROOT yourself or run with --purge."
fi
