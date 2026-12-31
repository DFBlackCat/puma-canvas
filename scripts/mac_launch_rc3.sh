#!/usr/bin/env bash
set -euo pipefail

# PUMA Canvas 0.9.0-rc.3 macOS update and launch helper (Bash 3.2 compatible).
# Never runs git pull, never overwrites puma/, never modifies an RC2 data profile,
# and never overwrites a non-empty RC3 data profile.

PINNED_PUMA_COMMIT="2692ddc896c624d12ea8f8c877948992375cb877"
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
REPO_ROOT="$(cd -- "${SCRIPT_DIR}/.." && pwd -P)"
PARENT_DIR="$(cd -- "${REPO_ROOT}/.." && pwd -P)"

DEFAULT_RESEARCH_ROOT="${PARENT_DIR}"
if [[ ! -f "${DEFAULT_RESEARCH_ROOT}/docs/puma_app_capabilities.json" && -f "${REPO_ROOT}/docs/puma_app_capabilities.json" ]]; then
    DEFAULT_RESEARCH_ROOT="${REPO_ROOT}"
fi

RESEARCH_ROOT="${PUMA_RESEARCH_ROOT:-${DEFAULT_RESEARCH_ROOT}}"
DATA_DIR="${PARENT_DIR}/canvas-rc3-data"
IMPORT_RC2_DIR=""
IMPORT_RC2_EXPLICIT=0
DEFAULT_RC2_DIR="${PARENT_DIR}/canvas-rc2-data"
PORT="0"
NO_BROWSER=0
CHECK_ONLY=0
APPIUM_URL="${PUMA_APPIUM_URL:-http://127.0.0.1:4723}"
PYTHON_BIN=""
PYTHON_DESC=""
PYTHON_PUMA_VER=""
BLOCKERS=0

usage() {
    cat <<'EOF'
Usage: mac_launch_rc3.sh [options]

Options:
  --check-only             Run read-only preflight checks and exit without launching.
  --data-dir <path>        Separate RC3 data directory (default: ../canvas-rc3-data).
  --research-root <path>   Root containing docs/puma_app_capabilities.json.
  --import-rc2-data <dir>  Copy an existing RC2 data profile into an empty RC3 --data-dir
                           without modifying the RC2 directory.
  --port <n>               Loopback port (0-65535; default: 0 auto-select).
  --no-browser             Pass --no-browser to server.py.
  --help, -h               Show this help text.
EOF
}

require_arg() {
    local opt_name="$1"
    local remaining="$2"
    if [[ "${remaining}" -lt 2 ]]; then
        printf 'Error: option %s requires a value.\n' "${opt_name}" >&2
        usage >&2
        exit 2
    fi
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --check-only)
            CHECK_ONLY=1
            shift
            ;;
        --data-dir)
            require_arg "$1" "$#"
            DATA_DIR="$2"
            shift 2
            ;;
        --research-root)
            require_arg "$1" "$#"
            RESEARCH_ROOT="$2"
            shift 2
            ;;
        --import-rc2-data)
            require_arg "$1" "$#"
            IMPORT_RC2_DIR="$2"
            IMPORT_RC2_EXPLICIT=1
            shift 2
            ;;
        --port)
            require_arg "$1" "$#"
            PORT="$2"
            shift 2
            ;;
        --no-browser)
            NO_BROWSER=1
            shift
            ;;
        --help|-h)
            usage
            exit 0
            ;;
        *)
            printf 'Error: unknown option: %s\n' "$1" >&2
            usage >&2
            exit 2
            ;;
    esac
done

case "${PORT}" in
    ''|*[!0-9]*)
        printf 'Error: --port must be an integer from 0 to 65535 (got %s).\n' "${PORT}" >&2
        exit 2
        ;;
esac
if [[ "${PORT}" -lt 0 || "${PORT}" -gt 65535 ]]; then
    printf 'Error: --port must be an integer from 0 to 65535 (got %s).\n' "${PORT}" >&2
    exit 2
fi

resolve_abs_dir_if_exists() {
    local target="$1"
    if [[ -d "${target}" ]]; then
        (cd -- "${target}" && pwd -P)
    else
        printf '%s' "${target}"
    fi
}

