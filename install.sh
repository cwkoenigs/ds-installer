#!/bin/sh
# Run from the distribution checkout, never install code into the user's wiki.
set -eu
umask 077
case "$#:${1:-}" in 0:|1:--agents) ;; *) echo "Usage: sh install.sh [--agents]" >&2; exit 2;; esac
unset DS_TK DS_DEFAULTS DS_FAKE TK_READER_WORKSPACE GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
CDPATH='' cd "$(dirname "$0")"
for tool in git uv shasum unzip; do
    command -v "$tool" >/dev/null || { echo "Missing $tool. Install it and retry." >&2; exit 1; }
done
git --version >/dev/null
shasum -a 256 -c Team-Knowledge-Mac.zip.sha256
dest="$HOME/ds-work"
mkdir -p "$dest"
if git -C "$dest" rev-parse --git-dir >/dev/null 2>&1; then
    echo "Install outside a Git checkout. No wiki files were changed." >&2; exit 1
fi
current="$dest/current"
if [ -e "$current" ] && [ ! -L "$current" ]; then
    echo "$current is not an installer link. Nothing was replaced." >&2; exit 1
fi
legacy="$dest/Team-Knowledge-Mac"
data="$dest/team-knowledge"
if [ -e "$data" ] || [ -L "$data" ]; then
    wiki="$data"
elif [ -e "$legacy" ] || [ -L "$legacy" ]; then
    wiki="$legacy/team-knowledge"
elif [ -L "$current" ]; then
    echo "Existing wiki link missing. Restore it before updating." >&2; exit 1
else
    wiki=""
fi
if [ -n "$wiki" ]; then
    if [ ! -f "$wiki/knowledge.toml" ] || [ ! -e "$wiki/.git" ]; then
        echo "Expected an initialized wiki at $wiki. No data replaced." >&2; exit 1
    fi
    echo "Keeping your wiki at $wiki"
fi
id=$(shasum -a 256 Team-Knowledge-Mac.zip.sha256 launch.sh | shasum -a 256 | cut -c1-16)
releases="$dest/releases"
mkdir -p "$releases"
release="$releases/$id"
app="$release/Team-Knowledge-Mac"
if [ ! -e "$release" ]; then
    stage=$(mktemp -d "$releases/.unpack.XXXXXX")
    trap 'rm -rf "$stage"' EXIT
    unzip -q Team-Knowledge-Mac.zip -d "$stage"
    cp launch.sh "$stage/tk"
    chmod 700 "$stage/tk"
    ln -s tk "$stage/ds-preview"
    ln -s "$data" "$stage/team-knowledge"
    mv "$stage" "$release"
    trap - EXIT
fi
if ! sh "$app/Setup.command" >/dev/null; then
    echo "Setup failed. Retry sh install.sh; the active release was not switched." >&2; exit 1
fi
python="$app/runtime/.venv/bin/python"
if [ -z "$wiki" ]; then
    # Keep the initial empty wiki independent of every runtime, including this one.
    seed=$(mktemp -d "$dest/.wiki.XXXXXX")
    trap 'rm -rf "$seed"' EXIT
    cp -R "$app/team-knowledge" "$seed/wiki"
    mv "$seed/wiki" "$data"
    rmdir "$seed"
    trap - EXIT
elif [ "$wiki" != "$data" ]; then
    ln -s "$wiki" "$data"
fi
TK_READER_WORKSPACE="$data" "$python" -EsB "$app/team-knowledge/team.py" init
"$python" -I -B - "$current" "$release" <<'PY'
import os, sys
from pathlib import Path
current, release = map(Path, sys.argv[1:])
if current.is_symlink() and current.resolve() != release:
    print("Previous version:", current.resolve())
pending = current.with_name(".current-" + str(os.getpid()))
pending.symlink_to(release, target_is_directory=True)
os.replace(pending, current)
PY
if [ "${1:-}" = --agents ]; then
    DS_TK="$current/tk" "$python" -EsB "$app/team-knowledge/team.py" install-agent --ds "$current/ds-preview"
fi
echo "Ready. Your wiki: $data"
echo 'Open the tool: cd ~/ds-work/current && ./ds-preview /'
echo 'Open the website: ~/ds-work/current/tk open --port 0'
