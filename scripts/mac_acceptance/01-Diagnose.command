#!/usr/bin/env bash
set -euo pipefail

# Stage 01: Read-only host diagnostics for the PUMA Canvas macOS acceptance kit.
# Captures pure POSIX shell host diagnostics BEFORE invoking any Python interpreter,
# so a valid diagnostic record exists even if Python is missing, broken, or stubbed.
# Never invokes sudo, never mutates SYSTEM_VERSION_COMPAT, and never dumps full env.

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
if [[ -f "${SCRIPT_DIR}/puma_canvas/runtime_manager.py" ]]; then
    KIT_ROOT="${SCRIPT_DIR}"
elif [[ -f "${SCRIPT_DIR}/../../puma_canvas/runtime_manager.py" ]]; then
    KIT_ROOT="$(cd -- "${SCRIPT_DIR}/../.." && pwd -P)"
else
    KIT_ROOT="${SCRIPT_DIR}"
fi

NON_INTERACTIVE=0
STATE_DIR="${KIT_STATE_DIR:-${SCRIPT_DIR}/evidence}"

usage() {
    cat <<'EOF'
Usage: 01-Diagnose.command [options]

Options:
  --non-interactive       Do not pause before exit
  --kit-state-dir <dir>   Override evidence state directory (default: <script-dir>/evidence)
  --help                  Show this help text
EOF
}

require_option_value() {
    local opt_name="$1"
    local remaining="$2"
    if [[ "${remaining}" -lt 2 ]]; then
        printf 'Error: option %s requires a value.\n' "${opt_name}" >&2
        usage >&2
        exit 2
    fi
}

pause_if_interactive() {
    if [[ "${NON_INTERACTIVE}" -eq 0 && -t 0 && -t 1 ]]; then
        printf '\nPress Enter to close this window... '
        read -r _ || true
    fi
}

on_exit() {
    local rc=$?
    pause_if_interactive
    exit "${rc}"
}
trap on_exit EXIT

while [[ $# -gt 0 ]]; do
    case "$1" in
        --non-interactive)
            NON_INTERACTIVE=1
            shift
            ;;
        --kit-state-dir)
            require_option_value "$1" "$#"
            STATE_DIR="$2"
            shift 2
            ;;
        --help|-h)
            NON_INTERACTIVE=1
            usage
            exit 0
            ;;
        *)
            printf 'Error: unknown argument: %s\n' "$1" >&2
            usage >&2
            exit 2
            ;;
    esac
done

RAW_DIR="${STATE_DIR}/raw"
mkdir -p -- "${RAW_DIR}"
chmod 700 -- "${RAW_DIR}" 2>/dev/null || true

HOST_LOG="${RAW_DIR}/01-host-diag.log"
HOST_JSON="${RAW_DIR}/01-host-diag.json"
MACOS_DIAG_JSON="${RAW_DIR}/01-macos-diag.json"
MACOS_DIAG_LOG="${RAW_DIR}/01-macos-diag.log"
RUN_STATE="${RAW_DIR}/run-state.tsv"

utc_now() {
    date -u '+%Y-%m-%dT%H:%M:%SZ'
}

json_escape() {
    local input="${1-}"
    printf '%s' "${input}" | awk '
        BEGIN { ORS = "" }
        {
            if (NR > 1) { printf "\\n" }
            gsub(/\r/, "")
            gsub(/\\/, "\\\\")
            gsub(/"/, "\\\"")
            gsub(/\t/, "\\t")
            gsub(/[\001-\010\013\014\016-\037]/, "")
            printf "%s", $0
        }
    '
}

record_run_state() {
    local stage="$1"
    local status="$2"
    local rc="$3"
    local detail="$4"
    local clean_detail=""
    clean_detail="$(printf '%s' "${detail}" | tr '\t\r\n' '   ')"
    printf '%s\t%s\t%s\t%s\t%s\n' "${stage}" "${status}" "${rc}" "$(utc_now)" "${clean_detail}" >> "${RUN_STATE}"
}

