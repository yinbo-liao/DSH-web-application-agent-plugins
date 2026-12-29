#!/usr/bin/env sh
# QA Engineering Suite wrapper (dry-run by default).
set -eu
DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
exec python3 "$DIR/qa_gate.py" "$@"
