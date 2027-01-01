#!/usr/bin/env bash
set -euo pipefail

# PUMA Canvas 0.9.0-rc.4 macOS update and launch helper (Bash 3.2 compatible).
# Never runs git pull, never overwrites puma/, never modifies an RC2 or RC3 data profile,
# never carries active remembered version exceptions across profiles, and verifies that
# puma_canvas resolves inside this RC4 repository before launch.

PINNED_PUMA_COMMIT="2692ddc896c624d12ea8f8c877948992375cb877"
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
REPO_ROOT="$(cd -- "${SCRIPT_DIR}/.." && pwd -P)"
PARENT_DIR="$(cd -- "${REPO_ROOT}/.." && pwd -P)"

DEFAULT_RESEARCH_ROOT="${PARENT_DIR}"
if [[ ! -f "${DEFAULT_RESEARCH_ROOT}/docs/puma_app_capabilities.json" && -f "${REPO_ROOT}/docs/puma_app_capabilities.json" ]]; then
    DEFAULT_RESEARCH_ROOT="${REPO_ROOT}"
fi

RESEARCH_ROOT="${PUMA_RESEARCH_ROOT:-${DEFAULT_RESEARCH_ROOT}}"
DATA_DIR="${PARENT_DIR}/canvas-rc4-data"
IMPORT_SRC_DIR=""
IMPORT_SRC_LABEL=""
IMPORT_EXPLICIT=0
DEFAULT_RC3_DIR="${PARENT_DIR}/canvas-rc3-data"
DEFAULT_RC2_DIR="${PARENT_DIR}/canvas-rc2-data"
PORT="0"
NO_BROWSER=0
CHECK_ONLY=0
APPIUM_URL="${PUMA_APPIUM_URL:-http://127.0.0.1:4723}"
PYTHON_BIN=""
PYTHON_DESC=""
PYTHON_PUMA_VER=""
RESOLVED_MODULE_PATH=""
RESOLVED_SERVER_PATH=""
BLOCKERS=0

usage() {
    cat <<'EOF'
Usage: mac_launch_rc4.sh [options]

Options:
  --check-only             Run read-only preflight checks and exit without launching.
  --data-dir <path>        Separate data directory (direct invocation defaults to
                           ../canvas-rc4-data; Start-Canvas-Mac.command passes a
                           version-isolated directory such as ../canvas-rc7-data).
  --research-root <path>   Root containing docs/puma_app_capabilities.json.
  --import-rc3-data <dir>  Copy an existing RC3 data profile into an empty RC4 --data-dir
                           without modifying RC3 and purge saved local_version_exceptions.
  --import-rc2-data <dir>  Copy an existing RC2 data profile into an empty RC4 --data-dir
                           without modifying RC2 and purge saved local_version_exceptions.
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
        --import-rc3-data)
            require_arg "$1" "$#"
            if [[ "${IMPORT_EXPLICIT}" -eq 1 ]]; then
                printf 'Error: specify only one of --import-rc3-data or --import-rc2-data.\n' >&2
                exit 2
            fi
            IMPORT_SRC_DIR="$2"
            IMPORT_SRC_LABEL="RC3"
            IMPORT_EXPLICIT=1
            shift 2
            ;;
        --import-rc2-data)
            require_arg "$1" "$#"
            if [[ "${IMPORT_EXPLICIT}" -eq 1 ]]; then
                printf 'Error: specify only one of --import-rc3-data or --import-rc2-data.\n' >&2
                exit 2
            fi
            IMPORT_SRC_DIR="$2"
            IMPORT_SRC_LABEL="RC2"
            IMPORT_EXPLICIT=1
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

printf '=== PUMA Canvas macOS Launch Helper (RC4) ===\n'
printf 'Repository: %s\n' "${REPO_ROOT}"

