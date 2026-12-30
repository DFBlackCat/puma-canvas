#!/usr/bin/env bash
set -euo pipefail

# Managed installer for the standalone PUMA Canvas macOS execution node.
# Rules enforced:
# - Never invokes elevated privileges.
# - Never mutates SYSTEM_VERSION_COMPAT or spoofs the macOS version.
# - Never bypasses TLS verification or overrides system-managed packages.
# - Validates target paths strictly (no empty, root, HOME, relative, dot, or symlink escapes).
# - Pins interpreter discovery strictly to CPython >=3.12,<3.13 until 3.13+ is qualified.
# - Stages into a private mktemp -d sibling directory (chmod 700) and swaps atomically.
# - Preserves external Python installations and Xcode settings untouched.

HOME_VAL="${HOME:-}"
DEFAULT_TARGET_DIR=""
if [[ -n "${HOME_VAL}" ]]; then
    DEFAULT_TARGET_DIR="${HOME_VAL}/.local/share/puma-canvas-node"
fi
TARGET_DIR="${DEFAULT_TARGET_DIR}"
OFFLINE_BUNDLE=""
LOCK_FILE=""
PYTHON_EXE=""
PREFER_UV=1
DRY_RUN=0
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
MARKER_NAME=".canvas-managed-runtime.json"
RECEIPT_NAME="install-receipt.json"
STAGE_DIR=""
BACKUP_DIR=""
MOVED_EXISTING=0

usage() {
    cat <<'EOF'
Usage: install-mac-node.sh [options]

Options:
  --target-dir <dir>       Managed install destination (default: ~/.local/share/puma-canvas-node)
  --offline-bundle <dir>   Verified offline bundle directory produced by build-offline-bundle.py
  --lock-file <path>       Optional hash-pinned requirements lock file
  --python <exe>           Explicit CPython 3.12 (>=3.12,<3.13) executable
  --prefer-uv              Prefer uv when installed and verified (default)
  --no-uv                  Disable uv and use stdlib venv directly
  --repo-root <dir>        PUMA Canvas repository root (default: parent of scripts/)
  --dry-run                Validate inputs and print the plan without modifying disk
  --help                   Show this help text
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

cleanup_staging() {
    if [[ -n "${STAGE_DIR}" && -d "${STAGE_DIR}" && ! -L "${STAGE_DIR}" ]]; then
        rm -rf -- "${STAGE_DIR}"
    fi
    # Remove only an empty unused backup placeholder created by this invocation.
    if [[ -n "${BACKUP_DIR}" && "${MOVED_EXISTING}" -eq 0 && -d "${BACKUP_DIR}" && ! -L "${BACKUP_DIR}" ]]; then
        rmdir -- "${BACKUP_DIR}" 2>/dev/null || true
    fi
}
trap cleanup_staging EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
trap 'exit 129' HUP

# Normalises redundant/trailing slashes while rejecting empty, relative, control-char, or dot-segment paths.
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
                echo "Error: refusing symlink target directory: ${full_path}" >&2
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

find_existing_ancestor() {
    local probe="$1"
    while [[ ! -e "${probe}" && "${probe}" != "/" ]]; do
        probe="$(dirname -- "${probe}")"
    done
    printf '%s' "${probe}"
}

check_writable_destination() {
    local target="$1"
    local target_parent=""
    target_parent="$(dirname -- "${target}")"
    local ancestor=""
    ancestor="$(find_existing_ancestor "${target_parent}")"
    if [[ ! -d "${ancestor}" ]]; then
        echo "Error: target parent ancestor is not a directory: ${ancestor}" >&2
        return 1
    fi
    if [[ ! -w "${ancestor}" || ! -x "${ancestor}" ]]; then
        echo "Error: destination parent directory is read-only or not writable: ${ancestor}. Choose a writable --target-dir or adjust permissions." >&2
        return 1
    fi
    if [[ -e "${target}" ]]; then
        if [[ ! -w "${target}" || ! -x "${target}" ]]; then
            echo "Error: existing target directory is read-only or not writable: ${target}. Adjust permissions or choose another --target-dir." >&2
            return 1
        fi
    fi
    return 0
}

check_python_312() {
    local candidate="$1"
    [[ -n "${candidate}" && -x "${candidate}" ]] || return 1
    "${candidate}" -I -c 'import sys; raise SystemExit(0 if (3, 12) <= sys.version_info[:2] < (3, 13) else 1)' >/dev/null 2>&1
}

while [[ $# -gt 0 ]]; do
    case "$1" in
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
        --prefer-uv)
            PREFER_UV=1
            shift
            ;;
        --no-uv)
            PREFER_UV=0
            shift
            ;;
        --repo-root)
            require_option_value "$1" "$#"
            REPO_ROOT="$2"
            shift 2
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

