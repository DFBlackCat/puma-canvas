#!/usr/bin/env bash
set -euo pipefail

# Finder double-click launcher for PUMA Canvas macOS launch helper.
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"

HAS_DATA_DIR=0
for arg in "$@"; do
    case "${arg}" in
        --) break ;;
        --data-dir|--data-dir=*)
            HAS_DATA_DIR=1
            break
            ;;
    esac
done

DEFAULT_DATA_DIR=""
if [[ "${HAS_DATA_DIR}" -eq 0 && -f "${SCRIPT_DIR}/VERSION" ]]; then
    RAW_VER="$(tr -d '\r\n' < "${SCRIPT_DIR}/VERSION" | sed 's/^[[:space:]]*//;s/[[:space:]]*$//')"
    DATA_TAG="$(printf '%s' "${RAW_VER}" | sed -n 's/.*-\([Rr][Cc]\)\.\{0,1\}\([0-9][0-9]*\).*/\1\2/p' | tr '[:upper:]' '[:lower:]')"
    if [[ -z "${DATA_TAG}" ]]; then
        DATA_TAG="$(printf '%s' "${RAW_VER}" | tr '[:upper:]' '[:lower:]' | sed 's/[^a-z0-9._-]/-/g;s/--*/-/g;s/^-//;s/-$//')"
    fi
    if [[ -n "${DATA_TAG}" ]]; then
        PARENT_DIR="$(cd -- "${SCRIPT_DIR}/.." && pwd -P)"
        DEFAULT_DATA_DIR="${PARENT_DIR}/canvas-${DATA_TAG}-data"
    fi
fi

if [[ -t 0 && -t 1 ]]; then
    STATUS=0
    if [[ -n "${DEFAULT_DATA_DIR}" ]]; then
        bash "${SCRIPT_DIR}/scripts/mac_launch_rc4.sh" --data-dir "${DEFAULT_DATA_DIR}" "$@" || STATUS=$?
    else
        bash "${SCRIPT_DIR}/scripts/mac_launch_rc4.sh" "$@" || STATUS=$?
    fi
    printf '\nPress Enter to close this window...'
    read -r _ || true
    exit "${STATUS}"
fi

if [[ -n "${DEFAULT_DATA_DIR}" ]]; then
    exec bash "${SCRIPT_DIR}/scripts/mac_launch_rc4.sh" --data-dir "${DEFAULT_DATA_DIR}" "$@"
fi
exec bash "${SCRIPT_DIR}/scripts/mac_launch_rc4.sh" "$@"
