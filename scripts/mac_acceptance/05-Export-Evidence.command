#!/usr/bin/env bash
set -euo pipefail

# Stage 05: Pure POSIX sanitised evidence export (ZERO Python required).
# MUST succeed even when Python never started or provisioning failed.
# Reads local logs from <state>/raw/, scrubs secrets and identifiers strictly,
# writes shareable artifacts ONLY under <state>/shareable/, leaves raw/ intact
# and strictly excluded from shareable outputs and archives.

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
KIT_VERSION="0.9.0-rc.4"
NON_INTERACTIVE=0
STATE_DIR="${KIT_STATE_DIR:-${SCRIPT_DIR}/evidence}"
FAILURE_STAGE="${PUMA_FAILURE_STAGE:-}"
FAILURE_EXIT_CODE="${PUMA_FAILURE_EXIT_CODE:-}"
FAILURE_NEXT_ACTION="${PUMA_FAILURE_NEXT_ACTION:-}"

usage() {
    cat <<'EOF'
Usage: 05-Export-Evidence.command [options]

Options:
  --non-interactive       Do not pause before exit
  --kit-state-dir <dir>   Override evidence state directory (default: <script-dir>/evidence)
  --failed-stage <name>   Record failing stage when invoked automatically by Start.command
  --failed-exit <code>    Record failing exit code when invoked automatically
  --next-action <text>    Record specific next action for the operator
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
        --non-interactive) NON_INTERACTIVE=1; shift ;;
        --kit-state-dir) require_option_value "$1" "$#"; STATE_DIR="$2"; shift 2 ;;
        --failed-stage) require_option_value "$1" "$#"; FAILURE_STAGE="$2"; shift 2 ;;
        --failed-exit) require_option_value "$1" "$#"; FAILURE_EXIT_CODE="$2"; shift 2 ;;
        --next-action) require_option_value "$1" "$#"; FAILURE_NEXT_ACTION="$2"; shift 2 ;;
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
SHARE_LOGS_DIR="${SHAREABLE_DIR}/logs"
mkdir -p -- "${SHAREABLE_DIR}" "${SHARE_LOGS_DIR}"
if [[ -d "${RAW_DIR}" ]]; then
    chmod 700 -- "${RAW_DIR}" 2>/dev/null || true
fi

SUMMARY_MD="${SHAREABLE_DIR}/SUMMARY.md"
REPORT_JSON="${SHAREABLE_DIR}/evidence_report.json"
CHECKSUMS_TXT="${SHAREABLE_DIR}/SHA256SUMS.txt"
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