# Validate and normalise target path strictly before any host probe or temp file creation.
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

if [[ -e "${TARGET_DIR}" ]]; then
    if [[ ! -d "${TARGET_DIR}" ]]; then
        echo "Error: target path exists and is not a directory: ${TARGET_DIR}" >&2
        exit 1
    fi
    if [[ ! -f "${TARGET_DIR}/${MARKER_NAME}" || -L "${TARGET_DIR}/${MARKER_NAME}" ]]; then
        echo "Error: target directory exists without a valid non-symlink ${MARKER_NAME}; refusing to modify it: ${TARGET_DIR}" >&2
        exit 1
    fi
fi

# Reject read-only destinations before creating any temp files or staging directories.
if ! check_writable_destination "${TARGET_DIR}"; then
    exit 1
fi

if [[ "$(uname -s)" != "Darwin" ]]; then
    echo "Error: install-mac-node.sh supports macOS (Darwin) only; detected $(uname -s)." >&2
    exit 1
fi

if [[ ! -f "${REPO_ROOT}/puma_canvas/runtime_manager.py" ]]; then
    echo "Error: cannot locate puma_canvas/runtime_manager.py under ${REPO_ROOT}." >&2
    exit 1
fi

OS_PRODUCT_VERSION="$(sw_vers -productVersion || true)"
if [[ -z "${OS_PRODUCT_VERSION}" ]]; then
    echo "Error: sw_vers -productVersion returned an empty version string." >&2
    echo "Inspect /System/Library/CoreServices/SystemVersion.plist and SYSTEM_VERSION_COMPAT (read-only)." >&2
    exit 1
fi

# Read-only observation only; never modified or exported.
COMPAT_OBSERVED="${SYSTEM_VERSION_COMPAT:-<unset>}"
echo "Detected macOS ${OS_PRODUCT_VERSION} (SYSTEM_VERSION_COMPAT read-only: ${COMPAT_OBSERVED})"

INSTALLER_BACKEND="stdlib_venv_pip"
SELECTED_PYTHON=""
UV_BIN=""
if [[ "${PREFER_UV}" -eq 1 ]] && command -v uv >/dev/null 2>&1; then
    UV_BIN="$(command -v uv)"
    if uv --version >/dev/null 2>&1; then
        INSTALLER_BACKEND="uv"
    else
        UV_BIN=""
    fi
fi

if [[ -n "${PYTHON_EXE}" ]]; then
    if ! check_python_312 "${PYTHON_EXE}"; then
        echo "Error: supplied --python (${PYTHON_EXE}) is missing or outside supported CPython range >=3.12,<3.13 (Python 3.13+ and <3.12 are rejected until qualified)." >&2
        exit 1
    fi
    SELECTED_PYTHON="${PYTHON_EXE}"
else
    if [[ -n "${UV_BIN}" ]]; then
        UV_FOUND="$("${UV_BIN}" python find '>=3.12,<3.13' 2>/dev/null || true)"
        if check_python_312 "${UV_FOUND}"; then
            SELECTED_PYTHON="${UV_FOUND}"
        fi
    fi
    if [[ -z "${SELECTED_PYTHON}" ]]; then
        for cand_name in python3.12 python3; do
            if command -v "${cand_name}" >/dev/null 2>&1; then
                cand_path="$(command -v "${cand_name}")"
                if check_python_312 "${cand_path}"; then
                    SELECTED_PYTHON="${cand_path}"
                    break
                fi
            fi
        done
    fi