# Always prepend REPO_ROOT to PYTHONPATH before probing or launching Python so
# reusing an older RC2/RC3 virtualenv never imports stale puma_canvas modules.
export PYTHONPATH="${REPO_ROOT}${PYTHONPATH:+:${PYTHONPATH}}"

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
    add_py_candidate "${HOME}/.local/share/puma-canvas-node/venv/bin/python" "managed mac-node venv"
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

# 2b. Verify puma_canvas resolves inside REPO_ROOT (never inside RC2/RC3 or site-packages).
if [[ ! -f "${REPO_ROOT}/server.py" ]]; then
    record_blocker \
        "Missing server.py at ${REPO_ROOT}/server.py" \
        "Restore the full PUMA Canvas checkout before launching."
elif [[ -n "${PYTHON_BIN}" ]]; then
    MOD_CHECK_OUT=""
    MOD_CHECK_RC=0
    MOD_CHECK_OUT="$(
        "${PYTHON_BIN}" - "${REPO_ROOT}" <<'PY' 2>&1
import os
import sys
from pathlib import Path

repo_root = Path(sys.argv[1]).resolve()
cwd_resolved = Path.cwd().resolve()
if sys.path:
    first = sys.path[0]
    try:
        if first == "" or Path(first).resolve() == cwd_resolved:
            sys.path.pop(0)
    except OSError:
        pass
import puma_canvas

mod_path = Path(puma_canvas.__file__).resolve()
server_path = (repo_root / "server.py").resolve()
print("MODULE=" + str(mod_path))
print("SERVER=" + str(server_path))
try:
    common = Path(os.path.commonpath([str(repo_root), str(mod_path)]))
except ValueError:
    raise SystemExit(3)
if common != repo_root or mod_path == repo_root:
    raise SystemExit(3)
PY
    )" || MOD_CHECK_RC=$?

    RESOLVED_MODULE_PATH="$(printf '%s\n' "${MOD_CHECK_OUT}" | sed -n 's/^MODULE=//p' | head -n 1)"
    RESOLVED_SERVER_PATH="$(printf '%s\n' "${MOD_CHECK_OUT}" | sed -n 's/^SERVER=//p' | head -n 1)"
    if [[ "${MOD_CHECK_RC}" -eq 0 && -n "${RESOLVED_MODULE_PATH}" ]]; then
        printf '[OK]    server.py: %s\n' "${RESOLVED_SERVER_PATH:-${REPO_ROOT}/server.py}"
        printf '[OK]    puma_canvas.__file__: %s\n' "${RESOLVED_MODULE_PATH}"
    elif [[ "${MOD_CHECK_RC}" -eq 3 ]]; then
        record_blocker \
            "puma_canvas resolved outside this repository: ${RESOLVED_MODULE_PATH:-unknown} (expected inside ${REPO_ROOT})." \
            "Remove stale editable installs or external PYTHONPATH overrides pointing at RC2/RC3 and ensure PYTHONPATH starts with ${REPO_ROOT}."
    else
        record_blocker \
            "Could not verify puma_canvas import path from ${REPO_ROOT} (${MOD_CHECK_OUT})." \
            "Check that puma_canvas/__init__.py exists in ${REPO_ROOT} and that PYTHONPATH starts with ${REPO_ROOT}."
    fi
fi

# 3. Upstream pinned puma/ checkout (never overwrites an existing directory).
PUMA_DIR=""
if [[ -d "${REPO_ROOT}/puma" ]]; then
    PUMA_DIR="${REPO_ROOT}/puma"
elif [[ -d "${RESEARCH_ROOT}/puma" ]]; then
    PUMA_DIR="${RESEARCH_ROOT}/puma"
elif [[ -d "${PARENT_DIR}/puma" ]]; then
    PUMA_DIR="${PARENT_DIR}/puma"
fi

if [[ -z "${PUMA_DIR}" ]]; then
    record_blocker \
        "Upstream puma/ checkout is missing (expected ${REPO_ROOT}/puma, ${RESEARCH_ROOT}/puma, or ${PARENT_DIR}/puma)." \
        "Clone the pinned upstream puma repository at commit ${PINNED_PUMA_COMMIT} into ${PARENT_DIR}/puma (do not overwrite existing data)."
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

