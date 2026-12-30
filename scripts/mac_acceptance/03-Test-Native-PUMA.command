#!/usr/bin/env bash
set -euo pipefail

# Stage 03: Native pinned PUMA Safari smoke test outside Canvas.
# Auto-discovers connected iOS devices via `xcrun xctrace list devices` (no manual
# UDID transcription), prevents unintended replay via state/03-completed.marker,
# asks explicit operator consent before touching any device, and tags runs with a
# distinct PUMA-NATIVE-... marker.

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
XCODE_ORG_ID=""
XCODE_SIGNING_ID=""
UPDATED_WDA_BUNDLE_ID=""

usage() {
    cat <<'EOF'
Usage: 03-Test-Native-PUMA.command [options]

Options:
  --non-interactive              Do not prompt or pause before exit
  --yes                          Provide explicit consent to run on the selected device
  --force-replay                 Repeat stage even if state/03-completed.marker exists
  --dry-run                      Emit an honest pending result without contacting a device
  --udid <udid>                  Optional explicit UDID (skips numbered xctrace menu)
  --url <url>                    Target HTTP/HTTPS URL for Safari visit_url_new_tab
  --serve-test-page              Use local built-in test page when supported by ios_smoke.py
  --appium-url <url>             Appium server URL (default: http://127.0.0.1:4723)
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

COMPLETED_MARKER="${MARKER_DIR}/03-completed.marker"
OUTCOME_JSON="${RAW_DIR}/03-native-outcome.json"
STAGE_LOG="${RAW_DIR}/03-native.log"
SMOKE_OUT_DIR="${RAW_DIR}/03-native-smoke"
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

write_outcome_json() {
    local status="$1"
    local rc="$2"
    local reason="$3"
    local run_marker="$4"
    local udid_suffix="$5"
    local next_action="$6"
    local tmp="${OUTCOME_JSON}.tmp.$$"
    cat > "${tmp}" <<EOF
{
  "schema_version": "canvas.mac-native-smoke-stage/1",
  "stage": "03-Test-Native-PUMA",
  "recorded_at_utc": "$(json_escape "$(utc_now)")",
  "status": "$(json_escape "${status}")",
  "exit_code": ${rc},
  "reason": "$(json_escape "${reason}")",
  "execution_scope": "native_puma",
  "run_marker": "$(json_escape "${run_marker}")",
  "device_udid_redacted": "$(json_escape "${udid_suffix}")",
  "smoke_result_path": "$(json_escape "${SMOKE_OUT_DIR}/smoke_result.json")",
  "next_action": "$(json_escape "${next_action}")"
}
EOF
    mv -f -- "${tmp}" "${OUTCOME_JSON}"
}

# Check replay-prevention marker BEFORE touching any device or prompting.
if [[ -f "${COMPLETED_MARKER}" && "${FORCE_REPLAY}" -eq 0 ]]; then
    prior_info="$(tr '\r\n' ' ' < "${COMPLETED_MARKER}" 2>/dev/null || printf 'completed')"
    printf 'Stage 03 already completed (%s).\n' "${prior_info}"
    printf 'Skipping replay cleanly. Pass --force-replay to repeat this test on a device.\n'
    record_run_state "03-Test-Native-PUMA" "skipped_already_completed" "0" "marker_present"
    exit 0
fi

: > "${STAGE_LOG}"
RUN_MARKER="PUMA-NATIVE-$(date -u +%Y%m%dT%H%M%SZ)-$(random_hex)"
printf '[%s] PUMA Canvas macOS Acceptance Kit - Stage 03 (Test Native PUMA)\n' "$(utc_now)" | tee -a "${STAGE_LOG}"
printf 'Run marker: %s\n' "${RUN_MARKER}" | tee -a "${STAGE_LOG}"
if [[ "${FORCE_REPLAY}" -eq 1 && -f "${COMPLETED_MARKER}" ]]; then
    printf 'Explicit --force-replay supplied; prior completion marker will be replaced on pass.\n' | tee -a "${STAGE_LOG}"
fi

if [[ "$(uname -s 2>/dev/null || printf 'unknown')" != "Darwin" && "${DRY_RUN}" -eq 0 ]]; then
    msg="Physical iOS execution requires macOS (Darwin) with Xcode and Appium XCUITest."
    next_act="Run 03-Test-Native-PUMA.command on the Apple Silicon macOS host with a trusted USB-connected iPhone."
    printf 'Skipped: %s\n' "${msg}" | tee -a "${STAGE_LOG}"
    write_outcome_json "skipped" 0 "non_darwin_host" "${RUN_MARKER}" "none" "${next_act}"
    record_run_state "03-Test-Native-PUMA" "skipped" "0" "non_darwin_host"
    exit 0
fi

MANAGED_PY="${TARGET_DIR}/venv/bin/python"
if [[ ! -x "${MANAGED_PY}" ]]; then
    if [[ "${DRY_RUN}" -eq 1 ]]; then
        msg="Managed runtime not installed; dry-run recorded honestly without device contact."
        next_act="Run 02-Provision.command on macOS to install the managed runtime before executing native smoke tests."
        write_outcome_json "skipped" 0 "dry_run_no_runtime" "${RUN_MARKER}" "$(redact_udid_suffix "${DEVICE_UDID}")" "${next_act}"
        record_run_state "03-Test-Native-PUMA" "skipped" "0" "dry_run_no_runtime"
        exit 0
    fi
    next_act="Run 02-Provision.command to install the managed runtime at ${TARGET_DIR}, then re-run 03-Test-Native-PUMA.command."
    printf 'Blocked: managed runtime Python not found at %s.\n' "${MANAGED_PY}" | tee -a "${STAGE_LOG}" >&2
    write_outcome_json "blocked" 2 "managed_runtime_missing" "${RUN_MARKER}" "none" "${next_act}"
    record_run_state "03-Test-Native-PUMA" "blocked" "2" "managed_runtime_missing"
    exit 2
fi

if [[ ! -f "${KIT_ROOT}/puma_canvas/ios_smoke.py" ]]; then
    next_act="Re-extract the complete PUMA-Canvas-Mac-Acceptance archive so puma_canvas/ios_smoke.py is present."
    printf 'Blocked: puma_canvas/ios_smoke.py not found under %s.\n' "${KIT_ROOT}" | tee -a "${STAGE_LOG}" >&2
    write_outcome_json "blocked" 2 "ios_smoke_missing" "${RUN_MARKER}" "none" "${next_act}"
    record_run_state "03-Test-Native-PUMA" "blocked" "2" "ios_smoke_missing"
    exit 2
fi

# Auto-discover USB-connected iPhones via `xcrun xctrace list devices`.
SELECTED_LABEL="supplied"
if [[ -z "${DEVICE_UDID}" && "${DRY_RUN}" -eq 0 ]]; then
    if ! command -v xcrun >/dev/null 2>&1; then
        next_act="Install Xcode from the App Store and run xcode-select -s /Applications/Xcode.app/Contents/Developer, then re-run 03-Test-Native-PUMA.command."
        printf 'Blocked: xcrun is not available on PATH.\n' | tee -a "${STAGE_LOG}" >&2
        write_outcome_json "blocked" 2 "xcrun_missing" "${RUN_MARKER}" "none" "${next_act}"
        record_run_state "03-Test-Native-PUMA" "blocked" "2" "xcrun_missing"
        exit 2
    fi

    DEV_LIST_RAW="$(xcrun xctrace list devices 2>&1 || true)"
    DEV_NAMES=()
    DEV_UDIDS=()
    IN_DEVICES=0
    while IFS= read -r line; do
        case "${line}" in
            "== Devices ==")
                IN_DEVICES=1
                continue
                ;;
            "== "*)
                IN_DEVICES=0
                continue
                ;;
        esac
        [[ "${IN_DEVICES}" -eq 1 ]] || continue
        [[ -n "${line}" ]] || continue
        # Match lines ending in (<UDID>), preferring iPhone/iPad entries and excluding host Mac lines.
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
        next_act="Connect the iPhone via USB, unlock it, trust this Mac on the device, enable Developer Mode in iOS Settings > Privacy & Security, then re-run 03-Test-Native-PUMA.command."
        printf 'Blocked: no connected iPhone or iPad was detected by xcrun xctrace list devices.\n' | tee -a "${STAGE_LOG}" >&2
        write_outcome_json "blocked" 2 "no_connected_device" "${RUN_MARKER}" "none" "${next_act}"
        record_run_state "03-Test-Native-PUMA" "blocked" "2" "no_connected_device"
        exit 2
    fi

    if [[ "${DEV_COUNT}" -eq 1 ]]; then
        DEVICE_UDID="${DEV_UDIDS[0]}"
        SELECTED_LABEL="${DEV_NAMES[0]}"
        printf 'Detected one connected iOS device: %s (%s)\n' "${SELECTED_LABEL}" "$(redact_udid_suffix "${DEVICE_UDID}")" | tee -a "${STAGE_LOG}"
    elif [[ "${NON_INTERACTIVE}" -eq 0 && -t 0 ]]; then
        printf '\nConnected iOS devices (select by number; no manual UDID entry needed):\n'
        idx=0
        while [[ "${idx}" -lt "${DEV_COUNT}" ]]; do
            printf '  %d) %s (%s)\n' "$((idx + 1))" "${DEV_NAMES[${idx}]}" "$(redact_udid_suffix "${DEV_UDIDS[${idx}]}")"
            idx=$((idx + 1))
        done
        printf 'Enter device number [1-%d]: ' "${DEV_COUNT}"
        choice=""
        read -r choice || true
        if ! [[ "${choice}" =~ ^[0-9]+$ ]] || [[ "${choice}" -lt 1 || "${choice}" -gt "${DEV_COUNT}" ]]; then
            next_act="Re-run 03-Test-Native-PUMA.command and enter a valid device number from the menu."
            printf 'Blocked: invalid device selection.\n' | tee -a "${STAGE_LOG}" >&2
            write_outcome_json "blocked" 2 "invalid_device_selection" "${RUN_MARKER}" "none" "${next_act}"
            record_run_state "03-Test-Native-PUMA" "blocked" "2" "invalid_device_selection"
            exit 2
        fi
        sel_idx=$((choice - 1))
        DEVICE_UDID="${DEV_UDIDS[${sel_idx}]}"
        SELECTED_LABEL="${DEV_NAMES[${sel_idx}]}"
    else
        next_act="Multiple iOS devices are connected. Pass --udid or run interactively to select from the numbered menu."
        printf 'Blocked: multiple devices detected in non-interactive mode without --udid.\n' | tee -a "${STAGE_LOG}" >&2
        write_outcome_json "blocked" 2 "multiple_devices_need_selection" "${RUN_MARKER}" "none" "${next_act}"
        record_run_state "03-Test-Native-PUMA" "blocked" "2" "multiple_devices_need_selection"
        exit 2
    fi
