#!/usr/bin/env bash
set -euo pipefail

# PUMA Canvas macOS Acceptance Kit orchestrator (0.9.0-rc.2).
# Runs stages 01 -> 02 -> 03 -> 04 -> 05 in order.
# On any stage failure, stops dependent stages immediately, runs
# 05-Export-Evidence.command automatically, and prints the failed stage,
# specific next action, and exact output location.

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
NON_INTERACTIVE=0
CONSENT_YES=0
FORCE_REPLAY=0
DRY_RUN=0
SERVE_TEST_PAGE=0
FROM_STAGE=1
SKIP_STAGES=""
STATE_DIR="${KIT_STATE_DIR:-${SCRIPT_DIR}/evidence}"
TARGET_DIR=""
OFFLINE_BUNDLE=""
PYTHON_EXE=""
DEVICE_UDID=""
SMOKE_URL=""
CONTROLLER_URL=""

usage() {
    cat <<'EOF'
Usage: Start.command [options]

Options:
  --from-stage <1-5>        Start orchestration at stage N (default: 1)
  --skip-stage <list>       Stage number(s) to skip (comma-separated or repeatable)
  --non-interactive         Run without interactive pauses or prompts
  --yes                     Pass explicit consent (--yes) to stages 02, 03, and 04
  --force-replay            Pass --force-replay to stages 03 and 04
  --dry-run                 Pass --dry-run to stages 03 and 04
  --serve-test-page         Pass --serve-test-page to stages 03 and 04
  --kit-state-dir <dir>     Override evidence state directory
  --target-dir <dir>        Override managed runtime directory for stage 02+
  --offline-bundle <dir>    Override offline bundle directory for stage 02
  --python <exe>            Override CPython 3.12 interpreter for stage 02
  --udid <udid>             Optional explicit iOS device UDID for stages 03 and 04
  --url <url>               Optional Safari smoke target URL for stages 03 and 04
  --controller-url <url>    Optional Windows Canvas controller URL for stage 04 (HTTPS or loopback HTTP)
  --help                    Show this help text

If macOS Gatekeeper blocks a .command script, open System Settings > Privacy & Security
and select Open Anyway, or right-click the file in Finder and select Open.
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

normalise_stage_num() {
    local raw="$1"
    case "${raw}" in
        1|01|01-Diagnose) printf '1' ;;
        2|02|02-Provision) printf '2' ;;
        3|03|03-Test-Native-PUMA) printf '3' ;;
        4|04|04-Test-Canvas) printf '4' ;;
        5|05|05-Export-Evidence) printf '5' ;;
        *) return 1 ;;
    esac
}

stage_name_for_num() {
    case "$1" in
        1) printf '01-Diagnose' ;;
        2) printf '02-Provision' ;;
        3) printf '03-Test-Native-PUMA' ;;
        4) printf '04-Test-Canvas' ;;
        5) printf '05-Export-Evidence' ;;
    esac
}

next_action_for_stage() {
    case "$1" in
        1) printf 'Inspect shareable/logs/01-host-diag.log and ensure the evidence directory is writable, then re-run 01-Diagnose.command.' ;;
        2) printf 'Inspect shareable/logs/02-dry-run.log and shareable/logs/02-provision.log. Ensure Apple Silicon macOS with CPython 3.12 (>=3.12,<3.13) and a writable --target-dir, then re-run 02-Provision.command.' ;;
        3) printf 'Check USB connection, device trust, Developer Mode, Xcode, Appium /status, and WebDriverAgent signing in shareable/logs/03-native.log, then re-run 03-Test-Native-PUMA.command.' ;;
        4) printf 'Review shareable/logs/04-canvas.log and compare against stage 03 in shareable/SUMMARY.md before re-running 04-Test-Canvas.command.' ;;
        5) printf 'Check disk space and write permissions on the shareable evidence directory, then re-run 05-Export-Evidence.command.' ;;
    esac
}