# 4. Capability register docs/puma_app_capabilities.json presence (never drops RESEARCH_ROOT).
CAP_JSON=""
if [[ -f "${RESEARCH_ROOT}/docs/puma_app_capabilities.json" ]]; then
    CAP_JSON="${RESEARCH_ROOT}/docs/puma_app_capabilities.json"
elif [[ -f "${REPO_ROOT}/docs/puma_app_capabilities.json" ]]; then
    CAP_JSON="${REPO_ROOT}/docs/puma_app_capabilities.json"
fi

if [[ -n "${CAP_JSON}" ]]; then
    printf '[OK]    Capability register: %s (RESEARCH_ROOT=%s)\n' "${CAP_JSON}" "${RESEARCH_ROOT}"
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

# 6. Separate RC4 data profile and safe RC3/RC2 import (purging remembered version exceptions).
printf '[INFO]  RC4 data directory: %s\n' "${DATA_DIR}"
ROLLBACK_RC3_DIR="${DEFAULT_RC3_DIR}"
ROLLBACK_RC2_DIR="${DEFAULT_RC2_DIR}"
if [[ "${IMPORT_EXPLICIT}" -eq 1 && -n "${IMPORT_SRC_DIR}" ]]; then
    if [[ "${IMPORT_SRC_LABEL}" == "RC3" ]]; then
        ROLLBACK_RC3_DIR="${IMPORT_SRC_DIR}"
    else
        ROLLBACK_RC2_DIR="${IMPORT_SRC_DIR}"
    fi
fi

purge_imported_version_exceptions() {
    local target_dir="$1"
    local py_cmd="${PYTHON_BIN:-}"
    if [[ -z "${py_cmd}" ]]; then
        if command -v python3 >/dev/null 2>&1; then
            py_cmd="python3"
        fi
    fi
    if [[ -z "${py_cmd}" ]]; then
        record_blocker \
            "Cannot purge local_version_exceptions from imported profile: no Python interpreter available." \
            "Remove ${target_dir} and re-run with a healthy PUMA_PYTHON before importing."
        return 1
    fi
    local purge_out=""
    local purge_rc=0
    purge_out="$(
        "${py_cmd}" - "${target_dir}" <<'PY' 2>&1
import os
import sqlite3
import sys

root = sys.argv[1]
purged = 0
checked = 0
for dirpath, _dirnames, filenames in os.walk(root):
    for name in filenames:
        if not name.lower().endswith((".db", ".sqlite", ".sqlite3")):
            continue
        db_path = os.path.join(dirpath, name)
        if os.path.islink(db_path):
            continue
        checked += 1
        conn = sqlite3.connect(db_path)
        try:
            row = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='local_version_exceptions'"
            ).fetchone()
            if row:
                cur = conn.execute("DELETE FROM local_version_exceptions")
                if cur.rowcount and cur.rowcount > 0:
                    purged += cur.rowcount
                conn.commit()
        finally:
            conn.close()
print(f"CHECKED={checked}")
print(f"PURGED={purged}")
PY
    )" || purge_rc=$?
    if [[ "${purge_rc}" -ne 0 ]]; then
        record_blocker \
            "Failed to purge local_version_exceptions from imported RC4 data (${purge_out})." \
            "Delete the partial copy at ${target_dir} and retry after inspecting the source database."
        return 1
    fi
    local purged_count=""
    purged_count="$(printf '%s\n' "${purge_out}" | sed -n 's/^PURGED=//p' | head -n 1)"
    printf '[OK]    Purged %s remembered version exception row(s) from imported RC4 profile.\n' "${purged_count:-0}"
    return 0
}

