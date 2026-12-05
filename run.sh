#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"
export OLLAMA_MODELS="$PWD/.ollama/models"
ollama_pid=""

cleanup() {
  if [[ -n "$ollama_pid" ]]; then
    kill "$ollama_pid" 2>/dev/null || true
  fi
}
trap cleanup EXIT INT TERM

if ! curl -fsS http://127.0.0.1:11434/api/version >/dev/null; then
  .local/bin/ollama serve > /tmp/silentsos-ollama.log 2>&1 &
  ollama_pid=$!
  for _ in {1..20}; do
    curl -fsS http://127.0.0.1:11434/api/version >/dev/null && break
    sleep 0.25
  done
fi

.venv/bin/uvicorn app:app --host 127.0.0.1 --port 8000
