#!/bin/sh
set -eu
here=$(CDPATH='' cd -P "$(dirname "$0")" && pwd)
app="$here/Team-Knowledge-Mac"
# A project command still runs in the caller's directory. The installation
# location is the default parent for new projects, not a directory to cd to.
DS_WORKSPACE=$(CDPATH='' cd -P "$here/../../.." && pwd)
IFS= read -r DS_PROJECTS_DIR < "$here/project-parent"
export DS_WORKSPACE DS_PROJECTS_DIR
if [ -d "$DS_WORKSPACE/ds-work/.uv" ]; then
    export UV_PYTHON_INSTALL_DIR="${UV_PYTHON_INSTALL_DIR:-$DS_WORKSPACE/ds-work/.uv/python}"
    export UV_PYTHON_BIN_DIR="${UV_PYTHON_BIN_DIR:-$DS_WORKSPACE/ds-work/.uv/bin}"
    export UV_CACHE_DIR="${UV_CACHE_DIR:-$DS_WORKSPACE/ds-work/.uv/cache}"
fi
# These commands belong to the installed pair, not an optional external wiki.
case "${1:-}" in
    update|where) exec "$app/runtime/.venv/bin/python" -IB "$here/update.py" "$@" ;;
esac
# Only the new reader code runs. Existing Git data, drafts and remotes stay in place.
unset TK_READER_WORKSPACE
if [ -z "${DS_TK:-}" ] || [ "$DS_TK" -ef "$here/tk" ]; then
    unset DS_TK
    export TK_READER_WORKSPACE="$here/team-knowledge"
fi
case "${0##*/}" in
    tk) exec "$app/tk" "$@" ;;
    ds-preview) exec "$app/ds-preview" "$@" ;;
    *) echo "Run sh install.sh first." >&2; exit 1 ;;
esac