if [[ "${IMPORT_EXPLICIT}" -eq 1 ]]; then
    if [[ -z "${IMPORT_SRC_DIR}" || ! -d "${IMPORT_SRC_DIR}" ]]; then
        record_blocker \
            "${IMPORT_SRC_LABEL} import source directory not found: ${IMPORT_SRC_DIR}" \
            "Pass an existing ${IMPORT_SRC_LABEL} data directory, or omit the import flag to start a fresh RC4 profile."
    else
        ABS_SRC="$(resolve_abs_dir_if_exists "${IMPORT_SRC_DIR}")"
        ABS_DST="$(resolve_abs_dir_if_exists "${DATA_DIR}")"
        if [[ "${ABS_SRC}" == "${ABS_DST}" ]]; then
            record_blocker \
                "Refusing to import ${IMPORT_SRC_LABEL} profile onto itself (${ABS_SRC})." \
                "Choose a separate RC4 --data-dir (default: ${PARENT_DIR}/canvas-rc4-data)."
        elif is_dir_non_empty "${DATA_DIR}"; then
            printf '[SKIP]  RC4 data directory is already populated (%s); refusing to overwrite.\n' "${DATA_DIR}"
            printf '        %s source left untouched at: %s\n' "${IMPORT_SRC_LABEL}" "${IMPORT_SRC_DIR}"
        elif [[ "${CHECK_ONLY}" -eq 1 ]]; then
            printf '[INFO]  Check-only mode: would copy %s data from %s into empty %s (source untouched) and purge local_version_exceptions.\n' "${IMPORT_SRC_LABEL}" "${IMPORT_SRC_DIR}" "${DATA_DIR}"
        else
            mkdir -p -- "${DATA_DIR}"
            cp -R -- "${IMPORT_SRC_DIR}/." "${DATA_DIR}/"
            printf '[OK]    Copied %s profile into RC4 directory (%s source untouched): %s -> %s\n' "${IMPORT_SRC_LABEL}" "${IMPORT_SRC_LABEL}" "${IMPORT_SRC_DIR}" "${DATA_DIR}"
            purge_imported_version_exceptions "${DATA_DIR}" || true
        fi
    fi
else
    if [[ -d "${DEFAULT_RC3_DIR}" ]]; then
        printf '[INFO]  Detected existing RC3 data profile at: %s\n' "${DEFAULT_RC3_DIR}"
        if is_dir_non_empty "${DATA_DIR}"; then
            printf '        RC4 data directory is already populated; leaving both profiles separate.\n'
        else
            printf '        To copy RC3 data into RC4 without modifying RC3 (and purge saved exceptions), re-run with:\n'
            printf '        --import-rc3-data "%s"\n' "${DEFAULT_RC3_DIR}"
        fi
    elif [[ -d "${DEFAULT_RC2_DIR}" ]]; then
        printf '[INFO]  Detected existing RC2 data profile at: %s\n' "${DEFAULT_RC2_DIR}"
        if is_dir_non_empty "${DATA_DIR}"; then
            printf '        RC4 data directory is already populated; leaving both profiles separate.\n'
        else
            printf '        To copy RC2 data into RC4 without modifying RC2 (and purge saved exceptions), re-run with:\n'
            printf '        --import-rc2-data "%s"\n' "${DEFAULT_RC2_DIR}"
        fi
    fi
fi

printf '[INFO]  Rollback to RC3: stop this server and launch your RC3 checkout with --data-dir "%s"\n' "${ROLLBACK_RC3_DIR}"
printf '[INFO]  Rollback to RC2: stop this server and launch your RC2 checkout with --data-dir "%s"\n' "${ROLLBACK_RC2_DIR}"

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

mkdir -p -- "${DATA_DIR}"

if [[ "${NO_BROWSER}" -eq 1 ]]; then
    exec "${PYTHON_BIN}" "${REPO_ROOT}/server.py" --data-dir "${DATA_DIR}" --port "${PORT}" --no-browser
else
    exec "${PYTHON_BIN}" "${REPO_ROOT}/server.py" --data-dir "${DATA_DIR}" --port "${PORT}"
fi