fi

UDID_SUFFIX="$(redact_udid_suffix "${DEVICE_UDID}")"

if [[ "${DRY_RUN}" -eq 0 ]]; then
    if [[ "${CONSENT_YES}" -eq 1 ]]; then
        printf 'Device consent supplied via --yes.\n' >> "${STAGE_LOG}"
    elif [[ "${NON_INTERACTIVE}" -eq 0 && -t 0 ]]; then
        printf '\nAbout to run the native pinned PUMA Safari smoke test outside Canvas.\n'
        printf '  Device: %s (%s)\n' "${SELECTED_LABEL}" "${UDID_SUFFIX}"
        printf '  Run marker: %s\n' "${RUN_MARKER}"
        printf 'Proceed and open Safari on this device? [y/N]: '
        reply=""
        read -r reply || true
        case "${reply}" in
            y|Y|yes|YES) ;;
            *)
                next_act="Re-run 03-Test-Native-PUMA.command and enter y when ready to touch the selected iPhone."
                printf 'Native smoke cancelled by operator.\n' | tee -a "${STAGE_LOG}"
                write_outcome_json "blocked" 2 "operator_declined" "${RUN_MARKER}" "${UDID_SUFFIX}" "${next_act}"
                record_run_state "03-Test-Native-PUMA" "blocked" "2" "operator_declined"
                exit 2
                ;;
        esac
    else
        next_act="Pass --yes in non-interactive mode (or run interactively and enter y) to authorise device execution."
        printf 'Blocked: explicit consent is required before touching an iOS device.\n' | tee -a "${STAGE_LOG}" >&2
        write_outcome_json "blocked" 2 "consent_required" "${RUN_MARKER}" "${UDID_SUFFIX}" "${next_act}"
        record_run_state "03-Test-Native-PUMA" "blocked" "2" "consent_required"
        exit 2
    fi
