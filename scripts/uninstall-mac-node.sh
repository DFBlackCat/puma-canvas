#!/usr/bin/env bash
set -euo pipefail

# Managed uninstaller for the standalone PUMA Canvas macOS execution node.
# Removes only a directory carrying a valid .canvas-managed-runtime.json marker
# after explicit --confirm. Leaves Xcode, Homebrew, Appium, and personal Python untouched.

HOME_VAL="${HOME:-}"
DEFAULT_TARGET_DIR=""
if [[ -n "${HOME_VAL}" ]]; then
    DEFAULT_TARGET_DIR="${HOME_VAL}/.local/share/puma-canvas-node"
fi
TARGET_DIR="${DEFAULT_TARGET_DIR}"
CONFIRM=0
DRY_RUN=0
MARKER_NAME=".canvas-managed-runtime.json"

usage() {
    cat <<'EOF'
Usage: uninstall-mac-node.sh [options]

Options:
  --target-dir <dir>   Managed runtime directory (default: ~/.local/share/puma-canvas-node)
  --confirm            Explicitly authorise removal of the verified managed directory
  --dry-run            Show what would be removed without deleting anything
  --help               Show this help text
EOF
}

require_option_value() {
    local opt_name="$1"
    local remaining="$2"
    if [[ "${remaining}" -lt 2 ]]; then
        echo "Error: option ${opt_name} requires a value." >&2
        usage >&2
        exit 2
    fi
}

normalise_abs_path() {
    local raw="$1"
    local label="$2"
    if [[ -z "${raw}" || -z "${raw//[[:space:]]/}" ]]; then
        echo "Error: refusing empty or whitespace-only ${label}." >&2
        return 1
    fi
    case "${raw}" in
        *$'\n'*|*$'\r'*)
            echo "Error: refusing ${label} containing newline characters." >&2
            return 1
            ;;
    esac
    if [[ "${raw}" != /* ]]; then
        echo "Error: refusing relative ${label} (must be an absolute path): ${raw}" >&2
        return 1
    fi

    local rest="${raw}"
    local part=""
    local norm=""
    while [[ -n "${rest}" ]]; do
        rest="${rest#/}"
        [[ -z "${rest}" ]] && break
        if [[ "${rest}" == */* ]]; then
            part="${rest%%/*}"
            rest="${rest#*/}"
        else
            part="${rest}"
            rest=""
        fi
        if [[ "${part}" == "." || "${part}" == ".." ]]; then
            echo "Error: refusing ${label} containing dot segment (${part}): ${raw}" >&2
            return 1
        fi
        norm="${norm}/${part}"
    done
    if [[ -z "${norm}" ]]; then
        norm="/"
    fi
    printf '%s' "${norm}"
}

is_macos_canonical_symlink() {
    local p="$1"
    if [[ "$(uname -s)" != "Darwin" ]]; then
        return 1
    fi
    case "${p}" in
        /var|/tmp|/etc)
            local link_target=""
            link_target="$(readlink "${p}" 2>/dev/null || true)"
            local expected="${p#/}"
            if [[ "${link_target}" == "private/${expected}" || "${link_target}" == "/private/${expected}" ]]; then
                return 0
            fi
            ;;
    esac
    return 1
}

check_no_symlink_escape() {
    local full_path="$1"
    local rest="${full_path}"
    local part=""
    local cur=""
    while [[ -n "${rest}" ]]; do
        rest="${rest#/}"
        [[ -z "${rest}" ]] && break
        if [[ "${rest}" == */* ]]; then
            part="${rest%%/*}"
            rest="${rest#*/}"
        else
            part="${rest}"
            rest=""
        fi
        cur="${cur}/${part}"
        if [[ -L "${cur}" ]]; then
            if [[ "${cur}" == "${full_path}" ]]; then
                echo "Error: refusing to remove symlink target: ${full_path}" >&2
                return 1
            fi
            if ! is_macos_canonical_symlink "${cur}"; then
                echo "Error: refusing symlink escape in target parent path: ${cur}" >&2
                return 1
            fi
        fi
    done
    return 0
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --target-dir)
            require_option_value "$1" "$#"
            TARGET_DIR="$2"
            shift 2
            ;;
        --confirm)
            CONFIRM=1
            shift
            ;;
        --dry-run)
            DRY_RUN=1
            shift
            ;;
        --help|-h)
            usage
            exit 0
            ;;
        *)
            echo "Error: unknown argument: $1" >&2
            usage >&2
            exit 2
            ;;
    esac
done

TARGET_DIR="$(normalise_abs_path "${TARGET_DIR}" "target directory")" || exit 1

