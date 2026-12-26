#!/usr/bin/env bash
# One-step build + install for SteamOS (Steam Deck, Legion Go S, ...) and other x86-64 Linux.
# Python packages stay inside this folder: no sudo, no pacman, no system changes.
#   ./steamos.sh --game hogwarts               build and install Mode 1
#   ./steamos.sh --game ff7rebirth --mode 2    build and install (or switch to) Mode 2
#   ./steamos.sh --game hogwarts --uninstall   remove the mod
# Everything else is passed on to build_pinyin_subs.py. --dry-run installs nothing.
set -euo pipefail
root="$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")"

die() { echo "[ERROR] $*" >&2; exit 1; }
[[ "$(uname -s)-$(uname -m)" == Linux-x86_64 ]] || die "This script is for x86-64 Linux / SteamOS."
[[ $EUID -ne 0 ]] || die "Run this as your normal user, not with sudo."
command -v python3 >/dev/null || die "Missing required tool: python3"
python3 -c 'import sys; sys.exit(sys.version_info < (3, 9))' || die "Python 3.9+ is required."

# .ready is written last, so an interrupted setup is simply redone.
wanted="$(cat "$root/requirements.txt" "$root/requirements-oodle.txt")"
if [[ "$wanted" != "$(cat "$root/.venv/.ready" 2>/dev/null)" ]] || ! "$root/.venv/bin/python" -c '' 2>/dev/null; then
    echo "[SETUP] Python packages"
    rm -rf "$root/.venv"
    python3 -m venv "$root/.venv" || die "Could not create a Python virtual environment."
    pip=("$root/.venv/bin/python" -m pip install --quiet --disable-pip-version-check)
    "${pip[@]}" -r "$root/requirements.txt"
    # The Oodle decoder, pinned by hash, ready-made wheels only
    "${pip[@]}" --require-hashes --only-binary :all: -r "$root/requirements-oodle.txt"
    printf '%s\n' "$wanted" > "$root/.venv/.ready"
fi

action=(--install)
for arg in "$@"; do
    [[ "$arg" != --uninstall ]] || action=()
done
exec "$root/.venv/bin/python" "$root/build_pinyin_subs.py" ${action[@]+"${action[@]}"} "$@"
