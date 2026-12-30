#!/usr/bin/env bash
set -euo pipefail

# Stage 02: Provision or reuse the isolated PUMA Canvas managed macOS runtime.
# Displays a dry-run plan first, requests explicit operator consent (or --yes),
# calls scripts/install-mac-node.sh (never sudo, never weakens TLS, never sets
# SYSTEM_VERSION_COMPAT), then runs puma_canvas.doctor using ONLY the managed
# runtime's absolute Python path.

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
if [[ -f "${SCRIPT_DIR}/puma_canvas/runtime_manager.py" ]]; then
    KIT_ROOT="${SCRIPT_DIR}"
elif [[ -f "${SCRIPT_DIR}/../../puma_canvas/runtime_manager.py" ]]; then
    KIT_ROOT="$(cd -- "${SCRIPT_DIR}/../.." && pwd -P)"
else
    KIT_ROOT="${SCRIPT_DIR}"
fi

NON_INTERACTIVE=0
CONSENT_YES=0
STATE_DIR="${KIT_STATE_DIR:-${SCRIPT_DIR}/evidence}"
TARGET_DIR="${HOME:-}/.local/share/puma-canvas-node"
OFFLINE_BUNDLE=""
LOCK_FILE=""
PYTHON_EXE=""
NO_UV=0

usage() {
    cat <<'EOF'
Usage: 02-Provision.command [options]

Options:
  --non-interactive       Do not prompt or pause before exit
  --yes                   Provide explicit operator consent to install/update managed runtime
  --target-dir <dir>      Managed runtime destination (default: ~/.local/share/puma-canvas-node)
  --offline-bundle <dir>  Offline bundle directory (auto-detects bundled darwin-arm64-bundle)
  --lock-file <path>      Optional hash-pinned requirements lock file
  --python <exe>          Explicit CPython 3.12 (>=3.12,<3.13) interpreter
  --no-uv                 Disable uv and use stdlib venv directly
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
        --yes)
            CONSENT_YES=1
            shift
            ;;
        --target-dir)
            require_option_value "$1" "$#"
            TARGET_DIR="$2"
            shift 2
            ;;
        --offline-bundle)
            require_option_value "$1" "$#"
            OFFLINE_BUNDLE="$2"
            shift 2
            ;;
        --lock-file)
            require_option_value "$1" "$#"
            LOCK_FILE="$2"
            shift 2
            ;;
        --python)
            require_option_value "$1" "$#"
            PYTHON_EXE="$2"
            shift 2
            ;;
        --no-uv)
            NO_UV=1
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
SHAREABLE_DIR="${STATE_DIR}/shareable"
mkdir -p -- "${RAW_DIR}" "${SHAREABLE_DIR}"
chmod 700 -- "${RAW_DIR}" 2>/dev/null || true

DRY_LOG="${RAW_DIR}/02-dry-run.log"
PROV_LOG="${RAW_DIR}/02-provision.log"
PROV_JSON="${RAW_DIR}/02-provision.json"
DOCTOR_BUNDLE="${SHAREABLE_DIR}/doctor-bundle.json"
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

write_provision_json() {
    local status="$1"
    local rc="$2"
    local phase="$3"
    local managed_py="$4"
    local doctor_rc="$5"
    local consent_mode="$6"
    local next_action="$7"
    local tmp="${PROV_JSON}.tmp.$$"
    cat > "${tmp}" <<EOF
{
  "schema_version": "canvas.mac-provision/1",
  "stage": "02-Provision",
  "recorded_at_utc": "$(json_escape "$(utc_now)")",
  "status": "$(json_escape "${status}")",
  "exit_code": ${rc},
  "phase": "$(json_escape "${phase}")",
  "target_dir": "$(json_escape "${TARGET_DIR}")",
  "managed_python": "$(json_escape "${managed_py}")",
  "offline_bundle_used": "$(json_escape "${OFFLINE_BUNDLE}")",
  "lock_file_used": "$(json_escape "${LOCK_FILE}")",
  "doctor_exit_code": "$(json_escape "${doctor_rc}")",
  "doctor_bundle_path": "$(json_escape "${DOCTOR_BUNDLE}")",
  "consent_mode": "$(json_escape "${consent_mode}")",
  "next_action": "$(json_escape "${next_action}")"
}
EOF
    mv -f -- "${tmp}" "${PROV_JSON}"
}

: > "${DRY_LOG}"
: > "${PROV_LOG}"
printf '[%s] PUMA Canvas macOS Acceptance Kit - Stage 02 (Provision)\n' "$(utc_now)" | tee -a "${PROV_LOG}"

