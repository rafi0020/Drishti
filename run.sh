#!/usr/bin/env bash
# Run Drishti in the foreground (no systemd needed): ./run.sh   then open the printed address.
cd "$(dirname "$0")"
[ -x .venv/bin/python ] || { echo "Not installed yet: run ./install.sh first"; exit 1; }
exec .venv/bin/python drishti.py serve
