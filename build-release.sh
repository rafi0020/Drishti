#!/usr/bin/env bash
# Build the distributable: drishti-<version>.tar.gz (code only: no state, vault, venv, models, logins or your config)
set -euo pipefail
cd "$(dirname "$0")"
V="$(cat VERSION)"; OUT="${1:-$PWD/dist}"; mkdir -p "$OUT"
tar --transform "s#^\.#drishti-$V#" -czf "$OUT/drishti-$V.tar.gz" \
  --exclude=./.venv --exclude=./state --exclude=./models --exclude=./workspace --exclude=./dist --exclude=./config.yaml --exclude=./config.restored.yaml \
  --exclude=./.git --exclude=./.agents --exclude=./.aws --exclude=./.codex --exclude='__pycache__' --exclude=.pytest_cache --exclude=.ruff_cache \
  --exclude='./drishti-data-*' --exclude=./wheels --exclude=./crews/cvae/workspace --exclude=./crews/cvae/.chroma --exclude=.hallmark \
  .
( cd "$OUT" && sha256sum "drishti-$V.tar.gz" > "drishti-$V.tar.gz.sha256" )
echo "Built $OUT/drishti-$V.tar.gz ($(du -h "$OUT/drishti-$V.tar.gz" | cut -f1))"