# Pure POSIX awk + sed redactor compatible with macOS BSD userland and GNU/MSYS2.
# Preserves 64-hex SHA-256 digests and RFC 5737 documentation IPs (192.0.2.x).
scrub_stream() {
    awk '
        function is_alnum(ch) {
            return (ch ~ /^[A-Za-z0-9]$/)
        }
        function is_hex(ch) {
            return (ch ~ /^[0-9A-Fa-f]$/)
        }
        function is_digit(ch) {
            return (ch ~ /^[0-9]$/)
        }
        function is_upper(ch) {
            return (ch ~ /^[A-Z]$/)
        }
        function is_word(ch) {
            return (ch ~ /^[A-Za-z0-9_]$/)
        }
        function scrub_inline_secrets(s,    out, low, re, pos, mlen, seg, after, first_c, vlen, rest_s, key_part) {
            re = "(access_token|auth_token|bearer_token|refresh_token|id_token|client_secret|api_key|apikey|private_key|session_id|sessionid|passphrase|passwd|password|authorization|credential|cookie|secret|token)[[:space:]]*\"?[[:space:]]*[:=][[:space:]]*"
            out = ""
            rest_s = s
            while (length(rest_s) > 0) {
                low = tolower(rest_s)
                if (!match(low, re)) {
                    out = out rest_s
                    break
                }
                pos = RSTART
                mlen = RLENGTH
                if (pos > 1) {
                    prev = substr(rest_s, pos - 1, 1)
                    if (is_word(prev)) {
                        # Handle prefixed keys like foo_token= or x-api-key:
                        if (prev != "_" && prev != "-") {
                            out = out substr(rest_s, 1, pos + mlen - 1)
                            rest_s = substr(rest_s, pos + mlen)
                            continue
                        }
                    }
                }
                out = out substr(rest_s, 1, pos + mlen - 1)
                after = substr(rest_s, pos + mlen)
                if (length(after) == 0) {
                    break
                }
                first_c = substr(after, 1, 1)
                if (first_c == "\"" || first_c == "\047") {
                    qend = index(substr(after, 2), first_c)
                    if (qend > 0) {
                        out = out first_c "[REDACTED]" first_c
                        rest_s = substr(after, qend + 2)
                        continue
                    }
                }
                # Unquoted token value ends at whitespace or delimiter.
                if (match(after, /^[^[:space:],;"\047&)\]]+/)) {
                    out = out "[REDACTED]"
                    rest_s = substr(after, RLENGTH + 1)
                } else {
                    rest_s = after
                }
            }
            return out
        }
        function scrub_bearer_basic(s,    out, low, rest_s, re, pos, mlen, prev, after) {
            re = "(bearer|basic)[[:space:]]+[A-Za-z0-9._~+/=-][A-Za-z0-9._~+/=-][A-Za-z0-9._~+/=-][A-Za-z0-9._~+/=-][A-Za-z0-9._~+/=-][A-Za-z0-9._~+/=-]+"
            out = ""
            rest_s = s
            while (length(rest_s) > 0) {
                low = tolower(rest_s)
                if (!match(low, re)) {
                    out = out rest_s
                    break
                }
                pos = RSTART
                mlen = RLENGTH
                prev = (pos > 1) ? substr(rest_s, pos - 1, 1) : ""
                if (prev != "" && is_alnum(prev)) {
                    out = out substr(rest_s, 1, pos + mlen - 1)
                    rest_s = substr(rest_s, pos + mlen)
                    continue
                }
                seg = substr(rest_s, pos, mlen)
                match(seg, /[[:space:]]+/)
                scheme_word = substr(seg, 1, RSTART + RLENGTH - 1)
                out = out substr(rest_s, 1, pos - 1) scheme_word "[REDACTED]"
                rest_s = substr(rest_s, pos + mlen)
            }
            return out
        }
        function scrub_team_ids_kv(s,    out, low, rest_s, re, pos, mlen, prev, seg, val, has_d, has_u, i, ch) {
            re = "(development_team|xcode_org_id|xcodeorgid|team_id|team-id|teamid)[[:space:]]*\"?[[:space:]]*[:=][[:space:]]*\"?[A-Za-z0-9][A-Za-z0-9][A-Za-z0-9][A-Za-z0-9][A-Za-z0-9][A-Za-z0-9][A-Za-z0-9][A-Za-z0-9][A-Za-z0-9][A-Za-z0-9]"
            out = ""
            rest_s = s
            while (length(rest_s) > 0) {
                low = tolower(rest_s)
                if (!match(low, re)) {
                    out = out rest_s
                    break
                }
                pos = RSTART
                mlen = RLENGTH
                after_c = (pos + mlen <= length(rest_s)) ? substr(rest_s, pos + mlen, 1) : ""
                prev = (pos > 1) ? substr(rest_s, pos - 1, 1) : ""
                if ((prev != "" && is_word(prev)) || (after_c != "" && is_alnum(after_c))) {
                    out = out substr(rest_s, 1, pos + mlen - 1)
                    rest_s = substr(rest_s, pos + mlen)
                    continue
                }
                seg = substr(rest_s, pos, mlen)
                val = substr(seg, length(seg) - 9, 10)
                out = out substr(rest_s, 1, pos + mlen - 11) "<TEAM_ID>"
                rest_s = substr(rest_s, pos + mlen)
            }
            return out
        }
        function scrub_team_parens(s,    out, rest_s, re, pos, mlen, inner, i, ch, has_d, has_u) {
            re = "\\([A-Z0-9][A-Z0-9][A-Z0-9][A-Z0-9][A-Z0-9][A-Z0-9][A-Z0-9][A-Z0-9][A-Z0-9][A-Z0-9]\\)"
            out = ""
            rest_s = s
            while (length(rest_s) > 0) {
                if (!match(rest_s, re)) {
                    out = out rest_s
                    break
                }
                pos = RSTART
                mlen = RLENGTH
                inner = substr(rest_s, pos + 1, 10)
                has_d = 0; has_u = 0
                for (i = 1; i <= 10; i++) {
                    ch = substr(inner, i, 1)
                    if (is_digit(ch)) has_d = 1
                    if (is_upper(ch)) has_u = 1
                }
                if (has_d && has_u) {
                    out = out substr(rest_s, 1, pos - 1) "(<TEAM_ID>)"
                } else {
                    out = out substr(rest_s, 1, pos + mlen - 1)
                }
                rest_s = substr(rest_s, pos + mlen)
            }
            return out
        }
        function scrub_bounded_hex(s, hexlen, repl,    out, rest_s, re, pos, mlen, prev, nxt, i) {
            re = ""
            for (i = 1; i <= hexlen; i++) re = re "[0-9A-Fa-f]"
            out = ""
            rest_s = s
            while (length(rest_s) > 0) {
                if (!match(rest_s, re)) {
                    out = out rest_s
                    break
                }
                pos = RSTART
                mlen = RLENGTH
                prev = (pos > 1) ? substr(rest_s, pos - 1, 1) : ""
                nxt = (pos + mlen <= length(rest_s)) ? substr(rest_s, pos + mlen, 1) : ""
                if ((prev != "" && is_hex(prev)) || (nxt != "" && is_hex(nxt))) {
                    # Consume the entire contiguous hex run so a 64-hex SHA-256 is untouched.
                    end_p = pos + mlen
                    while (end_p <= length(rest_s) && is_hex(substr(rest_s, end_p, 1))) {
                        end_p++
                    }
                    out = out substr(rest_s, 1, end_p - 1)
                    rest_s = substr(rest_s, end_p)
                } else {
                    out = out substr(rest_s, 1, pos - 1) repl
                    rest_s = substr(rest_s, pos + mlen)
                }
            }
            return out
        }
        function scrub_bounded_digits(s, dlen, repl,    out, rest_s, re, pos, mlen, prev, nxt, i, end_p) {
            re = ""
            for (i = 1; i <= dlen; i++) re = re "[0-9]"
            out = ""
            rest_s = s
            while (length(rest_s) > 0) {
                if (!match(rest_s, re)) {
                    out = out rest_s
                    break
                }
                pos = RSTART
                mlen = RLENGTH
                prev = (pos > 1) ? substr(rest_s, pos - 1, 1) : ""
                nxt = (pos + mlen <= length(rest_s)) ? substr(rest_s, pos + mlen, 1) : ""
                if ((prev != "" && is_digit(prev)) || (nxt != "" && is_digit(nxt))) {
                    end_p = pos + mlen
                    while (end_p <= length(rest_s) && is_digit(substr(rest_s, end_p, 1))) {
                        end_p++
                    }
                    out = out substr(rest_s, 1, end_p - 1)
                    rest_s = substr(rest_s, end_p)
                } else {
                    out = out substr(rest_s, 1, pos - 1) repl
                    rest_s = substr(rest_s, pos + mlen)
                }
            }
            return out
        }
        function scrub_private_ips(s,    out, rest_s, re, pos, mlen, prev, nxt, seg, n, parts, o1, o2, o3, o4) {
            re = "[0-9]+\\.[0-9]+\\.[0-9]+\\.[0-9]+"
            out = ""
            rest_s = s
            while (length(rest_s) > 0) {
                if (!match(rest_s, re)) {
                    out = out rest_s
                    break
                }
                pos = RSTART
                mlen = RLENGTH
                prev = (pos > 1) ? substr(rest_s, pos - 1, 1) : ""
                nxt = (pos + mlen <= length(rest_s)) ? substr(rest_s, pos + mlen, 1) : ""
                seg = substr(rest_s, pos, mlen)
                if ((prev != "" && (is_digit(prev) || prev == ".")) || (nxt != "" && (is_digit(nxt) || nxt == "."))) {
                    out = out substr(rest_s, 1, pos + mlen - 1)
                    rest_s = substr(rest_s, pos + mlen)
                    continue
                }
                n = split(seg, parts, ".")
                if (n == 4) {
                    o1 = parts[1] + 0; o2 = parts[2] + 0; o3 = parts[3] + 0; o4 = parts[4] + 0
                    if (o1 >= 0 && o1 <= 255 && o2 >= 0 && o2 <= 255 && o3 >= 0 && o3 <= 255 && o4 >= 0 && o4 <= 255) {
                        if ((o1 == 192 && o2 == 168) || o1 == 10 || (o1 == 172 && o2 >= 16 && o2 <= 31)) {
                            out = out substr(rest_s, 1, pos - 1) "<LAN_IP>"
                            rest_s = substr(rest_s, pos + mlen)
                            continue
                        }
                    }
                }
                out = out substr(rest_s, 1, pos + mlen - 1)
                rest_s = substr(rest_s, pos + mlen)
            }
            return out
        }
        function scrub_signing_identity(s,    out, low, rest_s, re, pos, mlen, seg) {
            re = "(apple[[:space:]]+(development|distribution)|iphone[[:space:]]+(developer|distribution))[[:space:]]*:[^\"\047;\\r\\n]*"
            out = ""
            rest_s = s
            while (length(rest_s) > 0) {
                low = tolower(rest_s)
                if (!match(low, re)) {
                    out = out rest_s
                    break
                }
                pos = RSTART
                mlen = RLENGTH
                out = out substr(rest_s, 1, pos - 1) "<SIGNING_IDENTITY>"
                rest_s = substr(rest_s, pos + mlen)
            }
            return out
        }
        function scrub_modern_udid(s,    out, rest_s, re, pos, mlen, prev, nxt) {
            re = "[0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f]-[0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f]"
            out = ""
            rest_s = s
            while (length(rest_s) > 0) {
                if (!match(rest_s, re)) {
                    out = out rest_s
                    break
                }
                pos = RSTART
                mlen = RLENGTH
                prev = (pos > 1) ? substr(rest_s, pos - 1, 1) : ""
                nxt = (pos + mlen <= length(rest_s)) ? substr(rest_s, pos + mlen, 1) : ""
                if ((prev != "" && is_hex(prev)) || (nxt != "" && is_hex(nxt))) {
                    out = out substr(rest_s, 1, pos + mlen - 1)
                } else {
                    out = out substr(rest_s, 1, pos - 1) "<DEVICE_ID>"
                }
                rest_s = substr(rest_s, pos + mlen)
            }
            return out
        }
        function scrub_url_userinfo(s,    out, rest_s, re, pos, mlen, seg, scheme_end) {
            re = "[A-Za-z][A-Za-z0-9+.-]*://[^/[:space:]:@?#]+:[^/[:space:]@?#]+@"
            out = ""
            rest_s = s
            while (length(rest_s) > 0) {
                if (!match(rest_s, re)) {
                    out = out rest_s
                    break
                }
                pos = RSTART
                mlen = RLENGTH
                seg = substr(rest_s, pos, mlen)
                scheme_end = index(seg, "://") + 2
                out = out substr(rest_s, 1, pos - 1) substr(seg, 1, scheme_end) "<USER>:[REDACTED]@"
                rest_s = substr(rest_s, pos + mlen)
            }
            return out
        }
        function scrub_paths(s) {
            # POSIX user homes (/Users/<name>, /home/<name>)
            gsub(/\/(Users|home)\/[^\/[:space:]"\047<>|:,;)]+/, "<USER_HOME>", s)
            # Windows user homes (forward slash and backslash)
            gsub(/[A-Za-z]:\/[Uu][Ss][Ee][Rr][Ss]\/[^\/[:space:]"\047<>|:,;)]+/, "<USER_HOME>", s)
            gsub(/[A-Za-z]:\\\\?[Uu][Ss][Ee][Rr][Ss]\\\\?[^\\\/[:space:]"\047<>|:,;)]+/, "<USER_HOME>", s)
            return s
        }
        function scrub_ou_team(s) {
            gsub(/OU=[A-Z0-9][A-Z0-9][A-Z0-9][A-Z0-9][A-Z0-9][A-Z0-9][A-Z0-9][A-Z0-9][A-Z0-9][A-Z0-9]/, "OU=<TEAM_ID>", s)
            return s
        }
        function scrub_team_label(s,    out, low, rest_s, re, pos, mlen, seg) {
            re = "team[[:space:]]+id[[:space:]]*[:=]?[[:space:]]+[A-Z0-9][A-Z0-9][A-Z0-9][A-Z0-9][A-Z0-9][A-Z0-9][A-Z0-9][A-Z0-9][A-Z0-9][A-Z0-9]"
            out = ""
            rest_s = s
            while (length(rest_s) > 0) {
                low = tolower(rest_s)
                if (!match(low, re)) {
                    out = out rest_s
                    break
                }
                pos = RSTART
                mlen = RLENGTH
                after_c = (pos + mlen <= length(rest_s)) ? substr(rest_s, pos + mlen, 1) : ""
                if (after_c != "" && is_alnum(after_c)) {
                    out = out substr(rest_s, 1, pos + mlen - 1)
                    rest_s = substr(rest_s, pos + mlen)
                    continue
                }
                out = out substr(rest_s, 1, pos + mlen - 11) "<TEAM_ID>"
                rest_s = substr(rest_s, pos + mlen)
            }
            return out
        }
        {
            line = $0
            sub(/\r$/, "", line)
            line = scrub_url_userinfo(line)
            line = scrub_bearer_basic(line)
            line = scrub_inline_secrets(line)
            line = scrub_signing_identity(line)
            line = scrub_team_ids_kv(line)
            line = scrub_team_label(line)
            line = scrub_ou_team(line)
            line = scrub_team_parens(line)
            line = scrub_paths(line)
            line = scrub_modern_udid(line)
            line = scrub_bounded_hex(line, 40, "<DEVICE_ID>")
            line = scrub_bounded_digits(line, 15, "<DEVICE_ID>")
            line = scrub_private_ips(line)
            print line
        }
    '
}

scrub_string() {
    local val="${1-}"
    printf '%s\n' "${val}" | scrub_stream
}

scrub_file_to() {
    local src="$1"
    local dst="$2"
    local dst_dir=""
    dst_dir="$(dirname -- "${dst}")"
    mkdir -p -- "${dst_dir}"
    scrub_stream < "${src}" > "${dst}.tmp.$$"
    mv -f -- "${dst}.tmp.$$" "${dst}"
}

compute_sha256_file() {
    local file_path="$1"
    if command -v shasum >/dev/null 2>&1; then
        shasum -a 256 -- "${file_path}" | awk '{print $1}'
    elif command -v sha256sum >/dev/null 2>&1; then
        sha256sum -- "${file_path}" | awk '{print $1}'
    else
        printf 'unavailable'
    fi
}

# Copy only explicit allowlisted text artifacts from raw/ into shareable/logs/,
# scrubbing every byte. Raw files and screenshots remain untouched in raw/.
ALLOWLISTED_RAW_FILES=(
    "01-host-diag.json"
    "01-host-diag.log"
    "01-macos-diag.json"
    "01-macos-diag.log"
    "02-dry-run.log"
    "02-provision.json"
    "02-provision.log"
    "03-native-outcome.json"
    "03-native.log"
    "03-native-smoke/smoke_result.json"
    "03-native-smoke/smoke.log"
    "04-canvas-outcome.json"
    "04-canvas.log"
    "04-canvas-smoke/smoke_result.json"
    "04-canvas-smoke/smoke.log"
    "run-state.tsv"
)

COPIED_COUNT=0
for rel_item in "${ALLOWLISTED_RAW_FILES[@]}"; do
    src_item="${RAW_DIR}/${rel_item}"
    if [[ -f "${src_item}" ]]; then
        dst_item="${SHARE_LOGS_DIR}/${rel_item}"
        scrub_file_to "${src_item}" "${dst_item}"
        COPIED_COUNT=$((COPIED_COUNT + 1))
    fi
done

# Doubly scrub doctor-bundle.json if Stage 02 already placed it in shareable/.
if [[ -f "${SHAREABLE_DIR}/doctor-bundle.json" ]]; then
    scrub_file_to "${SHAREABLE_DIR}/doctor-bundle.json" "${SHAREABLE_DIR}/doctor-bundle.json"
fi

# Collect latest status per stage from scrubbed run-state.tsv (pure awk).
get_stage_row() {
    local stage_id="$1"
    local scrubbed_state="${SHARE_LOGS_DIR}/run-state.tsv"
    if [[ ! -f "${scrubbed_state}" ]]; then
        printf 'not_run\t-\t-\tNot executed'
        return 0
    fi
    awk -F '\t' -v st="${stage_id}" '
        $1 == st {
            status = $2; rc = $3; ts = $4; detail = $5; found = 1
        }
        END {
            if (found) {
                printf "%s\t%s\t%s\t%s", status, rc, ts, detail
            } else {
                printf "not_run\t-\t-\tNot executed"
            }
        }
    ' "${scrubbed_state}"
}

GENERATED_AT="$(utc_now)"
SAFE_FAIL_STAGE="$(scrub_string "${FAILURE_STAGE}")"
SAFE_FAIL_EXIT="$(scrub_string "${FAILURE_EXIT_CODE}")"
SAFE_FAIL_NEXT="$(scrub_string "${FAILURE_NEXT_ACTION}")"

# Determine overall status without Python.
OVERALL_STATUS="completed"
if [[ -n "${SAFE_FAIL_STAGE}" ]]; then
    OVERALL_STATUS="failed"
else
    for sid in 01-Diagnose 02-Provision 03-Test-Native-PUMA 04-Test-Canvas; do
        row="$(get_stage_row "${sid}")"
        st="$(printf '%s' "${row}" | awk -F '\t' '{print $1}')"
        case "${st}" in
            failed|blocked)
                OVERALL_STATUS="incomplete_or_blocked"
                if [[ -z "${SAFE_FAIL_STAGE}" ]]; then
                    SAFE_FAIL_STAGE="${sid}"
                    SAFE_FAIL_EXIT="$(printf '%s' "${row}" | awk -F '\t' '{print $2}')"
                fi
                ;;
        esac
    done
fi

if [[ -z "${SAFE_FAIL_NEXT}" ]]; then
    if [[ "${OVERALL_STATUS}" == "failed" || "${OVERALL_STATUS}" == "incomplete_or_blocked" ]]; then
        SAFE_FAIL_NEXT="Review the scrubbed logs under logs/ and SUMMARY.md for the first failed or blocked stage, resolve the reported prerequisite, and re-run that stage."
    else
        SAFE_FAIL_NEXT="Share only the contents of shareable/ (never raw/) when reporting acceptance results."
    fi
fi

# Extract run markers from scrubbed outcome JSONs if present.
extract_simple_field() {
    local f="$1"
    local k="$2"
    [[ -f "${f}" ]] || return 0
    awk -v key="${k}" '
        match($0, "\"" key "\"[[:space:]]*:[[:space:]]*\"[^\"]*\"") {
            s = substr($0, RSTART, RLENGTH)
            sub("^[^:]*:[[:space:]]*\"", "", s)
            sub("\"$", "", s)
            print s
            exit
        }
    ' "${f}"
}

NATIVE_MARKER="$(extract_simple_field "${SHARE_LOGS_DIR}/03-native-outcome.json" "run_marker")"
CANVAS_MARKER="$(extract_simple_field "${SHARE_LOGS_DIR}/04-canvas-outcome.json" "run_marker")"
DIVERGENCE="$(extract_simple_field "${SHARE_LOGS_DIR}/04-canvas-outcome.json" "divergence_classification")"

# Build SUMMARY.md (strict British English, no em dashes, no contractions, no raw/).
SUMMARY_TMP="${SUMMARY_MD}.tmp.$$"
{
    printf '# PUMA Canvas macOS acceptance evidence summary\n\n'
    printf 'Generated on `%s` for kit version `%s` using POSIX shell tools only (Python required: `no`).\n\n' "${GENERATED_AT}" "${KIT_VERSION}"
    printf 'Raw diagnostics remain strictly local in the separate `raw` directory and are excluded from this shareable export.\n\n'
    printf '## Overall status\n\n'
    printf '| Field | Value |\n'
    printf '| --- | --- |\n'
    printf '| Overall status | `%s` |\n' "${OVERALL_STATUS}"
    printf '| Failed or blocked stage | `%s` |\n' "${SAFE_FAIL_STAGE:-None}"
    printf '| Exit code | `%s` |\n' "${SAFE_FAIL_EXIT:-Not applicable}"
    printf '| Native run marker | `%s` |\n' "${NATIVE_MARKER:-Not recorded}"
    printf '| Canvas run marker | `%s` |\n' "${CANVAS_MARKER:-Not recorded}"
    printf '| Divergence classification | `%s` |\n' "${DIVERGENCE:-pending_physical_hardware}"
    printf '| Scrubbed log files exported | `%s` |\n' "${COPIED_COUNT}"
    printf '| Next action | %s |\n\n' "${SAFE_FAIL_NEXT}"

    printf '## Stage results\n\n'
    printf '| Stage | Status | Exit code | Recorded (UTC) | Detail |\n'
    printf '| --- | --- | --- | --- | --- |\n'
    for sid in 01-Diagnose 02-Provision 03-Test-Native-PUMA 04-Test-Canvas; do
        row="$(get_stage_row "${sid}")"
        st="$(printf '%s' "${row}" | awk -F '\t' '{print $1}')"
        rc="$(printf '%s' "${row}" | awk -F '\t' '{print $2}')"
        ts="$(printf '%s' "${row}" | awk -F '\t' '{print $3}')"
        dt="$(printf '%s' "${row}" | awk -F '\t' '{print $4}')"
        printf '| `%s` | `%s` | `%s` | `%s` | %s |\n' \
            "${sid}" "${st}" "${rc}" "${ts}" "${dt:-None}"
    done
    printf '| `05-Export-Evidence` | `passed` | `0` | `%s` | Pure POSIX scrub complete |\n\n' "${GENERATED_AT}"

    printf '## Privacy and redaction scope\n\n'
    printf 'The shareable export scrubs user home paths, raw iOS Universal Device Identifiers (UDIDs), 15-digit International Mobile Equipment Identity (IMEI) numbers, bearer tokens, inline credentials, Apple Team IDs, signing identities, and private local area network addresses.\n\n'
    printf 'Raw diagnostic files and screenshots stay local and are never copied into the shareable archive.\n'
} > "${SUMMARY_TMP}"
mv -f -- "${SUMMARY_TMP}" "${SUMMARY_MD}"

# Build valid evidence_report.json without Python.
STAGES_JSON=""
for sid in 01-Diagnose 02-Provision 03-Test-Native-PUMA 04-Test-Canvas; do
    row="$(get_stage_row "${sid}")"
    st="$(printf '%s' "${row}" | awk -F '\t' '{print $1}')"
    rc="$(printf '%s' "${row}" | awk -F '\t' '{print $2}')"
    ts="$(printf '%s' "${row}" | awk -F '\t' '{print $3}')"
    dt="$(printf '%s' "${row}" | awk -F '\t' '{print $4}')"
    item="$(printf '{"stage":"%s","status":"%s","exit_code":"%s","recorded_at_utc":"%s","detail":"%s"}' \
        "$(json_escape "${sid}")" \
        "$(json_escape "${st}")" \
        "$(json_escape "${rc}")" \
        "$(json_escape "${ts}")" \
        "$(json_escape "${dt}")")"
    if [[ -n "${STAGES_JSON}" ]]; then
        STAGES_JSON="${STAGES_JSON},${item}"
    else
        STAGES_JSON="${item}"
    fi
done
STAGES_JSON="${STAGES_JSON},{\"stage\":\"05-Export-Evidence\",\"status\":\"passed\",\"exit_code\":\"0\",\"recorded_at_utc\":\"$(json_escape "${GENERATED_AT}")\",\"detail\":\"pure_posix_scrub_complete\"}"

EXPORTED_JSON=""
EXPORTED_REL_LIST=()
while IFS= read -r rel_f; do
    [[ -n "${rel_f}" ]] || continue
    EXPORTED_REL_LIST+=("${rel_f}")
    ej="\"$(json_escape "${rel_f}")\""
    if [[ -n "${EXPORTED_JSON}" ]]; then
        EXPORTED_JSON="${EXPORTED_JSON},${ej}"
    else
        EXPORTED_JSON="${ej}"
    fi
done < <(cd -- "${SHAREABLE_DIR}" && find . -type f ! -name 'SHA256SUMS.txt' ! -name 'SHA256SUMS.txt.tmp.*' ! -name 'evidence_report.json' ! -name 'PUMA-Canvas-Mac-Evidence-*.zip' ! -name 'PUMA-Canvas-Mac-Evidence-*.tar.gz' | sed 's|^\./||' | LC_ALL=C sort)

REPORT_TMP="${REPORT_JSON}.tmp.$$"
cat > "${REPORT_TMP}" <<EOF
{
  "schema_version": "canvas.mac-acceptance-evidence/1",
  "kit_version": "$(json_escape "${KIT_VERSION}")",
  "generated_at_utc": "$(json_escape "${GENERATED_AT}")",
  "overall_status": "$(json_escape "${OVERALL_STATUS}")",
  "failed_stage": "$(json_escape "${SAFE_FAIL_STAGE}")",
  "failed_exit_code": "$(json_escape "${SAFE_FAIL_EXIT}")",
  "next_action": "$(json_escape "${SAFE_FAIL_NEXT}")",
  "native_run_marker": "$(json_escape "${NATIVE_MARKER}")",
  "canvas_run_marker": "$(json_escape "${CANVAS_MARKER}")",
  "divergence_classification": "$(json_escape "${DIVERGENCE:-pending_physical_hardware}")",
  "python_used": false,
  "raw_excluded": true,
  "scrubbed_log_count": ${COPIED_COUNT},
  "stages": [${STAGES_JSON}],
  "exported_files": [${EXPORTED_JSON}]
}
EOF
mv -f -- "${REPORT_TMP}" "${REPORT_JSON}"

# Compute SHA256SUMS.txt over every shareable file (excluding SHA256SUMS.txt and archives).
SUMS_TMP="${CHECKSUMS_TXT}.tmp.$$"
: > "${SUMS_TMP}"
while IFS= read -r rel_f; do
    [[ -n "${rel_f}" ]] || continue
    digest="$(compute_sha256_file "${SHAREABLE_DIR}/${rel_f}")"
    printf '%s  %s\n' "${digest}" "${rel_f}" >> "${SUMS_TMP}"
done < <(cd -- "${SHAREABLE_DIR}" && find . -type f ! -name 'SHA256SUMS.txt' ! -name 'SHA256SUMS.txt.tmp.*' ! -name 'PUMA-Canvas-Mac-Evidence-*.zip' ! -name 'PUMA-Canvas-Mac-Evidence-*.tar.gz' | sed 's|^\./||' | LC_ALL=C sort)
mv -f -- "${SUMS_TMP}" "${CHECKSUMS_TXT}"

# Package shareable/ ONLY (never raw/ or state/) into zip if available, else tar.gz fallback.
ARCHIVE_PATH=""
ARCHIVE_BASE="PUMA-Canvas-Mac-Evidence-${KIT_VERSION}"
if command -v zip >/dev/null 2>&1; then
    ARCHIVE_PATH="${SHAREABLE_DIR}/${ARCHIVE_BASE}.zip"
    rm -f -- "${ARCHIVE_PATH}"
    (
        cd -- "${SHAREABLE_DIR}"
        zip -q -r "${ARCHIVE_BASE}.zip" . -x "${ARCHIVE_BASE}.zip" "${ARCHIVE_BASE}.tar.gz"
    )
elif command -v tar >/dev/null 2>&1; then
    ARCHIVE_PATH="${SHAREABLE_DIR}/${ARCHIVE_BASE}.tar.gz"
    rm -f -- "${ARCHIVE_PATH}"
    (
        cd -- "${SHAREABLE_DIR}"
        ITEMS=()
        for cand in SUMMARY.md evidence_report.json SHA256SUMS.txt doctor-bundle.json logs; do
            if [[ -e "${cand}" ]]; then
                ITEMS+=("${cand}")
            fi
        done
        if [[ ${#ITEMS[@]} -gt 0 ]]; then
            tar -czf "${ARCHIVE_BASE}.tar.gz" "${ITEMS[@]}"
        fi
    )
fi

if [[ -d "${RAW_DIR}" ]]; then
    printf '%s\t%s\t%s\t%s\t%s\n' "05-Export-Evidence" "passed" "0" "${GENERATED_AT}" "exported_files=${COPIED_COUNT};python_used=false" >> "${RUN_STATE}"
fi

printf '\nStage 05 complete (pure POSIX, Python not used).\n'
printf 'Shareable outputs:\n'
printf '  Summary:   %s\n' "${SUMMARY_MD}"
printf '  Report:    %s\n' "${REPORT_JSON}"
printf '  Checksums: %s\n' "${CHECKSUMS_TXT}"
if [[ -n "${ARCHIVE_PATH}" && -f "${ARCHIVE_PATH}" ]]; then
    printf '  Archive:   %s\n' "${ARCHIVE_PATH}"
fi
printf 'Local raw diagnostics stay strictly separate and were not exported.\n'
exit 0
