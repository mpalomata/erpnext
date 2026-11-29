#!/usr/bin/env bash
# Create the project virtualenv (.venv) with the tools used outside the bench:
# the bench CLI, ruff and pre-commit.
#
#   scripts/setup_venv.sh            # create or update .venv
#   source .venv/bin/activate
#
# ERPNext itself only runs inside a Frappe bench; scripts/local_test.sh builds one in Docker.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV="${VENV:-$ROOT/.venv}"
PYTHON="${PYTHON:-python3}"
RUFF_VERSION="0.2.0"   # keep in step with .pre-commit-config.yaml

if ! "$PYTHON" -c 'import sys; sys.exit(sys.version_info < (3, 14))'; then
	echo "ERPNext needs Python 3.14 or newer; $PYTHON is $("$PYTHON" -V 2>&1). Set PYTHON=/path/to/python3.14." >&2
	exit 1
fi

if command -v uv >/dev/null 2>&1; then
	[ -d "$VENV" ] || uv venv --python "$PYTHON" "$VENV"
	uv pip install --python "$VENV/bin/python" --upgrade frappe-bench "ruff==$RUFF_VERSION" pre-commit
else
	[ -d "$VENV" ] || "$PYTHON" -m venv "$VENV"
	"$VENV/bin/python" -m pip install --upgrade pip
	"$VENV/bin/python" -m pip install --upgrade frappe-bench "ruff==$RUFF_VERSION" pre-commit
fi

if [ -d "$ROOT/.git" ]; then
	(cd "$ROOT" && "$VENV/bin/pre-commit" install >/dev/null) || echo "pre-commit hook not installed (non-fatal)"
fi

echo "Ready: source $VENV/bin/activate"
"$VENV/bin/bench" --version 2>/dev/null | sed 's/^/bench /' || true
"$VENV/bin/ruff" --version