is_dir_non_empty() {
    local target="$1"
    if [[ ! -d "${target}" ]]; then
        return 1
    fi
    local listing=""
    listing="$(ls -A -- "${target}" 2>/dev/null || true)"
    [[ -n "${listing}" ]]
}

record_blocker() {
    local title="$1"
    local repair="$2"
    BLOCKERS=$((BLOCKERS + 1))
    printf '[BLOCK] %s\n' "${title}"
    printf '        Repair: %s\n' "${repair}"
}

printf '=== PUMA Canvas macOS Launch Helper ===\n'
printf 'Repository: %s\n' "${REPO_ROOT}"

# 1. Canvas VERSION and git revision (read-only; never runs git pull).
CANVAS_VERSION="missing"
if [[ -f "${REPO_ROOT}/VERSION" ]]; then
    CANVAS_VERSION="$(tr -d '\r\n' < "${REPO_ROOT}/VERSION")"
    printf '[OK]    Canvas VERSION: %s\n' "${CANVAS_VERSION}"
else
    record_blocker \
        "Missing VERSION file at ${REPO_ROOT}/VERSION" \
        "Extract or clone the complete PUMA Canvas release checkout."
fi

CANVAS_REV="unavailable (no .git or git missing)"
if [[ -d "${REPO_ROOT}/.git" ]] && command -v git >/dev/null 2>&1; then
    if raw_rev="$(git -C "${REPO_ROOT}" rev-parse HEAD 2>/dev/null)"; then
        CANVAS_REV="${raw_rev}"
    fi
fi
printf '[INFO]  Canvas git revision: %s\n' "${CANVAS_REV}"

# 2. Managed Python interpreter check (avoids letting a broken PATH Python block a healthy venv).
probe_python_candidate() {
    local cand="$1"
    local label="$2"
    [[ -n "${cand}" && -x "${cand}" ]] || return 1
    local out=""
    if out="$("${cand}" -c 'import importlib.metadata, plistlib, puma; print(importlib.metadata.version("pumapy"))' 2>/dev/null)"; then
        if [[ "${out}" != "7.1.0" ]]; then
            printf '[WARN]  Skipping Python (%s): %s has pumapy %s (expected 7.1.0).\n' "${label}" "${cand}" "${out}"
            return 1
        fi
        PYTHON_BIN="${cand}"
        PYTHON_DESC="${label}"
        PYTHON_PUMA_VER="${out}"
        return 0
    fi
    return 1
}

PY_CAND_LIST=""
add_py_candidate() {
    local path="$1"
    local label="$2"
    if [[ -n "${path}" ]]; then
        if [[ -z "${PY_CAND_LIST}" ]]; then
            PY_CAND_LIST="${label}|${path}"
        else
            PY_CAND_LIST="${PY_CAND_LIST}"$'\n'"${label}|${path}"
        fi
    fi
}

if [[ -n "${PUMA_PYTHON:-}" ]]; then
    add_py_candidate "${PUMA_PYTHON}" "PUMA_PYTHON"
fi
add_py_candidate "${REPO_ROOT}/.venv/bin/python" "repo .venv"
add_py_candidate "${REPO_ROOT}/puma/.venv/bin/python" "repo puma/.venv"
if [[ -n "${HOME:-}" ]]; then
    add_py_candidate "${HOME}/.local/share/puma-canvas-node/.venv/bin/python" "managed mac-node .venv"
fi
if [[ "${RESEARCH_ROOT}" != "${REPO_ROOT}" ]]; then
    add_py_candidate "${RESEARCH_ROOT}/puma/.venv/bin/python" "research-root puma/.venv"
fi

OLD_IFS="${IFS}"
IFS=$'\n'
for entry in ${PY_CAND_LIST}; do
    IFS="${OLD_IFS}"
    cand_label="${entry%%|*}"
    cand_path="${entry#*|}"
    if probe_python_candidate "${cand_path}" "${cand_label}"; then
        break
    fi
done
IFS="${OLD_IFS}"

if [[ -n "${PYTHON_BIN}" ]]; then
    printf '[OK]    Python (%s): %s (plistlib + puma/pumapy %s OK)\n' "${PYTHON_DESC}" "${PYTHON_BIN}" "${PYTHON_PUMA_VER}"
