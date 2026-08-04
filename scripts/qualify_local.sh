#!/usr/bin/env bash
set -euo pipefail

repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo"

python_bin="${PYTHON:-python3}"
if [[ ! -x .venv-qualify/bin/python ]]; then
  "$python_bin" -m venv .venv-qualify
fi

.venv-qualify/bin/python -m pip install --upgrade -c constraints/qualification.txt pip
.venv-qualify/bin/python -m pip install -c constraints/qualification.txt '.[dev]'
.venv-qualify/bin/python scripts/qualify_local.py --profile standard