is_stage_skipped() {
    local num="$1"
    case ",${SKIP_STAGES}," in
        *",${num},"*) return 0 ;;
    esac
    return 1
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
        --from-stage)
            require_option_value "$1" "$#"
            FROM_STAGE="$(normalise_stage_num "$2")" || {
                printf 'Error: invalid --from-stage value: %s (expected 1-5).\n' "$2" >&2
                exit 2
            }
            shift 2
            ;;
        --skip-stage)
            require_option_value "$1" "$#"
            OLD_IFS="${IFS}"
            IFS=','
            for token in $2; do
                norm="$(normalise_stage_num "${token}")" || {
                    IFS="${OLD_IFS}"
                    printf 'Error: invalid --skip-stage value: %s (expected 1-5).\n' "${token}" >&2
                    exit 2
                }
                if [[ -n "${SKIP_STAGES}" ]]; then
                    SKIP_STAGES="${SKIP_STAGES},${norm}"
                else
                    SKIP_STAGES="${norm}"
                fi
            done
            IFS="${OLD_IFS}"
            shift 2
            ;;
        --non-interactive) NON_INTERACTIVE=1; shift ;;
        --yes) CONSENT_YES=1; shift ;;
        --force-replay) FORCE_REPLAY=1; shift ;;
        --dry-run) DRY_RUN=1; shift ;;
        --serve-test-page) SERVE_TEST_PAGE=1; shift ;;
        --kit-state-dir) require_option_value "$1" "$#"; STATE_DIR="$2"; shift 2 ;;
        --target-dir) require_option_value "$1" "$#"; TARGET_DIR="$2"; shift 2 ;;
        --offline-bundle) require_option_value "$1" "$#"; OFFLINE_BUNDLE="$2"; shift 2 ;;
        --python) require_option_value "$1" "$#"; PYTHON_EXE="$2"; shift 2 ;;
        --udid) require_option_value "$1" "$#"; DEVICE_UDID="$2"; shift 2 ;;
        --url) require_option_value "$1" "$#"; SMOKE_URL="$2"; shift 2 ;;
        --controller-url) require_option_value "$1" "$#"; CONTROLLER_URL="$2"; shift 2 ;;
        --help|-h) NON_INTERACTIVE=1; usage; exit 0 ;;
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
RUN_STATE="${RAW_DIR}/run-state.tsv"

utc_now() {
    date -u '+%Y-%m-%dT%H:%M:%SZ'
}

record_run_state() {
    local stage="$1"
    local status="$2"
    local rc="$3"
    local detail="$4"
    printf '%s\t%s\t%s\t%s\t%s\n' "${stage}" "${status}" "${rc}" "$(utc_now)" "${detail}" >> "${RUN_STATE}"
}

export KIT_STATE_DIR="${STATE_DIR}"

printf 'PUMA Canvas macOS Acceptance Kit (0.9.0-rc.2)\n'
printf 'State directory: %s\n' "${STATE_DIR}"
printf 'Starting at stage: %s\n' "$(stage_name_for_num "${FROM_STAGE}")"
if [[ -n "${SKIP_STAGES}" ]]; then
    printf 'Skipping stage number(s): %s\n' "${SKIP_STAGES}"
fi

COMMON_ARGS=(--kit-state-dir "${STATE_DIR}")
if [[ "${NON_INTERACTIVE}" -eq 1 ]]; then
    COMMON_ARGS+=(--non-interactive)
fi

EXPORT_SCRIPT="${SCRIPT_DIR}/05-Export-Evidence.command"

run_stage_with_failure_export() {
    local num="$1"
    local name="$2"
    local script_path="${SCRIPT_DIR}/${name}.command"
    shift 2
    local stage_rc=0

    printf '\n=== Running %s ===\n' "${name}"
    if [[ ! -f "${script_path}" ]]; then
        stage_rc=1
        printf 'Error: missing stage script %s\n' "${script_path}" >&2
    elif bash "${script_path}" "$@"; then
        stage_rc=0
    else
        stage_rc=$?
    fi

    if [[ "${stage_rc}" -ne 0 ]]; then
        local next_act=""
        next_act="$(next_action_for_stage "${num}")"
        printf '\nSTOPPED: %s failed or blocked (exit %s). Dependent stages will not run.\n' "${name}" "${stage_rc}" >&2
        if [[ "${num}" -ne 5 && -f "${EXPORT_SCRIPT}" ]]; then
            printf 'Running 05-Export-Evidence.command automatically...\n' >&2
            bash "${EXPORT_SCRIPT}" --non-interactive --kit-state-dir "${STATE_DIR}" \
                --failed-stage "${name}" \
                --failed-exit "${stage_rc}" \
                --next-action "${next_act}" || true
        fi
        printf '\n--- Acceptance run stopped ---\n' >&2
        printf 'Failed stage:    %s (exit %s)\n' "${name}" "${stage_rc}" >&2
        printf 'Next action:     %s\n' "${next_act}" >&2
        printf 'Output location: %s\n' "${SHAREABLE_DIR}" >&2
        printf 'Summary file:    %s/SUMMARY.md\n' "${SHAREABLE_DIR}" >&2
        printf 'Report JSON:     %s/evidence_report.json\n' "${SHAREABLE_DIR}" >&2
        printf 'Checksums:       %s/SHA256SUMS.txt\n' "${SHAREABLE_DIR}" >&2
        exit "${stage_rc}"
    fi
}

