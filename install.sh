#!/bin/sh
# One-click installer for Gemini Decision 2 Guardian (Antigravity Plugin)
# Usage:
#   ./install.sh                  # Install globally to ~/.gemini/config/plugins/decision-guardian
#   ./install.sh --workspace DIR  # Install into a project's <DIR>/.agents/plugins/decision-guardian
set -eu

SRC_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
TARGET_DIR="${HOME}/.gemini/config/plugins/decision-guardian"

if [ "${1:-}" = "--workspace" ]; then
  if [ -z "${2:-}" ]; then
    echo "Usage: ./install.sh --workspace <project-dir>" >&2
    exit 1
  fi
  TARGET_DIR="${2%/}/.agents/plugins/decision-guardian"
fi

echo "Installing decision-guardian -> ${TARGET_DIR}"
mkdir -p "${TARGET_DIR}"

# Copy distributable files while preserving existing .env and logs/ on upgrades
for item in plugin.json hooks.json config.json .env.example .gitignore LICENSE README.md README.zh-CN.md README.zh-TW.md install.sh rules scripts skills; do
  if [ -e "${SRC_DIR}/${item}" ]; then
    rm -rf "${TARGET_DIR:?}/${item}"
    cp -R "${SRC_DIR}/${item}" "${TARGET_DIR}/${item}"
  fi
done

find "${TARGET_DIR}" -name "__pycache__" -type d -exec rm -rf {} + 2>/dev/null || true
chmod +x "${TARGET_DIR}/scripts/run_guardian.sh" "${TARGET_DIR}/scripts/guardian.py" "${TARGET_DIR}/scripts/title_sync.py" "${TARGET_DIR}/scripts/guardian_report.py" "${TARGET_DIR}/install.sh" 2>/dev/null || true

if [ ! -f "${TARGET_DIR}/.env" ]; then
  cp "${TARGET_DIR}/.env.example" "${TARGET_DIR}/.env"
  chmod 600 "${TARGET_DIR}/.env"
  echo ""
  echo "Created ${TARGET_DIR}/.env (mode 0600)."
  echo "Next step: fill in GEMINI_API_KEY=... in ${TARGET_DIR}/.env (get a key at https://aistudio.google.com/api-keys)."
else
  chmod 600 "${TARGET_DIR}/.env"
  echo "Preserved existing ${TARGET_DIR}/.env (mode 0600)."
fi

echo "Done. Antigravity will auto-discover decision-guardian on the next turn."