fi

if [[ -z "${SELECTED_PYTHON}" ]]; then
    echo "Error: no CPython 3.12 (>=3.12,<3.13) interpreter was found (Python 3.13+ and <3.12 are rejected until qualified)." >&2
    echo "Install Python 3.12 or configure a uv-managed 3.12 interpreter, then re-run with --python <path>." >&2
    exit 1
fi

echo "Selected interpreter: ${SELECTED_PYTHON}"
echo "Installer backend: ${INSTALLER_BACKEND}"

# Validate existing managed marker schema once interpreter is selected.
if [[ -d "${TARGET_DIR}" ]]; then
    if ! "${SELECTED_PYTHON}" -I -c '
import json, sys
p = sys.argv[1]
with open(p, "r", encoding="utf-8") as fh:
    d = json.load(fh)
ok = d.get("schema_version") == "canvas.runtime/1" and d.get("managed_by") == "puma_canvas.runtime_manager"
raise SystemExit(0 if ok else 1)
' "${TARGET_DIR}/${MARKER_NAME}"; then
        echo "Error: existing ${MARKER_NAME} is invalid; refusing to modify ${TARGET_DIR}." >&2
        exit 1
    fi
fi

# Run pre-install platform, ensurepip, packaging, and truststore probe before staging.
# Invoke runtime_manager.py directly under -I (which ignores PYTHONPATH and uses stdlib only).
echo "Running pre-install platform metadata probe..."
if ! "${SELECTED_PYTHON}" -I "${REPO_ROOT}/puma_canvas/runtime_manager.py" probe --python "${SELECTED_PYTHON}"; then
    echo "Error: pre-install platform probe blocked installation." >&2
    echo "Diagnostic commands (read-only):" >&2
    echo "  sw_vers -productVersion" >&2
    echo "  printf 'SYSTEM_VERSION_COMPAT value: %s\n' \"\${SYSTEM_VERSION_COMPAT:-<unset>}\"" >&2
    echo "  plutil -p /System/Library/CoreServices/SystemVersion.plist" >&2
    echo "  python3 -m platform" >&2
    echo "  uv python list" >&2
    exit 1
fi

WHEELHOUSE_DIR=""
BUNDLE_VERIFIED="false"
if [[ -n "${OFFLINE_BUNDLE}" ]]; then
    echo "Verifying offline bundle: ${OFFLINE_BUNDLE}"
    if ! "${SELECTED_PYTHON}" -I "${REPO_ROOT}/puma_canvas/runtime_manager.py" verify-bundle "${OFFLINE_BUNDLE}"; then
        echo "Error: offline bundle verification failed for ${OFFLINE_BUNDLE}." >&2
        exit 1
    fi
    BUNDLE_VERIFIED="true"
    WHEELHOUSE_DIR="${OFFLINE_BUNDLE}/wheelhouse"
    if [[ -z "${LOCK_FILE}" ]]; then
        LOCK_FILE="$("${SELECTED_PYTHON}" -I -c '
import json, os, sys
m = os.path.join(sys.argv[1], "bundle-manifest.json")
with open(m, "r", encoding="utf-8") as fh:
    d = json.load(fh)
print(os.path.join(sys.argv[1], d["lock_file"]))
' "${OFFLINE_BUNDLE}")"
    fi
fi

if [[ -n "${LOCK_FILE}" && ! -f "${LOCK_FILE}" ]]; then
    echo "Error: lock file not found: ${LOCK_FILE}" >&2
    exit 1
fi

if [[ "${DRY_RUN}" -eq 1 ]]; then
    "${SELECTED_PYTHON}" -I -c '
