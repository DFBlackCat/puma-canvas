#!/usr/bin/env bash
set -euo pipefail

# Stage 04: Equivalent Safari smoke test through the Canvas scope with a DISTINCT
# PUMA-CANVAS-... marker, plus native-vs-Canvas outcome comparison and an
# optional Windows-to-Mac remote controller health probe when --controller-url
# is explicitly supplied (HTTPS or loopback HTTP only; never weakens TLS).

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
FORCE_REPLAY=0
DRY_RUN=0
SERVE_TEST_PAGE=0
STATE_DIR="${KIT_STATE_DIR:-${SCRIPT_DIR}/evidence}"
TARGET_DIR="${HOME:-}/.local/share/puma-canvas-node"
DEVICE_UDID=""
SMOKE_URL=""
APPIUM_URL="http://127.0.0.1:4723"
CONTROLLER_URL=""
XCODE_ORG_ID=""
XCODE_SIGNING_ID=""
UPDATED_WDA_BUNDLE_ID=""

usage() {
    cat <<'EOF'
Usage: 04-Test-Canvas.command [options]

Options:
  --non-interactive              Do not prompt or pause before exit
  --yes                          Provide explicit consent to run on the selected device
  --force-replay                 Repeat stage even if state/04-completed.marker exists
  --dry-run                      Emit an honest pending result without contacting a device
  --udid <udid>                  Optional explicit UDID (skips numbered xctrace menu)
  --url <url>                    Target HTTP/HTTPS URL for Safari visit_url_new_tab
  --serve-test-page              Use local built-in test page when supported by ios_smoke.py
  --appium-url <url>             Appium server URL (default: http://127.0.0.1:4723)
  --controller-url <url>         Optional Windows Canvas controller URL (HTTPS or loopback HTTP only)
  --xcode-org-id <team-id>       Apple developer Team ID (appium:xcodeOrgId)
  --xcode-signing-id <identity>  Xcode signing identity (appium:xcodeSigningId)
  --updated-wda-bundle-id <id>   Unique WebDriverAgent bundle identifier
  --target-dir <dir>             Managed runtime directory (default: ~/.local/share/puma-canvas-node)
  --kit-state-dir <dir>          Override evidence state directory
  --help                         Show this help text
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
        --non-interactive) NON_INTERACTIVE=1; shift ;;
        --yes) CONSENT_YES=1; shift ;;
        --force-replay) FORCE_REPLAY=1; shift ;;
        --dry-run) DRY_RUN=1; shift ;;
        --serve-test-page) SERVE_TEST_PAGE=1; shift ;;
        --udid) require_option_value "$1" "$#"; DEVICE_UDID="$2"; shift 2 ;;
        --url) require_option_value "$1" "$#"; SMOKE_URL="$2"; shift 2 ;;
        --appium-url) require_option_value "$1" "$#"; APPIUM_URL="$2"; shift 2 ;;
        --controller-url) require_option_value "$1" "$#"; CONTROLLER_URL="$2"; shift 2 ;;
        --xcode-org-id) require_option_value "$1" "$#"; XCODE_ORG_ID="$2"; shift 2 ;;
        --xcode-signing-id) require_option_value "$1" "$#"; XCODE_SIGNING_ID="$2"; shift 2 ;;
        --updated-wda-bundle-id) require_option_value "$1" "$#"; UPDATED_WDA_BUNDLE_ID="$2"; shift 2 ;;
        --target-dir) require_option_value "$1" "$#"; TARGET_DIR="$2"; shift 2 ;;
        --kit-state-dir) require_option_value "$1" "$#"; STATE_DIR="$2"; shift 2 ;;
        --help|-h) NON_INTERACTIVE=1; usage; exit 0 ;;
        *)
            printf 'Error: unknown argument: %s\n' "$1" >&2
            usage >&2
            exit 2
            ;;
    esac
done

RAW_DIR="${STATE_DIR}/raw"
MARKER_DIR="${STATE_DIR}/state"
mkdir -p -- "${RAW_DIR}" "${MARKER_DIR}"
chmod 700 -- "${RAW_DIR}" "${MARKER_DIR}" 2>/dev/null || true

