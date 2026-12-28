#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
PORT="${PORT:-5000}"
echo "Lexis i+1 disponivel em http://127.0.0.1:${PORT}"
exec python3 app.py