for num in 1 2 3 4 5; do
    name="$(stage_name_for_num "${num}")"
    if [[ "${num}" -lt "${FROM_STAGE}" ]]; then
        continue
    fi
    if is_stage_skipped "${num}"; then
        printf '\n=== Skipping %s (operator requested) ===\n' "${name}"
        record_run_state "${name}" "skipped_by_operator" "0" "skip_stage_flag"
        continue
    fi

    STAGE_ARGS=("${COMMON_ARGS[@]}")
    case "${num}" in
        2)
            if [[ "${CONSENT_YES}" -eq 1 ]]; then STAGE_ARGS+=(--yes); fi
            if [[ -n "${TARGET_DIR}" ]]; then STAGE_ARGS+=(--target-dir "${TARGET_DIR}"); fi
            if [[ -n "${OFFLINE_BUNDLE}" ]]; then STAGE_ARGS+=(--offline-bundle "${OFFLINE_BUNDLE}"); fi
            if [[ -n "${PYTHON_EXE}" ]]; then STAGE_ARGS+=(--python "${PYTHON_EXE}"); fi
            ;;
        3)
            if [[ "${CONSENT_YES}" -eq 1 ]]; then STAGE_ARGS+=(--yes); fi
            if [[ "${FORCE_REPLAY}" -eq 1 ]]; then STAGE_ARGS+=(--force-replay); fi
            if [[ "${DRY_RUN}" -eq 1 ]]; then STAGE_ARGS+=(--dry-run); fi
            if [[ "${SERVE_TEST_PAGE}" -eq 1 ]]; then STAGE_ARGS+=(--serve-test-page); fi
            if [[ -n "${TARGET_DIR}" ]]; then STAGE_ARGS+=(--target-dir "${TARGET_DIR}"); fi
            if [[ -n "${DEVICE_UDID}" ]]; then STAGE_ARGS+=(--udid "${DEVICE_UDID}"); fi
            if [[ -n "${SMOKE_URL}" ]]; then STAGE_ARGS+=(--url "${SMOKE_URL}"); fi
            ;;
        4)
            if [[ "${CONSENT_YES}" -eq 1 ]]; then STAGE_ARGS+=(--yes); fi
            if [[ "${FORCE_REPLAY}" -eq 1 ]]; then STAGE_ARGS+=(--force-replay); fi
            if [[ "${DRY_RUN}" -eq 1 ]]; then STAGE_ARGS+=(--dry-run); fi
            if [[ "${SERVE_TEST_PAGE}" -eq 1 ]]; then STAGE_ARGS+=(--serve-test-page); fi
            if [[ -n "${TARGET_DIR}" ]]; then STAGE_ARGS+=(--target-dir "${TARGET_DIR}"); fi
            if [[ -n "${DEVICE_UDID}" ]]; then STAGE_ARGS+=(--udid "${DEVICE_UDID}"); fi
            if [[ -n "${SMOKE_URL}" ]]; then STAGE_ARGS+=(--url "${SMOKE_URL}"); fi
            if [[ -n "${CONTROLLER_URL}" ]]; then STAGE_ARGS+=(--controller-url "${CONTROLLER_URL}"); fi
            ;;
    esac

    run_stage_with_failure_export "${num}" "${name}" "${STAGE_ARGS[@]}"
done

printf '\n--- Acceptance run complete ---\n'
printf 'Output location: %s\n' "${SHAREABLE_DIR}"
printf 'Summary file:    %s/SUMMARY.md\n' "${SHAREABLE_DIR}"
printf 'Report JSON:     %s/evidence_report.json\n' "${SHAREABLE_DIR}"
printf 'Checksums:       %s/SHA256SUMS.txt\n' "${SHAREABLE_DIR}"
exit 0