else
    record_blocker \
        "No healthy managed Python interpreter found (checked PUMA_PYTHON, repo .venv, repo puma/.venv, ~/.local/share/puma-canvas-node/.venv)." \
        "Provision the managed venv (or set PUMA_PYTHON to a Python with working plistlib and pumapy==7.1.0), then re-run --check-only."
fi

# 3. Upstream pinned puma/ checkout (never overwrites an existing directory).
PUMA_DIR=""
if [[ -d "${REPO_ROOT}/puma" ]]; then
    PUMA_DIR="${REPO_ROOT}/puma"
elif [[ -d "${RESEARCH_ROOT}/puma" ]]; then
    PUMA_DIR="${RESEARCH_ROOT}/puma"
fi

if [[ -z "${PUMA_DIR}" ]]; then
    record_blocker \
        "Upstream puma/ checkout is missing (expected ${REPO_ROOT}/puma or ${RESEARCH_ROOT}/puma)." \
        "Clone the pinned upstream puma repository at commit ${PINNED_PUMA_COMMIT} into ${RESEARCH_ROOT}/puma (do not overwrite existing data)."
else
    if ! command -v git >/dev/null 2>&1; then
        record_blocker \
            "git is unavailable; cannot verify upstream puma/ commit in ${PUMA_DIR}." \
            "Install Xcode Command Line Tools (xcode-select --install) and re-run --check-only."
    else
        PUMA_HEAD="$(git -C "${PUMA_DIR}" rev-parse HEAD 2>/dev/null || true)"
        if [[ -z "${PUMA_HEAD}" ]]; then
            record_blocker \
                "Upstream puma/ directory exists (${PUMA_DIR}) but is not a readable git checkout." \
                "Inspect ${PUMA_DIR} manually and clone pinned commit ${PINNED_PUMA_COMMIT} into a clean sibling folder before updating PUMA_RESEARCH_ROOT."
        elif [[ "${PUMA_HEAD}" != "${PINNED_PUMA_COMMIT}" ]]; then
            record_blocker \
                "Upstream puma/ commit mismatch at ${PUMA_DIR}: found ${PUMA_HEAD}, expected ${PINNED_PUMA_COMMIT}." \
                "Keep ${PUMA_DIR} intact, or check out pinned commit ${PINNED_PUMA_COMMIT} in a fresh clone: git clone <upstream-puma-url> puma-pinned && git -C puma-pinned checkout ${PINNED_PUMA_COMMIT}"
        else
            printf '[OK]    Upstream puma/ commit: %s (%s)\n' "${PUMA_HEAD}" "${PUMA_DIR}"
        fi
    fi
fi

# 4. Capability register docs/puma_app_capabilities.json presence.
CAP_JSON=""
if [[ -f "${RESEARCH_ROOT}/docs/puma_app_capabilities.json" ]]; then
    CAP_JSON="${RESEARCH_ROOT}/docs/puma_app_capabilities.json"
elif [[ -f "${REPO_ROOT}/docs/puma_app_capabilities.json" ]]; then
    CAP_JSON="${REPO_ROOT}/docs/puma_app_capabilities.json"
fi

if [[ -n "${CAP_JSON}" ]]; then
    printf '[OK]    Capability register: %s\n' "${CAP_JSON}"
else
    record_blocker \
        "Missing docs/puma_app_capabilities.json under ${RESEARCH_ROOT} or ${REPO_ROOT}." \
        "Pass --research-root <dir> pointing to the directory containing docs/puma_app_capabilities.json."
fi

# 5. Appium /status reachability (informational only; never starts or kills Appium).
APPIUM_BASE="${APPIUM_URL%/}"
if command -v curl >/dev/null 2>&1; then
    if curl -fsS --max-time 3 "${APPIUM_BASE}/status" >/dev/null 2>&1; then
        printf '[OK]    Appium /status reachable at %s\n' "${APPIUM_BASE}"
    else
        printf '[WARN]  Appium is not reachable at %s/status.\n' "${APPIUM_BASE}"
        printf '        Note: Live iOS runs need Appium running (start with: appium --port 4723).\n'
        printf '        WebDriverAgent starts on demand on ports 8200-8999 when a session opens.\n'
    fi
else
    printf '[WARN]  curl not found; skipped Appium /status probe for %s.\n' "${APPIUM_BASE}"
fi