fi

mkdir -p -- "${SMOKE_OUT_DIR}"

# Detect optional CLI flags supported by the bundled ios_smoke.py version.
HELP_TEXT="$("${MANAGED_PY}" -s -c '
import runpy, sys
sys.path.insert(0, sys.argv[1])
sys.argv = ["puma_canvas.ios_smoke", "--help"]
runpy.run_module("puma_canvas.ios_smoke", run_name="__main__")
' "${KIT_ROOT}" 2>&1 || true)"

SMOKE_ARGV=(--output "${SMOKE_OUT_DIR}" --appium-url "${APPIUM_URL}")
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
    SMOKE_ARGV+=(--execution-scope "native_puma")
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

printf 'Invoking puma_canvas.ios_smoke (scope=native_puma)...\n' | tee -a "${STAGE_LOG}"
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
    write_outcome_json "skipped" 0 "dry_run" "${RUN_MARKER}" "${UDID_SUFFIX}" "${next_act}"
    record_run_state "03-Test-Native-PUMA" "skipped" "0" "dry_run"
    printf '\nStage 03 dry-run complete.\n'
    exit 0
fi

if [[ "${SMOKE_RC}" -eq 0 ]]; then
    MARKER_TMP="${COMPLETED_MARKER}.tmp.$$"
    printf 'stage=03-Test-Native-PUMA\nstatus=passed\nrun_marker=%s\ncompleted_at_utc=%s\n' \
        "${RUN_MARKER}" "$(utc_now)" > "${MARKER_TMP}"
    mv -f -- "${MARKER_TMP}" "${COMPLETED_MARKER}"
    next_act="Proceed to 04-Test-Canvas.command to run the equivalent local Canvas comparison with a distinct marker."
    write_outcome_json "passed" 0 "ok" "${RUN_MARKER}" "${UDID_SUFFIX}" "${next_act}"
    record_run_state "03-Test-Native-PUMA" "passed" "0" "marker=${RUN_MARKER}"
    printf '\nStage 03 passed. Completion marker written to: %s\n' "${COMPLETED_MARKER}"
    exit 0
