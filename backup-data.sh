#!/usr/bin/env bash
# Pack your data (notes, run history, config) into one archive you can restore on any machine with: ./install.sh --data FILE
# Secrets are checked first; the build pass and agent logins are never included.
set -euo pipefail
cd "$(dirname "$0")"; ROOT="$(pwd)"
OUT="${1:-$ROOT/drishti-data-$(date +%Y%m%d).tar.gz}"
VAULT="$(.venv/bin/python -c "import yaml,os;c=yaml.safe_load(open('config.yaml'));print(os.path.expanduser(c['paths']['vault']))")"
.venv/bin/python - <<PY
import sys; sys.path.insert(0, "$ROOT")
import drishti
hits = drishti.secrets_scan()
if hits: print("Secrets found in the vault; fix these first:"); [print(" ", h) for h in hits]; sys.exit(1)
PY
STAGE="$(mktemp -d)"; trap 'rm -rf "$STAGE"' EXIT
mkdir -p "$STAGE/data/state"
cp -a "$VAULT" "$STAGE/data/Drishti-Vault"
rm -rf "$STAGE"/data/Drishti-Vault/.obsidian/workspace* 2>/dev/null || true
[ -d state/hub ] && cp -a state/hub "$STAGE/data/state/hub"
if [ -f state/drishti.db ]; then sqlite3 state/drishti.db ".backup '$STAGE/data/state/drishti.db'" 2>/dev/null || cp state/drishti.db "$STAGE/data/state/"; fi
cp config.yaml "$STAGE/data/config.yaml"
tar -C "$STAGE" -czf "$OUT" data
( cd "$(dirname "$OUT")" && sha256sum "$(basename "$OUT")" > "$(basename "$OUT").sha256" )
echo "Wrote $OUT ($(du -h "$OUT" | cut -f1))"
