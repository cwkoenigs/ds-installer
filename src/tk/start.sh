#!/bin/sh
# One-time setup and recovery; no changes to system Python or global skill folders.
set -eu
cd "$(dirname "$0")"
export PATH="$HOME/.local/bin:/opt/homebrew/bin:$PATH"
if ! command -v git >/dev/null; then echo "Install Git, then run this command again." >&2; exit 1; fi
if command -v uv >/dev/null; then
    uv run --no-project --python 3.12 python -B team.py init >&2
    exec uv run --no-project --python 3.12 --with-requirements requirements.txt python -B server.py "$@"
fi
python3.12 -B team.py init >&2
if ! test -x .venv/bin/python; then python3.12 -m venv .venv; fi
if ! test -x .venv/bin/zensical || ! .venv/bin/python -m pip check >/dev/null 2>&1 || ! .venv/bin/python -c 'from importlib.metadata import version;assert all(version(n)==v for n,v in (line.strip().split("==") for line in open("requirements.txt") if line.strip()))' >/dev/null 2>&1; then
    .venv/bin/python -m pip install --disable-pip-version-check --retries 3 -r requirements.txt >&2
fi
export PATH="$PWD/.venv/bin:$PATH"
exec .venv/bin/python -B server.py "$@"