# 6. Separate RC3 data profile and safe RC2 import guidance / copy.
printf '[INFO]  RC3 data directory: %s\n' "${DATA_DIR}"
ROLLBACK_SRC="${DEFAULT_RC2_DIR}"
if [[ "${IMPORT_RC2_EXPLICIT}" -eq 1 && -n "${IMPORT_RC2_DIR}" ]]; then
    ROLLBACK_SRC="${IMPORT_RC2_DIR}"
fi

if [[ "${IMPORT_RC2_EXPLICIT}" -eq 1 ]]; then
    if [[ -z "${IMPORT_RC2_DIR}" || ! -d "${IMPORT_RC2_DIR}" ]]; then
        record_blocker \
            "RC2 import source directory not found: ${IMPORT_RC2_DIR}" \
            "Pass an existing RC2 data directory to --import-rc2-data <dir>, or omit the flag to start a fresh RC3 profile."
    else
        ABS_SRC="$(resolve_abs_dir_if_exists "${IMPORT_RC2_DIR}")"
        ABS_DST="$(resolve_abs_dir_if_exists "${DATA_DIR}")"
        if [[ "${ABS_SRC}" == "${ABS_DST}" ]]; then
            record_blocker \
                "Refusing to import RC2 profile onto itself (${ABS_SRC})." \
                "Choose a separate RC3 --data-dir (default: ${PARENT_DIR}/canvas-rc3-data)."
        elif is_dir_non_empty "${DATA_DIR}"; then
            printf '[SKIP]  RC3 data directory is already populated (%s); refusing to overwrite.\n' "${DATA_DIR}"
            printf '        RC2 source left untouched at: %s\n' "${IMPORT_RC2_DIR}"
        elif [[ "${CHECK_ONLY}" -eq 1 ]]; then
            printf '[INFO]  Check-only mode: would copy RC2 data from %s into empty %s (source untouched).\n' "${IMPORT_RC2_DIR}" "${DATA_DIR}"
        else
            mkdir -p -- "${DATA_DIR}"
            cp -R -- "${IMPORT_RC2_DIR}/." "${DATA_DIR}/"
            printf '[OK]    Copied RC2 profile into RC3 directory (RC2 source untouched): %s -> %s\n' "${IMPORT_RC2_DIR}" "${DATA_DIR}"
        fi
    fi
elif [[ -d "${DEFAULT_RC2_DIR}" ]]; then
    printf '[INFO]  Detected existing RC2 data profile at: %s\n' "${DEFAULT_RC2_DIR}"
    if is_dir_non_empty "${DATA_DIR}"; then
        printf '        RC3 data directory is already populated; leaving both profiles separate.\n'
    else
        printf '        To copy RC2 data into RC3 without modifying RC2, re-run with:\n'
        printf '        --import-rc2-data "%s"\n' "${DEFAULT_RC2_DIR}"
    fi
fi

printf '[INFO]  Rollback to RC2: stop this server and launch your RC2 checkout with --data-dir "%s"\n' "${ROLLBACK_SRC}"

if [[ "${BLOCKERS}" -gt 0 ]]; then
    printf '\nPreflight failed with %d blocker(s). Fix the items above and re-run.\n' "${BLOCKERS}" >&2
    exit 1
fi

if [[ "${CHECK_ONLY}" -eq 1 ]]; then
    printf '\nPreflight passed (--check-only); ready to launch PUMA Canvas %s.\n' "${CANVAS_VERSION}"
    exit 0
fi

export PUMA_RESEARCH_ROOT="${RESEARCH_ROOT}"
export PUMA_MAP_OFFLINE="1"
export PYTHONNOUSERSITE="1"
export PYTHONUTF8="1"

if [[ ! -f "${REPO_ROOT}/server.py" ]]; then
    record_blocker \
        "Missing server.py at ${REPO_ROOT}/server.py" \
        "Restore the full PUMA Canvas checkout before launching."
    exit 1
fi

mkdir -p -- "${DATA_DIR}"

if [[ "${NO_BROWSER}" -eq 1 ]]; then
    exec "${PYTHON_BIN}" "${REPO_ROOT}/server.py" --data-dir "${DATA_DIR}" --port "${PORT}" --no-browser
else
    exec "${PYTHON_BIN}" "${REPO_ROOT}/server.py" --data-dir "${DATA_DIR}" --port "${PORT}"
fi
