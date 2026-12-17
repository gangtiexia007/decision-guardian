#!/bin/sh
# Portable entrypoint for Decision Guardian hooks (macOS Apple Silicon / Intel / Linux)
set -eu

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)

PYTHON_BIN=""
for cand in /opt/homebrew/bin/python3 /usr/local/bin/python3 /usr/bin/python3; do
  if [ -x "$cand" ]; then
    PYTHON_BIN="$cand"
    break
  fi
done

if [ -z "$PYTHON_BIN" ]; then
  if command -v python3 >/dev/null 2>&1; then
    PYTHON_BIN=$(command -v python3)
  elif command -v python >/dev/null 2>&1; then
    PYTHON_BIN=$(command -v python)
  else
    # Fail-open if Python is completely absent on the host
    case "${2:-}" in
      stop) printf '%s\n' '{"decision":"stop"}' ;;
      pre-tool-use) printf '%s\n' '{"decision":"allow"}' ;;
      *) printf '%s\n' '{}' ;;
    esac
    exit 0
  fi
fi

exec "$PYTHON_BIN" -X utf8 "$SCRIPT_DIR/guardian.py" "$@"
