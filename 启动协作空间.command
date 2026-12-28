#!/bin/bash
set -eu
cd "$(dirname "$0")"
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
if ! command -v codex >/dev/null 2>&1; then
  for path in "$HOME"/.nvm/versions/node/*/bin; do
    if [ -x "$path/codex" ]; then export PATH="$path:$PATH"; fi
  done
fi
exec /usr/bin/python3 -B desktop.py
