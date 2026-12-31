#!/usr/bin/env bash
set -euo pipefail

# Finder double-click launcher for PUMA Canvas macOS RC4 helper.
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"

if [[ -t 0 && -t 1 ]]; then
    STATUS=0
    bash "${SCRIPT_DIR}/scripts/mac_launch_rc4.sh" "$@" || STATUS=$?
    printf '\nPress Enter to close this window...'
    read -r _ || true
    exit "${STATUS}"
fi

exec bash "${SCRIPT_DIR}/scripts/mac_launch_rc4.sh" "$@"