import json, sys
print(json.dumps({
    "status": "dry_run",
    "target_dir": sys.argv[1],
    "python_exe": sys.argv[2],
    "installer_backend": sys.argv[3],
    "macos_version": sys.argv[4],
    "offline_bundle": sys.argv[5] or None,
    "bundle_verified": sys.argv[6] == "true",
    "lock_file": sys.argv[7] or None,
    "wheelhouse_dir": sys.argv[8] or None,
    "os_version_spoofed": False,
    "tls_verification_weakened": False,
}, indent=2))
' "${TARGET_DIR}" "${SELECTED_PYTHON}" "${INSTALLER_BACKEND}" "${OS_PRODUCT_VERSION}" "${OFFLINE_BUNDLE}" "${BUNDLE_VERIFIED}" "${LOCK_FILE}" "${WHEELHOUSE_DIR}"
    exit 0
fi

TARGET_PARENT="$(dirname -- "${TARGET_DIR}")"
TARGET_BASE="$(basename -- "${TARGET_DIR}")"
mkdir -p -- "${TARGET_PARENT}"
check_no_symlink_escape "${TARGET_DIR}" || exit 1
if [[ ! -w "${TARGET_PARENT}" || ! -x "${TARGET_PARENT}" ]]; then
    echo "Error: target parent directory is not writable: ${TARGET_PARENT}." >&2
    exit 1
fi

# Create private sibling staging directory via mktemp -d with owner-only permissions (0700).
STAGE_DIR="$(mktemp -d "${TARGET_PARENT}/.${TARGET_BASE}.staging.XXXXXX")"
chmod 700 -- "${STAGE_DIR}"
mkdir -p -- "${STAGE_DIR}/app/puma_canvas"

VENV_DIR="${STAGE_DIR}/venv"
if [[ "${INSTALLER_BACKEND}" == "uv" ]]; then
    "${UV_BIN}" venv --python "${SELECTED_PYTHON}" "${VENV_DIR}"
    VENV_PY="${VENV_DIR}/bin/python"
    if [[ -n "${LOCK_FILE}" ]]; then
        UV_ARGS=(pip install --python "${VENV_PY}" --only-binary :all: --require-hashes)
        if [[ -n "${WHEELHOUSE_DIR}" ]]; then
            UV_ARGS+=(--no-index --find-links "${WHEELHOUSE_DIR}")
        fi
        UV_ARGS+=(-r "${LOCK_FILE}")
        "${UV_BIN}" "${UV_ARGS[@]}"
        "${UV_BIN}" pip check --python "${VENV_PY}"
    fi
else
    "${SELECTED_PYTHON}" -I -m venv "${VENV_DIR}"
    VENV_PY="${VENV_DIR}/bin/python"
    if [[ -n "${LOCK_FILE}" ]]; then
        PIP_ARGS=(-m pip --isolated install --disable-pip-version-check --only-binary :all: --require-hashes)
        if [[ -n "${WHEELHOUSE_DIR}" ]]; then
            PIP_ARGS+=(--no-index --find-links "${WHEELHOUSE_DIR}")
        fi
        PIP_ARGS+=(-r "${LOCK_FILE}")
        "${VENV_PY}" "${PIP_ARGS[@]}"
        "${VENV_PY}" -m pip --isolated check
    fi
fi

# Copy standalone node modules (pure stdlib; zero Canvas SQLite access).
cp -- "${REPO_ROOT}/puma_canvas/__init__.py" "${STAGE_DIR}/app/puma_canvas/__init__.py"
cp -- "${REPO_ROOT}/puma_canvas/remote_node.py" "${STAGE_DIR}/app/puma_canvas/remote_node.py"
cp -- "${REPO_ROOT}/puma_canvas/runtime_manager.py" "${STAGE_DIR}/app/puma_canvas/runtime_manager.py"

