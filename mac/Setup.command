#!/bin/sh
# Install the preview in this directory only. No shell profile or global tool changes.
set -eu
umask 077
if [ "$#" -gt 1 ] || { [ "$#" -eq 1 ] && [ "$1" != --agents ]; }; then
    echo "Usage: sh Setup.command [--agents]" >&2
    exit 2
fi
cd "$(dirname "$0")"
root=$(pwd -P)
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
for tool in uv git shasum; do
    command -v "$tool" >/dev/null || { echo "Missing $tool. Install it and rerun Setup.command." >&2; exit 1; }
done
git --version >/dev/null
shasum -a 256 --check --quiet SHA256SUMS
envdir="$root/runtime/.venv"
if test -L "$root/runtime" || test -L "$envdir"; then
    echo "Unexpected linked runtime. Extract a new copy." >&2; exit 1
fi
if ! test -x "$envdir/bin/python"; then
    uv --no-config venv --python 3.12 "$envdir"
fi
python="$envdir/bin/python"
"$python" -I -B -c 'import sys; assert sys.version_info[:2] == (3, 12)'
(
    cd runtime
    uv --no-config pip install --python "$python" --no-deps --only-binary :all: --require-hashes -r requirements.txt
    uv --no-config pip check --python "$python"
)
if ! test -L "$envdir/bin/ds-preview"; then
    ln -s ds "$envdir/bin/ds-preview"
fi
test "$(readlink "$envdir/bin/ds-preview")" = ds
"$python" -EsB team-knowledge/team.py init
./team-knowledge/tk status --json >/dev/null
./ds-preview --json doctor >/dev/null
if [ "${1:-}" = --agents ]; then
    "$python" -EsB team-knowledge/team.py install-agent --ds "$root/ds-preview"
else
    echo "Optional: sh Setup.command --agents connects Codex and Claude Code for this user."
fi
echo "Ready. No existing ds or tk installation was changed."
echo "Try the isolated five-step demo: sh Walkthrough.command"
echo "From this folder: ./tk preview  (work documents)  or  ./ds-preview /  (project menu)"
echo "This kit does not configure deployment credentials. Use --dry-run for deployment plans."
