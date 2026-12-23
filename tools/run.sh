#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
if [[ ! -x .runtime/python || ! -f .runtime/env ]]; then
  echo "Run bash tools/bootstrap.sh from the project root first." >&2
  exit 1
fi
set +u
# The environment resolves library paths relative to the project root.
source .runtime/env
set -u
export FORMA_BASE="$PWD" PYTHONDONTWRITEBYTECODE=1
# Use the interpreter recorded by bootstrap, including in non-interactive shells.
python_bin="$(readlink -f .runtime/python)"
unset PYTHONHOME
export PATH="$(dirname "$python_bin"):$PATH"
exec "$python_bin" tools/start.py --compact --ensure-dispatcher "$@"
