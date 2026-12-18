#!/bin/sh
# Bootstrap the installer itself without adding a package to system Python.
set -eu
umask 077
export DS_CALLER_PATH="$PATH"
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
unset DS_TK DS_DEFAULTS DS_FAKE TK_READER_WORKSPACE GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE
unset GIT_COMMON_DIR GIT_OBJECT_DIRECTORY GIT_ALTERNATE_OBJECT_DIRECTORIES PYTHONPATH PYTHONHOME
CDPATH='' cd "$(dirname "$0")"
for tool in git uv shasum unzip; do
    command -v "$tool" >/dev/null || { echo "Missing $tool. Install it and retry." >&2; exit 1; }
done
git --version >/dev/null
if [ "${1:-}" != --rollback ]; then
    shasum -a 256 -c Team-Knowledge-Mac.zip.sha256
fi
exec uv --no-config run --no-project --python 3.12 python -IB install.py "$@"
