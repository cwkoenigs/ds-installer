#!/bin/sh
set -eu
here=$(CDPATH='' cd -P "$(dirname "$0")" && pwd)
app="$here/Team-Knowledge-Mac"
# Only the new reader code runs. Existing Git data, drafts and remotes stay in place.
unset TK_READER_WORKSPACE
if [ -z "${DS_TK:-}" ] || [ "$DS_TK" = "$HOME/ds-work/current/tk" ]; then
    unset DS_TK
    export TK_READER_WORKSPACE="$here/team-knowledge"
fi
case "${0##*/}" in
    tk) exec "$app/tk" "$@" ;;
    ds-preview) exec "$app/ds-preview" "$@" ;;
    *) echo "Run sh install.sh first." >&2; exit 1 ;;
esac
