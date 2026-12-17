#!/bin/sh
# Install the release beside (not inside) the GitHub checkout.
set -eu
umask 077
unset DS_TK DS_DEFAULTS DS_FAKE GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
CDPATH='' cd "$(dirname "$0")"
for tool in git uv shasum unzip; do
    command -v "$tool" >/dev/null || { echo "Missing $tool. Install it and retry." >&2; exit 1; }
done
git --version >/dev/null
shasum -a 256 -c Team-Knowledge-Mac.zip.sha256

dest="$HOME/ds-work"
kit="$dest/Team-Knowledge-Mac"
if git -C "$HOME" rev-parse --git-dir >/dev/null 2>&1; then
    echo "Your home directory is in a Git repository. Extract the ZIP outside any repository instead." >&2
    exit 1
fi
if ! mkdir "$dest"; then
    echo "Could not create $dest. No files were replaced." >&2
    echo "For an existing installation, use $kit rather than extracting again." >&2
    exit 1
fi
unzip -q Team-Knowledge-Mac.zip -d "$dest"
cd "$kit"
if ! sh Setup.command; then
    echo "After fixing the error, retry: cd ~/ds-work/Team-Knowledge-Mac && sh Setup.command" >&2
    exit 1
fi
printf '\n%s\n' 'Next: cd ~/ds-work/Team-Knowledge-Mac && ./tk preview --port 0'