INSTALL_SCRIPT="${KIT_ROOT}/scripts/install-mac-node.sh"
if [[ ! -f "${INSTALL_SCRIPT}" ]]; then
    msg="Installer script not found at ${INSTALL_SCRIPT}."
    next_act="Re-extract the complete PUMA-Canvas-Mac-Acceptance archive and re-run 02-Provision.command."
    printf 'Error: %s\n' "${msg}" | tee -a "${PROV_LOG}" >&2
    write_provision_json "failed" 1 "preflight" "" "not_run" "none" "${next_act}"
    record_run_state "02-Provision" "failed" "1" "${msg}"
    exit 1
fi

if [[ -z "${OFFLINE_BUNDLE}" && -f "${KIT_ROOT}/darwin-arm64-bundle/bundle-manifest.json" ]]; then
    OFFLINE_BUNDLE="${KIT_ROOT}/darwin-arm64-bundle"
    printf 'Detected bundled offline wheelhouse: %s\n' "${OFFLINE_BUNDLE}" | tee -a "${PROV_LOG}"
fi

if [[ -z "${OFFLINE_BUNDLE}" && -z "${LOCK_FILE}" && -f "${KIT_ROOT}/requirements-canvas-native-darwin-arm64-py312.lock" ]]; then
    LOCK_FILE="${KIT_ROOT}/requirements-canvas-native-darwin-arm64-py312.lock"
fi

INSTALL_ARGS=(--repo-root "${KIT_ROOT}" --target-dir "${TARGET_DIR}")
if [[ -n "${OFFLINE_BUNDLE}" ]]; then
    INSTALL_ARGS+=(--offline-bundle "${OFFLINE_BUNDLE}")
fi
if [[ -n "${LOCK_FILE}" ]]; then
    INSTALL_ARGS+=(--lock-file "${LOCK_FILE}")
fi
if [[ -n "${PYTHON_EXE}" ]]; then
    INSTALL_ARGS+=(--python "${PYTHON_EXE}")
fi
if [[ "${NO_UV}" -eq 1 ]]; then
    INSTALL_ARGS+=(--no-uv)
fi

printf 'Running dry-run installation plan (no disk changes)...\n' | tee -a "${PROV_LOG}"
if bash "${INSTALL_SCRIPT}" "${INSTALL_ARGS[@]}" --dry-run > "${DRY_LOG}" 2>&1; then
    cat "${DRY_LOG}"
    cat "${DRY_LOG}" >> "${PROV_LOG}"
else
    dry_rc=$?
    cat "${DRY_LOG}" >&2
    cat "${DRY_LOG}" >> "${PROV_LOG}"
    next_act="Review raw/02-dry-run.log and raw/01-host-diag.json. Ensure you are running on Apple Silicon macOS with CPython 3.12 (>=3.12,<3.13) and a writable --target-dir, then re-run 02-Provision.command."
    if [[ "$(uname -s 2>/dev/null || printf 'unknown')" != "Darwin" ]]; then
        next_act="Run 02-Provision.command on an Apple Silicon Mac (Darwin) with CPython 3.12 (>=3.12,<3.13). No changes were made on this host."
    fi
    printf 'Error: dry-run check failed (exit %s).\nNext action: %s\n' "${dry_rc}" "${next_act}" >&2
    write_provision_json "failed" "${dry_rc}" "dry_run" "" "not_run" "none" "${next_act}"
    record_run_state "02-Provision" "failed" "${dry_rc}" "dry_run_failed"
    exit "${dry_rc}"
fi

CONSENT_MODE="prompt_accepted"
if [[ "${CONSENT_YES}" -eq 1 ]]; then
    CONSENT_MODE="flag_yes"
elif [[ "${NON_INTERACTIVE}" -eq 0 && -t 0 ]]; then
    printf '\nInstall or update the isolated managed runtime at:\n  %s\n' "${TARGET_DIR}"
    printf 'No elevated privileges, personal Python changes, or system package changes will be performed.\n'
    printf 'Proceed? [y/N]: '
    reply=""
    read -r reply || true
    case "${reply}" in
        y|Y|yes|YES)
            CONSENT_MODE="prompt_accepted"
            ;;
        *)
            next_act="Re-run 02-Provision.command and enter y when ready to install the managed runtime."
            printf 'Installation cancelled by operator.\n' | tee -a "${PROV_LOG}"
            write_provision_json "blocked" 2 "consent" "" "not_run" "prompt_declined" "${next_act}"
            record_run_state "02-Provision" "blocked" "2" "operator_declined"
            exit 2
            ;;
    esac
