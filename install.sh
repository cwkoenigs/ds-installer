#!/bin/sh
# Bootstrap the installer itself without adding a package to system Python.
set -eu
umask 077
export DS_CALLER_PATH="$PATH"
DS_INSTALL_ROOT=$(pwd -P)
export DS_INSTALL_ROOT
unset DS_WORKSPACE DS_PROJECTS_DIR
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
unset DS_TK DS_DEFAULTS DS_FAKE TK_READER_WORKSPACE GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE
unset GIT_COMMON_DIR GIT_OBJECT_DIRECTORY GIT_ALTERNATE_OBJECT_DIRECTORIES PYTHONPATH PYTHONHOME
CDPATH='' cd "$(dirname "$0")"
for tool in git uv shasum unzip; do
    command -v "$tool" >/dev/null || { echo "Missing $tool. Install it and retry." >&2; exit 1; }
done
git --version >/dev/null
if [ "${1:-}" = --gitlab ]; then
    shift
    exec uv --no-config run --no-project --python 3.12 python -IB handoff.py "$@"
fi
if [ "${1:-}" != --rollback ]; then
    shasum -a 256 -c Team-Knowledge-Mac.zip.sha256
fi
# Keep new uv-managed Python downloads and installer caches in this workspace.
# Respect explicitly managed, shared uv locations. Rollback must not create a workspace.
root="$DS_INSTALL_ROOT/ds-work"
if [ "${1:-}" = --rollback ] && [ ! -f "$root/.previous.json" ]; then
    echo "No previous release here. Run rollback from the original install folder." >&2
    exit 1
fi
if [ -L "$root" ] || [ -L "$root/.uv" ]; then
    echo "Unexpected linked tool directory under $DS_INSTALL_ROOT. Nothing replaced." >&2
    exit 1
fi
if [ ! -d "$root" ] || [ -d "$root/.uv" ]; then
    export UV_PYTHON_INSTALL_DIR="${UV_PYTHON_INSTALL_DIR:-$root/.uv/python}"
    export UV_PYTHON_BIN_DIR="${UV_PYTHON_BIN_DIR:-$root/.uv/bin}"
    export UV_CACHE_DIR="${UV_CACHE_DIR:-$root/.uv/cache}"
fi
exec uv --no-config run --no-project --python 3.12 python -IB install.py "$@"
