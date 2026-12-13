#!/usr/bin/env bash
# DRISHTI installer: Linux (x86-64 or ARM64), Python 3.10+. Safe to re-run; it never overwrites your vault notes or config.
#   ./install.sh                  full install (voice included)
#   ./install.sh --no-voice       skip speech packages and voice-model downloads
#   ./install.sh --no-service     do not install the systemd user service (start with ./run.sh instead)
#   ./install.sh --data FILE      also restore a drishti-data-*.tar.gz made by ./backup-data.sh
# Offline: put a pip wheelhouse in ./wheels and the install uses it before the internet.
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(pwd)"
VOICE=1; SERVICE=1; DATA=""
while [ $# -gt 0 ]; do case "$1" in --no-voice) VOICE=0;; --no-service) SERVICE=0;; --data) shift; DATA="${1:?--data needs a file}";; *) echo "unknown option $1"; exit 2;; esac; shift; done
say() { printf "\n\033[1;36m▸ %s\033[0m\n" "$*"; }
warn() { printf "\033[1;33m  ! %s\033[0m\n" "$*"; }
[ "$(uname -s)" = Linux ] || { echo "Drishti installs on Linux only."; exit 1; }
VER="$(cat VERSION 2>/dev/null || echo dev)"; say "Drishti $VER on $(uname -m)"

say "System packages"
NEED=(); for p in python3-venv tmux ffmpeg ripgrep rsync sqlite3 curl; do dpkg -s "$p" >/dev/null 2>&1 || NEED+=("$p"); done
if [ ${#NEED[@]} -gt 0 ]; then
  if command -v apt-get >/dev/null; then sudo apt-get update -qq && sudo apt-get install -y "${NEED[@]}"
  else warn "not an apt system: install these yourself: ${NEED[*]}"; fi
else echo "  all present"; fi
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)' || { echo "Python 3.10+ is required."; exit 1; }

say "Python venv"
[ -d .venv ] || python3 -m venv .venv
PIP=(.venv/bin/pip install -q)
[ -d wheels ] && PIP+=(--find-links wheels)
.venv/bin/pip install -q --upgrade pip 2>/dev/null || true
"${PIP[@]}" -r requirements.txt
"${PIP[@]}" -r requirements-crew.txt
PY=.venv/bin/python

say "Config"
if [ ! -f config.yaml ]; then
  cp config.example.yaml config.yaml
  TZN="$(timedatectl show -p Timezone --value 2>/dev/null || true)"; [ -n "$TZN" ] && sed -i "s#^  timezone: UTC .*#  timezone: $TZN#" config.yaml
  command -v dxrt-cli >/dev/null && sed -i "s#^  enabled: false                   \# set true on a machine with a DeepX NPU.*#  enabled: true#" config.yaml
  echo "  created config.yaml (edit it to add devices and projects, then: drishti reload)"
else echo "  existing config.yaml kept"; fi
cfg() { $PY -c "import yaml,os,sys; c=yaml.safe_load(open('config.yaml')); v=c
for k in sys.argv[1].split('.'): v=(v or {}).get(k)
print(os.path.expanduser(str(v)) if v is not None else '')" "$1"; }
VAULT="$(cfg paths.vault)"; REPOS="$(cfg paths.repos)"
[ "$(cfg voice.enabled)" = "True" ] || VOICE=0

if [ -n "$DATA" ]; then
  say "Restoring data from $DATA"
  [ ! -f "$DATA.sha256" ] || (cd "$(dirname "$DATA")" && sha256sum -c "$(basename "$DATA").sha256")
  T="$(mktemp -d)"; tar -C "$T" -xzf "$DATA"
  if [ -f "$VAULT/CLAUDE.md" ]; then warn "vault already exists at $VAULT: notes NOT overwritten (restored copy left in $T/data/Drishti-Vault)"
  else mkdir -p "$VAULT"; cp -a "$T/data/Drishti-Vault/." "$VAULT/"; echo "  vault restored → $VAULT"; fi
  mkdir -p state/hub
  [ -f state/drishti.db ] || { [ -f "$T/data/state/drishti.db" ] && cp "$T/data/state/drishti.db" state/ && echo "  run history database restored"; }
  [ -d "$T/data/state/hub" ] && cp -n "$T"/data/state/hub/*.json state/hub/ 2>/dev/null && echo "  hub runs restored" || true
  [ -f "$T/data/config.yaml" ] && cp -n "$T/data/config.yaml" "config.restored.yaml" && echo "  your old config saved as config.restored.yaml (compare, then copy what you need into config.yaml)"
fi

say "Vault → $VAULT"
mkdir -p "$VAULT" "$REPOS" models state
if [ ! -f "$VAULT/CLAUDE.md" ]; then cp -rn vault_template/. "$VAULT/"; echo "  scaffolded from vault_template/"; else echo "  existing vault kept"; fi
mkdir -p "$VAULT"/{raw/inbox,raw/conversations,raw/grills,wiki/projects,wiki/patterns,outputs} "$(cfg crew.workspace)"
mkdir -p "$VAULT/.obsidian/plugins/drishti"
cp obsidian-plugin/manifest.json obsidian-plugin/main.js "$VAULT/.obsidian/plugins/drishti/"
echo "  Obsidian plugin copied (optional: Settings → Community plugins → Drishti)"

say "Local models (Ollama, optional)"
if ! command -v ollama >/dev/null; then
  warn "Ollama not found: quick answers fall back to rules. Install: curl -fsSL https://ollama.com/install.sh | sh   then re-run this script."
else
  for m in "$(cfg router.router_model)" "$(cfg router.answer_model)" "$(cfg crew.sensitive.model)" "$(cfg crew.routes.embedding.model)"; do
    [ -n "$m" ] && [ "$m" != "None" ] && ollama pull "$m" || true; done
fi

if [ "$VOICE" = 1 ]; then
  say "Voice: faster-whisper + kokoro-onnx"
  "${PIP[@]}" -r requirements-voice.txt || warn "voice packages failed: re-run with --no-voice to skip"
  REL=https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0
  for f in "$(cfg voice.tts_model)" "$(cfg voice.tts_voices)"; do
    [ -f "models/$f" ] || curl -fL --progress-bar -o "models/$f" "$REL/$f" || warn "download failed: $f (grab it from $REL)"
  done
  echo "  whisper weights download on first use (model: $(cfg voice.stt_model))"
fi

say "Skills → Claude Code and Codex skill folders (symlinks; edit in $ROOT/skills)"
for d in "$HOME/.claude/skills" "$HOME/.codex/skills"; do
  mkdir -p "$d"
  for s in skills/*/; do n=$(basename "$s"); ln -sfn "$ROOT/skills/$n" "$d/$n"; done
done
echo "  linked $(ls -d skills/*/ | wc -l) skills"

say "Agent CLIs (log in once on each machine; logins are never packaged)"
for pair in "claude:@anthropic-ai/claude-code:claude" "agy:Antigravity (install from its vendor):agy" "codex:@openai/codex:codex login"; do
  b=${pair%%:*}; rest=${pair#*:}; pkg=${rest%%:*}; login=${rest#*:}
  if command -v "$b" >/dev/null; then echo "  ✔ $b $(command -v "$b")  (log in: $login)"; else warn "$b missing → npm install -g $pkg   then log in: $login"; fi
done

say "drishti command"
mkdir -p "$HOME/.local/bin"
cat > "$HOME/.local/bin/drishti" <<EOT
#!/usr/bin/env bash
exec "$ROOT/.venv/bin/python" "$ROOT/drishti.py" "\$@"
EOT
chmod +x "$HOME/.local/bin/drishti" drishti.py run.sh uninstall.sh backup-data.sh skills/*/scripts/* 2>/dev/null || true
case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) warn "add ~/.local/bin to PATH";; esac

if [ "$SERVICE" = 1 ] && systemctl --user show-environment >/dev/null 2>&1; then
  say "systemd user service"
  LIBS="$($PY -c 'import os,glob,site;print(":".join(sorted({os.path.dirname(p) for s in site.getsitepackages() for p in glob.glob(s+"/nvidia/*/lib/*.so*")})))' 2>/dev/null || true)"
  mkdir -p "$HOME/.config/systemd/user"
  sed -e "s#@ROOT@#$ROOT#g" -e "s#@PATH@#$PATH#g" -e "s#@LD@#${LIBS}#g" systemd/drishti.service > "$HOME/.config/systemd/user/drishti.service"
  systemctl --user daemon-reload
  systemctl --user enable --now drishti.service
  loginctl show-user "$USER" -p Linger 2>/dev/null | grep -q yes || warn "to keep Drishti (and scheduled skills) running after logout: sudo loginctl enable-linger $USER"
else
  warn "no systemd user session (or --no-service): start Drishti with ./run.sh"
fi

say "Doctor"
$PY drishti.py doctor || warn "fix the ✖ items above (a missing Ollama or agent login is fine to defer)"
echo; echo "Open http://$(cfg system.host):$(cfg system.port)   ·   guide: GUIDE.md   ·   remove: ./uninstall.sh"