else
    next_act="Pass --yes in non-interactive mode (or run interactively and enter y) to authorise managed runtime provisioning."
    printf 'Blocked: explicit operator consent is required before modifying %s.\n' "${TARGET_DIR}" | tee -a "${PROV_LOG}" >&2
    write_provision_json "blocked" 2 "consent" "" "not_run" "missing_consent" "${next_act}"
    record_run_state "02-Provision" "blocked" "2" "consent_required"
    exit 2
fi

printf 'Installing managed runtime into %s...\n' "${TARGET_DIR}" | tee -a "${PROV_LOG}"
if bash "${INSTALL_SCRIPT}" "${INSTALL_ARGS[@]}" >> "${PROV_LOG}" 2>&1; then
    printf 'Managed runtime install succeeded.\n' | tee -a "${PROV_LOG}"
else
    inst_rc=$?
    next_act="Inspect raw/02-provision.log for the failing package, Python metadata probe, or bundle verification check, then re-run 02-Provision.command."
    printf 'Error: install-mac-node.sh exited with code %s.\nNext action: %s\n' "${inst_rc}" "${next_act}" >&2
    write_provision_json "failed" "${inst_rc}" "install" "" "not_run" "${CONSENT_MODE}" "${next_act}"
    record_run_state "02-Provision" "failed" "${inst_rc}" "install_failed"
    exit "${inst_rc}"
fi

MANAGED_PY="${TARGET_DIR}/venv/bin/python"
if [[ ! -x "${MANAGED_PY}" ]]; then
    next_act="Managed interpreter ${MANAGED_PY} is missing after install. Inspect raw/02-provision.log and re-run 02-Provision.command."
    printf 'Error: %s\n' "${next_act}" | tee -a "${PROV_LOG}" >&2
    write_provision_json "failed" 1 "managed_python_check" "${MANAGED_PY}" "not_run" "${CONSENT_MODE}" "${next_act}"
    record_run_state "02-Provision" "failed" "1" "managed_python_missing"
    exit 1
fi

printf 'Running puma_canvas.doctor using managed interpreter only: %s\n' "${MANAGED_PY}" | tee -a "${PROV_LOG}"
DOCTOR_RC=0
if "${MANAGED_PY}" -s -c '
import runpy, sys
kit_root = sys.argv[1]
export_path = sys.argv[2]
sys.path.insert(0, kit_root)
sys.argv = ["puma_canvas.doctor", "--full", "--json", "--export", export_path]
runpy.run_module("puma_canvas.doctor", run_name="__main__")
' "${KIT_ROOT}" "${DOCTOR_BUNDLE}" >> "${PROV_LOG}" 2>&1; then
    DOCTOR_RC=0
else
    DOCTOR_RC=$?
fi

if [[ "${DOCTOR_RC}" -eq 0 ]]; then
    next_act="Proceed to 03-Test-Native-PUMA.command with a trusted USB-connected iPhone."
    write_provision_json "passed" 0 "complete" "${MANAGED_PY}" "${DOCTOR_RC}" "${CONSENT_MODE}" "${next_act}"
    record_run_state "02-Provision" "passed" "0" "doctor_rc=0"
    printf '\nStage 02 complete. Doctor bundle saved to: %s\n' "${DOCTOR_BUNDLE}"
    exit 0
elif [[ "${DOCTOR_RC}" -eq 2 ]]; then
    next_act="Managed runtime is installed, and doctor reported prerequisite blockers. Review shareable/doctor-bundle.json before running 03-Test-Native-PUMA.command."
    write_provision_json "installed_with_doctor_blockers" 0 "complete" "${MANAGED_PY}" "${DOCTOR_RC}" "${CONSENT_MODE}" "${next_act}"
    record_run_state "02-Provision" "passed_with_warnings" "0" "doctor_rc=2_blockers_recorded"
    printf '\nStage 02 complete with doctor prerequisite blockers recorded in: %s\n' "${DOCTOR_BUNDLE}"
    exit 0
else
    next_act="Inspect raw/02-provision.log to resolve the puma_canvas.doctor execution error (exit ${DOCTOR_RC}), then re-run 02-Provision.command."
    printf 'Error: puma_canvas.doctor exited unexpectedly with code %s.\n' "${DOCTOR_RC}" | tee -a "${PROV_LOG}" >&2
    write_provision_json "failed" "${DOCTOR_RC}" "doctor" "${MANAGED_PY}" "${DOCTOR_RC}" "${CONSENT_MODE}" "${next_act}"
    record_run_state "02-Provision" "failed" "${DOCTOR_RC}" "doctor_error_rc=${DOCTOR_RC}"
    exit "${DOCTOR_RC}"
fi