COMPLETED_MARKER="${MARKER_DIR}/04-completed.marker"
NATIVE_OUTCOME_JSON="${RAW_DIR}/03-native-outcome.json"
OUTCOME_JSON="${RAW_DIR}/04-canvas-outcome.json"
STAGE_LOG="${RAW_DIR}/04-canvas.log"
SMOKE_OUT_DIR="${RAW_DIR}/04-canvas-smoke"
RUN_STATE="${RAW_DIR}/run-state.tsv"

utc_now() {
    date -u '+%Y-%m-%dT%H:%M:%SZ'
}

random_hex() {
    local out=""
    if [[ -r /dev/urandom ]] && command -v od >/dev/null 2>&1; then
        out="$(od -An -tx1 -N4 /dev/urandom 2>/dev/null | tr -d ' \t\r\n' || printf '')"
    fi
    if [[ -z "${out}" ]]; then
        out="$(printf '%04x%04x' "$$" "$RANDOM")"
    fi
    printf '%s' "${out}"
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

redact_udid_suffix() {
    local u="$1"
    local len=${#u}
    if [[ -z "${u}" ]]; then
        printf 'missing'
    elif [[ "${len}" -le 6 ]]; then
        printf '***'
    else
        printf '...%s' "${u:$((len - 6))}"
    fi
}

extract_json_string_field() {
    local file_path="$1"
    local field_name="$2"
    [[ -f "${file_path}" ]] || return 1
    awk -v k="${field_name}" '
        match($0, "\"" k "\"[[:space:]]*:[[:space:]]*\"[^\"]*\"") {
            s = substr($0, RSTART, RLENGTH)
            sub("^[^:]*:[[:space:]]*\"", "", s)
            sub("\"$", "", s)
            print s
            exit
        }
    ' "${file_path}"
}

validate_controller_url() {
    local url="$1"
    # Reject embedded userinfo credentials (user:pass@).
    if [[ "${url}" =~ ^[^/]+://[^/@[:space:]]+@ ]]; then
        return 1
    fi
    # Reject whitespace or control characters.
    if [[ "${url}" =~ [[:space:]] ]]; then
        return 1
    fi
    # Reject link-local/metadata and unspecified bind hosts even over HTTPS.
    local host_part=""
    if [[ "${url}" =~ ^https?://(\[[0-9A-Fa-f:]+\]|[^/:?#]+) ]]; then
        host_part="$(printf '%s' "${BASH_REMATCH[1]}" | tr '[:upper:]' '[:lower:]')"
        case "${host_part}" in
            0.0.0.0|"[::]"|"[::0]"|169.254.*|\[fe80:*|\[fe90:*|\[fea0:*|\[feb0:*)
                return 1
                ;;
        esac
    fi
    # Allow HTTPS hosts or loopback HTTP only.
    if [[ "${url}" =~ ^https://[A-Za-z0-9._-]+(:[0-9]+)?(/.*)?$ ]]; then
        return 0
    fi
    if [[ "${url}" =~ ^https://\[[0-9A-Fa-f:]+\](:[0-9]+)?(/.*)?$ ]]; then
        return 0
    fi
    if [[ "${url}" =~ ^http://(127\.0\.0\.1|localhost|\[::1\])(:[0-9]+)?(/.*)?$ ]]; then
        return 0
    fi
    return 1
}

classify_comparison() {
    local native_st="$1"
    local canvas_st="$2"
    if [[ "${native_st}" == "pending" || "${native_st}" == "skipped" || "${native_st}" == "unknown" ]]; then
        printf 'pending_physical_hardware'
    elif [[ "${native_st}" != "passed" ]]; then
        printf 'native_failure_upstream_or_env'
    elif [[ "${canvas_st}" == "passed" ]]; then
        printf 'both_passed'
    elif [[ "${canvas_st}" == "skipped" || "${canvas_st}" == "pending" ]]; then
        printf 'pending_physical_hardware'
    else
        printf 'canvas_adapter_defect'
    fi
}

write_outcome_json() {
    local status="$1"
    local rc="$2"
    local reason="$3"
    local run_marker="$4"
    local udid_suffix="$5"
    local native_status="$6"
    local native_marker="$7"
    local divergence="$8"
    local remote_status="$9"
    local remote_detail="${10}"
    local next_action="${11}"
    local tmp="${OUTCOME_JSON}.tmp.$$"
    cat > "${tmp}" <<EOF
{
  "schema_version": "canvas.mac-canvas-smoke-stage/1",
  "stage": "04-Test-Canvas",
  "recorded_at_utc": "$(json_escape "$(utc_now)")",
  "status": "$(json_escape "${status}")",
  "exit_code": ${rc},
  "reason": "$(json_escape "${reason}")",
  "execution_scope": "canvas_local",
  "run_marker": "$(json_escape "${run_marker}")",
  "native_run_marker": "$(json_escape "${native_marker}")",
  "native_status": "$(json_escape "${native_status}")",
  "divergence_classification": "$(json_escape "${divergence}")",
  "device_udid_redacted": "$(json_escape "${udid_suffix}")",
  "remote_controller_test": {
    "status": "$(json_escape "${remote_status}")",
    "controller_supplied": $(if [[ -n "${CONTROLLER_URL}" ]]; then printf 'true'; else printf 'false'; fi),
    "detail": "$(json_escape "${remote_detail}")"
  },
  "smoke_result_path": "$(json_escape "${SMOKE_OUT_DIR}/smoke_result.json")",
  "next_action": "$(json_escape "${next_action}")"
}
EOF
    mv -f -- "${tmp}" "${OUTCOME_JSON}"
}

if [[ -f "${COMPLETED_MARKER}" && "${FORCE_REPLAY}" -eq 0 ]]; then
    prior_info="$(tr '\r\n' ' ' < "${COMPLETED_MARKER}" 2>/dev/null || printf 'completed')"
    printf 'Stage 04 already completed (%s).\n' "${prior_info}"
    printf 'Skipping replay cleanly. Pass --force-replay to repeat this test on a device.\n'
    record_run_state "04-Test-Canvas" "skipped_already_completed" "0" "marker_present"
    exit 0
fi

: > "${STAGE_LOG}"
RUN_MARKER="PUMA-CANVAS-$(date -u +%Y%m%dT%H%M%SZ)-$(random_hex)"
NATIVE_STATUS="$(extract_json_string_field "${NATIVE_OUTCOME_JSON}" "status" || printf 'unknown')"
NATIVE_MARKER="$(extract_json_string_field "${NATIVE_OUTCOME_JSON}" "run_marker" || printf '')"

printf '[%s] PUMA Canvas macOS Acceptance Kit - Stage 04 (Test Canvas)\n' "$(utc_now)" | tee -a "${STAGE_LOG}"
printf 'Run marker: %s\n' "${RUN_MARKER}" | tee -a "${STAGE_LOG}"

if [[ -n "${NATIVE_MARKER}" && "${RUN_MARKER}" == "${NATIVE_MARKER}" ]]; then
    RUN_MARKER="${RUN_MARKER}-2"
fi

# Validate optional --controller-url strictly (zero plain HTTP off-loopback, zero userinfo).
REMOTE_STATUS="not_requested_omitted"
REMOTE_DETAIL="No --controller-url was supplied; Windows-to-Mac remote test did not run."
if [[ -n "${CONTROLLER_URL}" ]]; then
    if ! validate_controller_url "${CONTROLLER_URL}"; then
        next_act="Supply --controller-url using https:// (or http://127.0.0.1 / http://localhost / http://[::1]) with no embedded credentials."
        printf 'Error: rejected insecure or invalid --controller-url.\nNext action: %s\n' "${next_act}" | tee -a "${STAGE_LOG}" >&2
        write_outcome_json "failed" 2 "invalid_controller_url" "${RUN_MARKER}" "none" "${NATIVE_STATUS}" "${NATIVE_MARKER}" "pending_physical_hardware" "rejected_invalid_url" "Rejected non-HTTPS off-loopback or credential-bearing controller URL." "${next_act}"
        record_run_state "04-Test-Canvas" "failed" "2" "invalid_controller_url"
        exit 2
    fi
    REMOTE_STATUS="configured_health_probe_only"
    REMOTE_DETAIL="Controller URL validated (TLS verification preserved)."
fi

if [[ "$(uname -s 2>/dev/null || printf 'unknown')" != "Darwin" && "${DRY_RUN}" -eq 0 ]]; then
    if [[ -n "${CONTROLLER_URL}" ]]; then
        if command -v curl >/dev/null 2>&1; then
            if curl --silent --show-error --fail --max-time 5 --proto '=https,http' "${CONTROLLER_URL%/}/health" >/dev/null 2>&1; then
                REMOTE_STATUS="health_reachable"
                REMOTE_DETAIL="GET /health succeeded over validated URL (full remote mission requires paired Mac node)."
            else
                REMOTE_STATUS="health_unreachable"
                REMOTE_DETAIL="GET /health did not succeed over validated URL (TLS verification was kept enabled)."
            fi
        else
            REMOTE_STATUS="curl_unavailable"
            REMOTE_DETAIL="curl is not installed; remote controller health probe did not run."
        fi
    fi
    next_act="Run 04-Test-Canvas.command on the Apple Silicon macOS host after completing 03-Test-Native-PUMA.command."
    printf 'Skipped local iOS Canvas test: requires macOS (Darwin).\nRemote test status: %s (%s)\n' "${REMOTE_STATUS}" "${REMOTE_DETAIL}" | tee -a "${STAGE_LOG}"
    write_outcome_json "skipped" 0 "non_darwin_host" "${RUN_MARKER}" "none" "${NATIVE_STATUS}" "${NATIVE_MARKER}" "$(classify_comparison "${NATIVE_STATUS}" "skipped")" "${REMOTE_STATUS}" "${REMOTE_DETAIL}" "${next_act}"
    record_run_state "04-Test-Canvas" "skipped" "0" "non_darwin_host;remote=${REMOTE_STATUS}"
    exit 0
fi

MANAGED_PY="${TARGET_DIR}/venv/bin/python"
if [[ ! -x "${MANAGED_PY}" ]]; then
    if [[ "${DRY_RUN}" -eq 1 ]]; then
        next_act="Run 02-Provision.command on macOS before running Canvas comparison."
        write_outcome_json "skipped" 0 "dry_run_no_runtime" "${RUN_MARKER}" "$(redact_udid_suffix "${DEVICE_UDID}")" "${NATIVE_STATUS}" "${NATIVE_MARKER}" "pending_physical_hardware" "${REMOTE_STATUS}" "${REMOTE_DETAIL}" "${next_act}"
        record_run_state "04-Test-Canvas" "skipped" "0" "dry_run_no_runtime"
        exit 0
    fi
    next_act="Run 02-Provision.command to install the managed runtime at ${TARGET_DIR}, then re-run 04-Test-Canvas.command."
    printf 'Blocked: managed runtime Python not found at %s.\n' "${MANAGED_PY}" | tee -a "${STAGE_LOG}" >&2
    write_outcome_json "blocked" 2 "managed_runtime_missing" "${RUN_MARKER}" "none" "${NATIVE_STATUS}" "${NATIVE_MARKER}" "pending_physical_hardware" "${REMOTE_STATUS}" "${REMOTE_DETAIL}" "${next_act}"
    record_run_state "04-Test-Canvas" "blocked" "2" "managed_runtime_missing"
    exit 2
fi

if [[ ! -f "${KIT_ROOT}/puma_canvas/ios_smoke.py" ]]; then
    next_act="Re-extract the complete PUMA-Canvas-Mac-Acceptance archive so puma_canvas/ios_smoke.py is present."
    printf 'Blocked: puma_canvas/ios_smoke.py not found under %s.\n' "${KIT_ROOT}" | tee -a "${STAGE_LOG}" >&2
    write_outcome_json "blocked" 2 "ios_smoke_missing" "${RUN_MARKER}" "none" "${NATIVE_STATUS}" "${NATIVE_MARKER}" "pending_physical_hardware" "${REMOTE_STATUS}" "${REMOTE_DETAIL}" "${next_act}"
    record_run_state "04-Test-Canvas" "blocked" "2" "ios_smoke_missing"
    exit 2
fi

SELECTED_LABEL="supplied"
if [[ -z "${DEVICE_UDID}" && "${DRY_RUN}" -eq 0 ]]; then
    if ! command -v xcrun >/dev/null 2>&1; then
        next_act="Install Xcode from the App Store and configure xcode-select, then re-run 04-Test-Canvas.command."
        write_outcome_json "blocked" 2 "xcrun_missing" "${RUN_MARKER}" "none" "${NATIVE_STATUS}" "${NATIVE_MARKER}" "pending_physical_hardware" "${REMOTE_STATUS}" "${REMOTE_DETAIL}" "${next_act}"
        record_run_state "04-Test-Canvas" "blocked" "2" "xcrun_missing"
        exit 2
    fi

    DEV_LIST_RAW="$(xcrun xctrace list devices 2>&1 || true)"
    DEV_NAMES=()
    DEV_UDIDS=()
    IN_DEVICES=0
    while IFS= read -r line; do
        case "${line}" in
            "== Devices ==") IN_DEVICES=1; continue ;;
            "== "*) IN_DEVICES=0; continue ;;
        esac
        [[ "${IN_DEVICES}" -eq 1 && -n "${line}" ]] || continue
        if [[ "${line}" =~ ^(.*[^[:space:]])[[:space:]]+\(([0-9A-Fa-f]{8}-[0-9A-Fa-f]{16}|[0-9A-Fa-f]{40})\)[[:space:]]*$ ]]; then
            cand_label="${BASH_REMATCH[1]}"
            cand_udid="${BASH_REMATCH[2]}"
            case "${cand_label}" in
                *iPhone*|*iPad*|*iPod*)
                    DEV_NAMES+=("${cand_label}")
                    DEV_UDIDS+=("${cand_udid}")
                    ;;
            esac
        fi
    done <<< "${DEV_LIST_RAW}"

    DEV_COUNT=${#DEV_UDIDS[@]}
    if [[ "${DEV_COUNT}" -eq 0 ]]; then
        next_act="Connect the iPhone via USB, unlock it, trust this Mac, enable Developer Mode, then re-run 04-Test-Canvas.command."
        write_outcome_json "blocked" 2 "no_connected_device" "${RUN_MARKER}" "none" "${NATIVE_STATUS}" "${NATIVE_MARKER}" "pending_physical_hardware" "${REMOTE_STATUS}" "${REMOTE_DETAIL}" "${next_act}"
        record_run_state "04-Test-Canvas" "blocked" "2" "no_connected_device"
        exit 2
    elif [[ "${DEV_COUNT}" -eq 1 ]]; then
        DEVICE_UDID="${DEV_UDIDS[0]}"
        SELECTED_LABEL="${DEV_NAMES[0]}"
    elif [[ "${NON_INTERACTIVE}" -eq 0 && -t 0 ]]; then
        printf '\nConnected iOS devices:\n'
        idx=0
        while [[ "${idx}" -lt "${DEV_COUNT}" ]]; do
            printf '  %d) %s (%s)\n' "$((idx + 1))" "${DEV_NAMES[${idx}]}" "$(redact_udid_suffix "${DEV_UDIDS[${idx}]}")"
            idx=$((idx + 1))
        done
        printf 'Enter device number [1-%d]: ' "${DEV_COUNT}"
        choice=""
        read -r choice || true
        if ! [[ "${choice}" =~ ^[0-9]+$ ]] || [[ "${choice}" -lt 1 || "${choice}" -gt "${DEV_COUNT}" ]]; then
            next_act="Re-run 04-Test-Canvas.command and select a valid device number."
            write_outcome_json "blocked" 2 "invalid_device_selection" "${RUN_MARKER}" "none" "${NATIVE_STATUS}" "${NATIVE_MARKER}" "pending_physical_hardware" "${REMOTE_STATUS}" "${REMOTE_DETAIL}" "${next_act}"
            record_run_state "04-Test-Canvas" "blocked" "2" "invalid_device_selection"
            exit 2
        fi
        sel_idx=$((choice - 1))
        DEVICE_UDID="${DEV_UDIDS[${sel_idx}]}"
        SELECTED_LABEL="${DEV_NAMES[${sel_idx}]}"
    else
        next_act="Pass --udid or run interactively when multiple devices are connected."
        write_outcome_json "blocked" 2 "multiple_devices_need_selection" "${RUN_MARKER}" "none" "${NATIVE_STATUS}" "${NATIVE_MARKER}" "pending_physical_hardware" "${REMOTE_STATUS}" "${REMOTE_DETAIL}" "${next_act}"
        record_run_state "04-Test-Canvas" "blocked" "2" "multiple_devices_need_selection"
        exit 2
    fi
fi

UDID_SUFFIX="$(redact_udid_suffix "${DEVICE_UDID}")"

if [[ "${DRY_RUN}" -eq 0 ]]; then
    if [[ "${CONSENT_YES}" -eq 1 ]]; then
        printf 'Device consent supplied via --yes.\n' >> "${STAGE_LOG}"
    elif [[ "${NON_INTERACTIVE}" -eq 0 && -t 0 ]]; then
        printf '\nAbout to run the equivalent local Canvas Safari smoke comparison.\n'
        printf '  Device: %s (%s)\n' "${SELECTED_LABEL}" "${UDID_SUFFIX}"
        printf '  Run marker: %s (distinct from native marker: %s)\n' "${RUN_MARKER}" "${NATIVE_MARKER:-none}"
        printf 'Proceed and open Safari on this device? [y/N]: '
        reply=""
        read -r reply || true
        case "${reply}" in
            y|Y|yes|YES) ;;
            *)
                next_act="Re-run 04-Test-Canvas.command and enter y when ready."
                write_outcome_json "blocked" 2 "operator_declined" "${RUN_MARKER}" "${UDID_SUFFIX}" "${NATIVE_STATUS}" "${NATIVE_MARKER}" "pending_physical_hardware" "${REMOTE_STATUS}" "${REMOTE_DETAIL}" "${next_act}"
                record_run_state "04-Test-Canvas" "blocked" "2" "operator_declined"
                exit 2
                ;;
        esac
    else
        next_act="Pass --yes in non-interactive mode (or run interactively and enter y) to authorise device execution."
        write_outcome_json "blocked" 2 "consent_required" "${RUN_MARKER}" "${UDID_SUFFIX}" "${NATIVE_STATUS}" "${NATIVE_MARKER}" "pending_physical_hardware" "${REMOTE_STATUS}" "${REMOTE_DETAIL}" "${next_act}"
        record_run_state "04-Test-Canvas" "blocked" "2" "consent_required"
        exit 2
    fi
fi

if [[ -n "${CONTROLLER_URL}" ]]; then
    if command -v curl >/dev/null 2>&1; then
        if curl --silent --show-error --fail --max-time 5 --proto '=https,http' "${CONTROLLER_URL%/}/health" >/dev/null 2>&1; then
            REMOTE_STATUS="health_reachable"
            REMOTE_DETAIL="GET /health succeeded over validated URL (full remote mission requires paired remote node and controller session)."
        else
            REMOTE_STATUS="health_unreachable"
            REMOTE_DETAIL="GET /health did not succeed over validated URL (TLS verification remained enabled)."
        fi
    else
        REMOTE_STATUS="curl_unavailable"
        REMOTE_DETAIL="curl is not installed; remote controller health probe did not run."
    fi
    printf 'Optional remote controller probe: %s (%s)\n' "${REMOTE_STATUS}" "${REMOTE_DETAIL}" | tee -a "${STAGE_LOG}"
fi

mkdir -p -- "${SMOKE_OUT_DIR}"

HELP_TEXT="$("${MANAGED_PY}" -s -c '
import runpy, sys
sys.path.insert(0, sys.argv[1])
sys.argv = ["puma_canvas.ios_smoke", "--help"]
runpy.run_module("puma_canvas.ios_smoke", run_name="__main__")
' "${KIT_ROOT}" 2>&1 || true)"

SMOKE_ARGV=(--output "${SMOKE_OUT_DIR}" --appium-url "${APPIUM_URL}" --compare-canvas)
if [[ -n "${DEVICE_UDID}" ]]; then
    SMOKE_ARGV+=(--udid "${DEVICE_UDID}")
fi
if [[ "${SERVE_TEST_PAGE}" -eq 1 ]] && printf '%s' "${HELP_TEXT}" | grep -q -- '--serve-test-page'; then
    SMOKE_ARGV+=(--serve-test-page)
elif [[ -n "${SMOKE_URL}" ]]; then
    SMOKE_ARGV+=(--url "${SMOKE_URL}")
elif printf '%s' "${HELP_TEXT}" | grep -q -- '--serve-test-page'; then
    SMOKE_ARGV+=(--serve-test-page)
else
    SMOKE_ARGV+=(--url "https://example.com/")
fi
if printf '%s' "${HELP_TEXT}" | grep -q -- '--run-marker'; then
    SMOKE_ARGV+=(--run-marker "${RUN_MARKER}")
fi
if printf '%s' "${HELP_TEXT}" | grep -q -- '--execution-scope'; then
    SMOKE_ARGV+=(--execution-scope "canvas_local")
fi
if [[ -n "${XCODE_ORG_ID}" ]]; then
    SMOKE_ARGV+=(--xcode-org-id "${XCODE_ORG_ID}")
fi
if [[ -n "${XCODE_SIGNING_ID}" ]]; then
    SMOKE_ARGV+=(--xcode-signing-id "${XCODE_SIGNING_ID}")
fi
if [[ -n "${UPDATED_WDA_BUNDLE_ID}" ]]; then
    SMOKE_ARGV+=(--updated-wda-bundle-id "${UPDATED_WDA_BUNDLE_ID}")
fi
if [[ "${DRY_RUN}" -eq 1 ]]; then
    SMOKE_ARGV+=(--dry-run)
fi

printf 'Invoking puma_canvas.ios_smoke (scope=canvas_local)...\n' | tee -a "${STAGE_LOG}"
SMOKE_RC=0
if "${MANAGED_PY}" -s -c '
import runpy, sys
kit_root = sys.argv[1]
sys.path.insert(0, kit_root)
sys.argv = ["puma_canvas.ios_smoke"] + sys.argv[2:]
runpy.run_module("puma_canvas.ios_smoke", run_name="__main__")
' "${KIT_ROOT}" "${SMOKE_ARGV[@]}" >> "${STAGE_LOG}" 2>&1; then
    SMOKE_RC=0
else
    SMOKE_RC=$?
fi

if [[ "${DRY_RUN}" -eq 1 ]]; then
    next_act="Dry-run completed without touching hardware. Run without --dry-run on macOS with a connected iPhone."
    write_outcome_json "skipped" 0 "dry_run" "${RUN_MARKER}" "${UDID_SUFFIX}" "${NATIVE_STATUS}" "${NATIVE_MARKER}" "pending_physical_hardware" "${REMOTE_STATUS}" "${REMOTE_DETAIL}" "${next_act}"
    record_run_state "04-Test-Canvas" "skipped" "0" "dry_run;remote=${REMOTE_STATUS}"
    printf '\nStage 04 dry-run complete.\n'
    exit 0
fi

if [[ "${SMOKE_RC}" -eq 0 ]]; then
    DIV="$(classify_comparison "${NATIVE_STATUS}" "passed")"
    MARKER_TMP="${COMPLETED_MARKER}.tmp.$$"
    printf 'stage=04-Test-Canvas\nstatus=passed\nrun_marker=%s\ncompleted_at_utc=%s\n' \
        "${RUN_MARKER}" "$(utc_now)" > "${MARKER_TMP}"
    mv -f -- "${MARKER_TMP}" "${COMPLETED_MARKER}"
    next_act="Run 05-Export-Evidence.command to generate the sanitised shareable summary and SHA-256 manifest."
    write_outcome_json "passed" 0 "ok" "${RUN_MARKER}" "${UDID_SUFFIX}" "${NATIVE_STATUS}" "${NATIVE_MARKER}" "${DIV}" "${REMOTE_STATUS}" "${REMOTE_DETAIL}" "${next_act}"
    record_run_state "04-Test-Canvas" "passed" "0" "marker=${RUN_MARKER};divergence=${DIV};remote=${REMOTE_STATUS}"
    printf '\nStage 04 passed (comparison=%s). Completion marker written to: %s\n' "${DIV}" "${COMPLETED_MARKER}"
    exit 0
elif [[ "${SMOKE_RC}" -eq 2 ]]; then
    DIV="$(classify_comparison "${NATIVE_STATUS}" "blocked")"
    next_act="Resolve blockers in raw/04-canvas-smoke/smoke_result.json and re-run 04-Test-Canvas.command."
    write_outcome_json "blocked" 2 "smoke_prerequisites_blocked" "${RUN_MARKER}" "${UDID_SUFFIX}" "${NATIVE_STATUS}" "${NATIVE_MARKER}" "${DIV}" "${REMOTE_STATUS}" "${REMOTE_DETAIL}" "${next_act}"
    record_run_state "04-Test-Canvas" "blocked" "2" "smoke_prerequisites_blocked"
    exit 2
else
    DIV="$(classify_comparison "${NATIVE_STATUS}" "failed")"
    next_act="Inspect raw/04-canvas-smoke/smoke.log and compare against Stage 03 (classification: ${DIV})."
    write_outcome_json "failed" "${SMOKE_RC}" "canvas_smoke_failed" "${RUN_MARKER}" "${UDID_SUFFIX}" "${NATIVE_STATUS}" "${NATIVE_MARKER}" "${DIV}" "${REMOTE_STATUS}" "${REMOTE_DETAIL}" "${next_act}"
    record_run_state "04-Test-Canvas" "failed" "${SMOKE_RC}" "canvas_smoke_failed;divergence=${DIV}"
    exit "${SMOKE_RC}"
fi