elif [[ "${SMOKE_RC}" -eq 2 ]]; then
    next_act="Resolve the prerequisite blockers recorded in raw/03-native-smoke/smoke_result.json (Xcode, Appium /status, WebDriverAgent signing, or Developer Mode), then re-run 03-Test-Native-PUMA.command."
    write_outcome_json "blocked" 2 "smoke_prerequisites_blocked" "${RUN_MARKER}" "${UDID_SUFFIX}" "${next_act}"
    record_run_state "03-Test-Native-PUMA" "blocked" "2" "smoke_prerequisites_blocked"
    printf '\nStage 03 blocked (exit 2). Review raw/03-native-smoke/smoke_result.json.\n' >&2
    exit 2
else
    next_act="Native pinned PUMA failed before Canvas. Diagnose upstream selector, WebDriverAgent, or device state in raw/03-native-smoke/smoke.log before running 04-Test-Canvas.command."
    write_outcome_json "failed" "${SMOKE_RC}" "native_smoke_failed" "${RUN_MARKER}" "${UDID_SUFFIX}" "${next_act}"
    record_run_state "03-Test-Native-PUMA" "failed" "${SMOKE_RC}" "native_smoke_failed"
    printf '\nStage 03 failed (exit %s). Review raw/03-native-smoke/smoke.log.\n' "${SMOKE_RC}" >&2
    exit "${SMOKE_RC}"
fi
