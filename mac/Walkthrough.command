#!/bin/sh
set -eu
cd "$(dirname "$0")"
if ! test -x runtime/.venv/bin/ds-preview; then
    echo "Run sh Setup.command in this folder first." >&2
    exit 1
fi
shasum -a 256 --check --quiet SHA256SUMS
exec runtime/.venv/bin/python -IB walkthrough.py "$@"