HAD_EXISTING="false"
BACKUP_NAME=""
if [[ -d "${TARGET_DIR}" ]]; then
    HAD_EXISTING="true"
    BACKUP_DIR="$(mktemp -d "${TARGET_PARENT}/.${TARGET_BASE}.backup.XXXXXX")"
    chmod 700 -- "${BACKUP_DIR}"
    BACKUP_NAME="$(basename -- "${BACKUP_DIR}")"
fi

"${VENV_PY}" -I -c '
import hashlib, json, os, sys, uuid
from datetime import datetime, timezone

stage_dir, target_dir, python_exe, backend, os_ver, compat_obs, lock_file, wheelhouse_dir, bundle_verified, backup_name, marker_name, receipt_name = sys.argv[1:13]

def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()

copied = {}
app_root = os.path.join(stage_dir, "app", "puma_canvas")
for fname in sorted(os.listdir(app_root)):
    full = os.path.join(app_root, fname)
    if os.path.isfile(full):
        copied[f"app/puma_canvas/{fname}"] = sha256_file(full)

now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
install_id = uuid.uuid4().hex[:12]
marker = {
    "schema_version": "canvas.runtime/1",
    "managed_by": "puma_canvas.runtime_manager",
    "install_id": install_id,
    "installed_at": now,
    "installer_backend": backend,
    "python_exe": python_exe,
    "macos_version": os_ver,
    "system_version_compat_observed": compat_obs,
    "lock_file": lock_file or None,
    "lock_file_sha256": sha256_file(lock_file) if lock_file else None,
    "wheelhouse_dir": wheelhouse_dir or None,
    "bundle_verified": bundle_verified == "true",
    "prefer_uv": backend == "uv",
    "previous_backup_dir_name": backup_name or None,
    "copied_files_sha256": copied,
    "os_version_spoofed": False,
    "tls_verification_weakened": False,
}
receipt = dict(marker)
receipt["target_dir"] = target_dir

for out_name, payload in ((marker_name, marker), (receipt_name, receipt)):
    out_path = os.path.join(stage_dir, out_name)
    tmp_path = out_path + ".pending"
    with open(tmp_path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(payload, fh, indent=2)
        fh.write("\n")
    os.replace(tmp_path, out_path)
' "${STAGE_DIR}" "${TARGET_DIR}" "${SELECTED_PYTHON}" "${INSTALLER_BACKEND}" "${OS_PRODUCT_VERSION}" "${COMPAT_OBSERVED}" "${LOCK_FILE}" "${WHEELHOUSE_DIR}" "${BUNDLE_VERIFIED}" "${BACKUP_NAME}" "${MARKER_NAME}" "${RECEIPT_NAME}"

rollback_on_swap_err() {
    if [[ "${MOVED_EXISTING}" -eq 1 && -n "${BACKUP_DIR}" && -d "${BACKUP_DIR}" && ! -e "${TARGET_DIR}" ]]; then
        "${VENV_PY}" -I -c 'import os, sys; os.replace(sys.argv[1], sys.argv[2])' "${BACKUP_DIR}" "${TARGET_DIR}" || true
    fi
}

if [[ "${HAD_EXISTING}" == "true" ]]; then
    # Use rename(2) via os.replace to atomically replace the empty 0700 mktemp -d placeholder without TOCTOU.
    "${VENV_PY}" -I -c 'import os, sys; os.replace(sys.argv[1], sys.argv[2])' "${TARGET_DIR}" "${BACKUP_DIR}"
    MOVED_EXISTING=1
fi
if ! "${VENV_PY}" -I -c 'import os, sys; os.replace(sys.argv[1], sys.argv[2])' "${STAGE_DIR}" "${TARGET_DIR}"; then
    rollback_on_swap_err
    echo "Error: atomic swap failed; previous installation restored if present." >&2
    exit 1
fi
STAGE_DIR=""

echo "Managed macOS node runtime installed at: ${TARGET_DIR}"
echo "Receipt written to: ${TARGET_DIR}/${RECEIPT_NAME}"
if [[ "${HAD_EXISTING}" == "true" ]]; then
    echo "Previous managed runtime retained at: ${BACKUP_DIR}"
fi