NORM_HOME=""
if [[ -n "${HOME_VAL}" && "${HOME_VAL}" == /* ]]; then
    NORM_HOME="$(normalise_abs_path "${HOME_VAL}" "HOME" 2>/dev/null || true)"
fi

if [[ "${TARGET_DIR}" == "/" ]]; then
    echo "Error: refusing dangerous target directory: ${TARGET_DIR}" >&2
    exit 1
fi
if [[ -n "${NORM_HOME}" && "${TARGET_DIR}" == "${NORM_HOME}" ]]; then
    echo "Error: refusing dangerous target directory matching HOME: ${TARGET_DIR}" >&2
    exit 1
fi

check_no_symlink_escape "${TARGET_DIR}" || exit 1

if [[ ! -e "${TARGET_DIR}" ]]; then
    echo "Error: target directory does not exist: ${TARGET_DIR}" >&2
    exit 1
fi

if [[ ! -d "${TARGET_DIR}" ]]; then
    echo "Error: target path is not a directory: ${TARGET_DIR}" >&2
    exit 1
fi

MARKER_PATH="${TARGET_DIR}/${MARKER_NAME}"
if [[ ! -f "${MARKER_PATH}" || -L "${MARKER_PATH}" ]]; then
    echo "Error: refusing to remove unmanaged directory lacking ${MARKER_NAME}: ${TARGET_DIR}" >&2
    exit 1
fi

# Prefer python3.12 for marker validation; allow python3 so recovery still works on hosts with newer Python.
VALIDATOR_PY=""
for cand in python3.12 python3; do
    if command -v "${cand}" >/dev/null 2>&1; then
        cand_path="$(command -v "${cand}")"
        if "${cand_path}" -I -c 'import json' >/dev/null 2>&1; then
            VALIDATOR_PY="${cand_path}"
            break
        fi
    fi
done
if [[ -z "${VALIDATOR_PY}" ]]; then
    echo "Error: python3.12 or python3 is required to validate ${MARKER_NAME} before removal." >&2
    exit 1
fi

BACKUP_NAME="$("${VALIDATOR_PY}" -I -c '
import json, sys
with open(sys.argv[1], "r", encoding="utf-8") as fh:
    data = json.load(fh)
if data.get("schema_version") != "canvas.runtime/1" or data.get("managed_by") != "puma_canvas.runtime_manager":
    raise SystemExit(1)
b = data.get("previous_backup_dir_name")
if isinstance(b, str) and b and "/" not in b and "\\" not in b and ".." not in b:
    print(b)
' "${MARKER_PATH}")" || {
    echo "Error: ${MARKER_PATH} failed schema validation; refusing removal." >&2
    exit 1
}

TARGET_PARENT="$(dirname -- "${TARGET_DIR}")"
RETAINED_BACKUP=""
if [[ -n "${BACKUP_NAME}" ]]; then
    CAND_BACKUP="${TARGET_PARENT}/${BACKUP_NAME}"
    if [[ -e "${CAND_BACKUP}" ]]; then
        RETAINED_BACKUP="${CAND_BACKUP}"
    fi
fi

if [[ "${DRY_RUN}" -eq 1 ]]; then
    echo "Dry run: would remove managed runtime directory: ${TARGET_DIR}"
    if [[ -n "${RETAINED_BACKUP}" ]]; then
        echo "Dry run: retained sibling backup would remain untouched: ${RETAINED_BACKUP}"
    fi
    echo "Xcode, Homebrew, Appium, and personal Python installations are never modified."
    exit 0
fi

if [[ "${CONFIRM}" -ne 1 ]]; then
    echo "Error: explicit --confirm is required to remove ${TARGET_DIR} (or pass --dry-run)." >&2
    exit 2
fi

if [[ ! -w "${TARGET_PARENT}" || ! -x "${TARGET_PARENT}" ]]; then
    echo "Error: target parent directory is read-only or not writable: ${TARGET_PARENT}." >&2
    exit 1
fi
if [[ ! -w "${TARGET_DIR}" || ! -x "${TARGET_DIR}" ]]; then
    echo "Error: target directory is read-only or not writable: ${TARGET_DIR}." >&2
    exit 1
fi

rm -rf -- "${TARGET_DIR}"
echo "Removed managed PUMA Canvas macOS node directory: ${TARGET_DIR}"
if [[ -n "${RETAINED_BACKUP}" ]]; then
    echo "Retained sibling backup left untouched: ${RETAINED_BACKUP}"
fi
echo "Xcode, Homebrew, Appium, and personal Python installations were not modified."