run_capture() {
    local out=""
    if out="$("$@" 2>&1)"; then
        printf '%s' "${out}"
        return 0
    fi
    return 1
}

read_plist_field() {
    local plist_path="$1"
    local field_name="$2"
    if [[ ! -r "${plist_path}" ]]; then
        return 1
    fi
    if command -v plutil >/dev/null 2>&1; then
        plutil -extract "${field_name}" raw -o - "${plist_path}" 2>/dev/null && return 0
    fi
    if command -v defaults >/dev/null 2>&1; then
        defaults read "${plist_path}" "${field_name}" 2>/dev/null && return 0
    fi
    return 1
}

is_windows_store_stub() {
    local candidate_path="$1"
    case "${candidate_path}" in
        */Microsoft/WindowsApps/*|*/WindowsApps/*)
            return 0
            ;;
    esac
    return 1
}

is_macos_uninstalled_clt_python() {
    local candidate_path="$1"
    local uname_s="$2"
    local xcode_dir="$3"
    if [[ "${uname_s}" == "Darwin" && "${candidate_path}" == "/usr/bin/python3" && -z "${xcode_dir}" ]]; then
        return 0
    fi
    return 1
}

STARTED_AT="$(utc_now)"
: > "${HOST_LOG}"
printf '[%s] PUMA Canvas macOS Acceptance Kit - Stage 01 (Diagnose)\n' "${STARTED_AT}" | tee -a "${HOST_LOG}"
printf 'Pure shell host diagnostics run before any Python invocation.\n' | tee -a "${HOST_LOG}"

UNAME_S="$(run_capture uname -s || printf 'unknown')"
UNAME_M="$(run_capture uname -m || printf 'unknown')"
UNAME_R="$(run_capture uname -r || printf 'unknown')"

SW_VERS_PRODUCT=""
SW_VERS_BUILD=""
SW_VERS_STATUS="absent"
if command -v sw_vers >/dev/null 2>&1; then
    if SW_VERS_PRODUCT="$(sw_vers -productVersion 2>/dev/null)"; then
        SW_VERS_STATUS="ok"
        SW_VERS_BUILD="$(sw_vers -buildVersion 2>/dev/null || printf '')"
    else
        SW_VERS_STATUS="error"
        SW_VERS_PRODUCT=""
    fi
fi

PLIST_PATH="/System/Library/CoreServices/SystemVersion.plist"
PLIST_STATUS="absent"
PLIST_PRODUCT_NAME=""
PLIST_PRODUCT_VERSION=""
PLIST_PRODUCT_BUILD=""
if [[ -r "${PLIST_PATH}" ]]; then
    PLIST_STATUS="readable"
    PLIST_PRODUCT_NAME="$(read_plist_field "${PLIST_PATH}" "ProductName" || printf '')"
    PLIST_PRODUCT_VERSION="$(read_plist_field "${PLIST_PATH}" "ProductVersion" || printf '')"
    PLIST_PRODUCT_BUILD="$(read_plist_field "${PLIST_PATH}" "ProductBuildVersion" || printf '')"
fi

# Read-only observation of SYSTEM_VERSION_COMPAT only. Never dump full env.
if [[ -n "${SYSTEM_VERSION_COMPAT+x}" ]]; then
    COMPAT_PRESENT="true"
    COMPAT_VALUE="${SYSTEM_VERSION_COMPAT}"
else
    COMPAT_PRESENT="false"
    COMPAT_VALUE="<unset>"
fi

XCODE_SELECT_PATH=""
XCODE_SELECT_STATUS="absent"
if command -v xcode-select >/dev/null 2>&1; then
    if XCODE_SELECT_PATH="$(xcode-select -p 2>/dev/null)"; then
        XCODE_SELECT_STATUS="ok"
    else
        XCODE_SELECT_STATUS="missing_or_unconfigured"
        XCODE_SELECT_PATH=""
    fi
fi

XCRUN_VERSION=""
XCRUN_STATUS="absent"
if command -v xcrun >/dev/null 2>&1; then
    if XCRUN_VERSION="$(xcrun --version 2>/dev/null | head -n 1)"; then
        XCRUN_STATUS="ok"
    else
        XCRUN_STATUS="error"
        XCRUN_VERSION=""
    fi
fi

XCODEBUILD_VERSION=""
XCODEBUILD_STATUS="absent"
if command -v xcodebuild >/dev/null 2>&1; then
    if [[ "${UNAME_S}" == "Darwin" && -z "${XCODE_SELECT_PATH}" ]]; then
        XCODEBUILD_STATUS="skipped_no_xcode_select"
    elif XCODEBUILD_VERSION="$(xcodebuild -version 2>/dev/null | head -n 1)"; then
        XCODEBUILD_STATUS="ok"
    else
        XCODEBUILD_STATUS="error"
        XCODEBUILD_VERSION=""
    fi
fi

APPIUM_VERSION=""
APPIUM_STATUS="absent"
if command -v appium >/dev/null 2>&1; then
    if APPIUM_VERSION="$(appium --version 2>/dev/null | head -n 1)"; then
        APPIUM_STATUS="ok"
    else
        APPIUM_STATUS="error"
        APPIUM_VERSION=""
    fi
fi

UV_VERSION=""
UV_STATUS="absent"
if command -v uv >/dev/null 2>&1; then
    if UV_VERSION="$(uv --version 2>/dev/null | head -n 1)"; then
        UV_STATUS="ok"
    else
        UV_STATUS="error"
        UV_VERSION=""
    fi
fi

# Discover candidate python3.12 / python3 interpreters without crashing or triggering GUI stubs.
CAND_JSON_ITEMS=""
CAND_COUNT=0
SEEN_PY_PATHS="|"
SELECTED_DIAG_PY=""

add_python_candidate() {
    local cand="$1"
    local source_label="$2"
    local status="ok"
    local version=""
    local note=""

    [[ -n "${cand}" ]] || return 0
    case "${SEEN_PY_PATHS}" in
        *"|${cand}|"*) return 0 ;;
    esac
    SEEN_PY_PATHS="${SEEN_PY_PATHS}${cand}|"

    if [[ ! -e "${cand}" ]]; then
        return 0
    fi
    if [[ ! -x "${cand}" ]]; then
        status="not_executable"
    elif is_windows_store_stub "${cand}"; then
        status="windows_store_stub"
        note="Skipped Windows Store alias stub"
    elif is_macos_uninstalled_clt_python "${cand}" "${UNAME_S}" "${XCODE_SELECT_PATH}"; then
        status="skipped_clt_shim"
        note="Skipped /usr/bin/python3 because xcode-select -p is unset"
    else
        if version="$("${cand}" -I -c 'import sys; print(".".join(str(x) for x in sys.version_info[:3]))' 2>/dev/null | head -n 1)"; then
            if [[ -z "${version}" ]]; then
                status="empty_version"
            else
                case "${version}" in
                    [0-9]*.[0-9]*)
                        status="ok"
                        if [[ -z "${SELECTED_DIAG_PY}" ]]; then
                            SELECTED_DIAG_PY="${cand}"
                        fi
                        ;;
                    *)
                        status="invalid_output"
                        note="Version probe did not return numeric version"
                        version=""
                        ;;
                esac
            fi
        else
            status="probe_failed"
            note="Interpreter failed isolated version probe"
            version=""
        fi
    fi

    printf '  python candidate [%s]: %s status=%s version=%s %s\n' \
        "${source_label}" "${cand}" "${status}" "${version:-none}" "${note}" | tee -a "${HOST_LOG}"

    local item_json=""
    item_json="$(printf '{"source":"%s","path":"%s","status":"%s","version":"%s","note":"%s"}' \
        "$(json_escape "${source_label}")" \
        "$(json_escape "${cand}")" \
        "$(json_escape "${status}")" \
        "$(json_escape "${version}")" \
        "$(json_escape "${note}")")"
    if [[ -n "${CAND_JSON_ITEMS}" ]]; then
        CAND_JSON_ITEMS="${CAND_JSON_ITEMS},${item_json}"
    else
        CAND_JSON_ITEMS="${item_json}"
    fi
    CAND_COUNT=$((CAND_COUNT + 1))
}

{
    printf 'uname_s=%s\n' "${UNAME_S}"
    printf 'uname_m=%s\n' "${UNAME_M}"
    printf 'uname_r=%s\n' "${UNAME_R}"
    printf 'sw_vers_status=%s product_version=%s build_version=%s\n' "${SW_VERS_STATUS}" "${SW_VERS_PRODUCT:-none}" "${SW_VERS_BUILD:-none}"
    printf 'system_version_plist_status=%s product_name=%s product_version=%s build_version=%s\n' \
        "${PLIST_STATUS}" "${PLIST_PRODUCT_NAME:-none}" "${PLIST_PRODUCT_VERSION:-none}" "${PLIST_PRODUCT_BUILD:-none}"
    printf 'SYSTEM_VERSION_COMPAT present=%s value=%s\n' "${COMPAT_PRESENT}" "${COMPAT_VALUE}"
    printf 'xcode_select_status=%s path=%s\n' "${XCODE_SELECT_STATUS}" "${XCODE_SELECT_PATH:-none}"
    printf 'xcrun_status=%s version=%s\n' "${XCRUN_STATUS}" "${XCRUN_VERSION:-none}"
    printf 'xcodebuild_status=%s version=%s\n' "${XCODEBUILD_STATUS}" "${XCODEBUILD_VERSION:-none}"
    printf 'appium_status=%s version=%s\n' "${APPIUM_STATUS}" "${APPIUM_VERSION:-none}"
    printf 'uv_status=%s version=%s\n' "${UV_STATUS}" "${UV_VERSION:-none}"
} | tee -a "${HOST_LOG}"

for py_name in python3.12 python3; do
    if command -v "${py_name}" >/dev/null 2>&1; then
        found_py="$(command -v "${py_name}")"
        add_python_candidate "${found_py}" "PATH:${py_name}"
    fi
done

for known_py in /opt/homebrew/bin/python3.12 /usr/local/bin/python3.12 /opt/homebrew/bin/python3 /usr/local/bin/python3 /usr/bin/python3; do
    if [[ -e "${known_py}" ]]; then
        add_python_candidate "${known_py}" "standard_location"
    fi
done

if [[ -n "${HOME:-}" && -x "${HOME}/.local/share/puma-canvas-node/venv/bin/python" ]]; then
    add_python_candidate "${HOME}/.local/share/puma-canvas-node/venv/bin/python" "managed_runtime"
fi

# Persist pure-shell host diagnostics JSON BEFORE invoking any Python module.
HOST_TMP="${HOST_JSON}.tmp.$$"
cat > "${HOST_TMP}" <<EOF
{
  "schema_version": "canvas.mac-host-diag/1",
  "stage": "01-Diagnose",
  "captured_at_utc": "$(json_escape "${STARTED_AT}")",
  "captured_without_python": true,
  "kit_root": "$(json_escape "${KIT_ROOT}")",
  "host": {
    "uname_s": "$(json_escape "${UNAME_S}")",
    "uname_m": "$(json_escape "${UNAME_M}")",
    "uname_r": "$(json_escape "${UNAME_R}")",
    "sw_vers": {
      "status": "$(json_escape "${SW_VERS_STATUS}")",
      "product_version": "$(json_escape "${SW_VERS_PRODUCT}")",
      "build_version": "$(json_escape "${SW_VERS_BUILD}")"
    },
    "system_version_plist": {
      "path": "$(json_escape "${PLIST_PATH}")",
      "status": "$(json_escape "${PLIST_STATUS}")",
      "product_name": "$(json_escape "${PLIST_PRODUCT_NAME}")",
      "product_version": "$(json_escape "${PLIST_PRODUCT_VERSION}")",
      "build_version": "$(json_escape "${PLIST_PRODUCT_BUILD}")"
    },
    "system_version_compat": {
      "present": ${COMPAT_PRESENT},
      "value": "$(json_escape "${COMPAT_VALUE}")",
      "mutated": false
    }
  },
  "toolchain": {
    "xcode_select": {
      "status": "$(json_escape "${XCODE_SELECT_STATUS}")",
      "path": "$(json_escape "${XCODE_SELECT_PATH}")"
    },
    "xcrun": {
      "status": "$(json_escape "${XCRUN_STATUS}")",
      "version": "$(json_escape "${XCRUN_VERSION}")"
    },
    "xcodebuild": {
      "status": "$(json_escape "${XCODEBUILD_STATUS}")",
      "version": "$(json_escape "${XCODEBUILD_VERSION}")"
    },
    "appium": {
      "status": "$(json_escape "${APPIUM_STATUS}")",
      "version": "$(json_escape "${APPIUM_VERSION}")"
    },
    "uv": {
      "status": "$(json_escape "${UV_STATUS}")",
      "version": "$(json_escape "${UV_VERSION}")"
    }
  },
  "python_candidates": [${CAND_JSON_ITEMS}],
  "python_candidate_count": ${CAND_COUNT},
  "selected_diag_python": "$(json_escape "${SELECTED_DIAG_PY}")"
}
EOF
mv -f -- "${HOST_TMP}" "${HOST_JSON}"
printf 'Saved pure-shell host diagnostics: %s\n' "${HOST_JSON}" | tee -a "${HOST_LOG}"

# Optional deeper diagnostics via pure-stdlib macos_diag.py ONLY after pure-shell record is safely on disk.
MACOS_DIAG_SCRIPT="${KIT_ROOT}/puma_canvas/macos_diag.py"
MACOS_DIAG_STATUS="skipped_no_python"
DETAIL="pure_shell_ok"

if [[ -z "${SELECTED_DIAG_PY}" ]]; then
    printf 'No usable Python interpreter found; macos_diag.py was skipped cleanly.\n' | tee -a "${HOST_LOG}"
    DETAIL="pure_shell_ok;macos_diag=skipped_no_python"
elif [[ ! -f "${MACOS_DIAG_SCRIPT}" ]]; then
    MACOS_DIAG_STATUS="skipped_module_absent"
    printf 'Module puma_canvas/macos_diag.py is not present in this kit; skipping Python deep probe.\n' | tee -a "${HOST_LOG}"
    DETAIL="pure_shell_ok;macos_diag=skipped_module_absent"
else
    printf 'Running puma_canvas/macos_diag.py using %s\n' "${SELECTED_DIAG_PY}" | tee -a "${HOST_LOG}"
    : > "${MACOS_DIAG_LOG}"
    if "${SELECTED_DIAG_PY}" -I "${MACOS_DIAG_SCRIPT}" --json --output "${MACOS_DIAG_JSON}" >> "${MACOS_DIAG_LOG}" 2>&1; then
        MACOS_DIAG_STATUS="ok"
        printf 'Saved macos_diag.py output: %s\n' "${MACOS_DIAG_JSON}" | tee -a "${HOST_LOG}"
        DETAIL="pure_shell_ok;macos_diag=ok"
    else
        diag_rc=$?
        MACOS_DIAG_STATUS="failed_rc_${diag_rc}"
        printf 'Warning: macos_diag.py exited with code %s; pure-shell diagnostics remain intact.\n' "${diag_rc}" | tee -a "${HOST_LOG}"
        DETAIL="pure_shell_ok;macos_diag=${MACOS_DIAG_STATUS}"
    fi
fi

printf 'macos_diag_status=%s\n' "${MACOS_DIAG_STATUS}" >> "${HOST_LOG}"
record_run_state "01-Diagnose" "passed" "0" "${DETAIL}"
printf '\nStage 01 complete. Raw diagnostics stored under: %s\n' "${RAW_DIR}"
exit 0
