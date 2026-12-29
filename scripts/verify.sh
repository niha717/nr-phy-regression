#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p reports
python -m ruff check nrqa tests
python -m pytest --junitxml=reports/junit.xml --cov=nrqa --cov-branch --cov-report=term-missing --cov-report=json:reports/coverage.json
python -m nrqa.audit --output reports/new.json
legacy_dir="${LEGACY_DIR:-$PWD/.legacy}"
if [[ ! -f "$legacy_dir/sionna/__init__.py" ]]; then
  python -m pip install --no-deps --target "$legacy_dir" sionna-no-rt==2.1.0
fi
PYTHONPATH="$legacy_dir" python -m nrqa.audit --legacy --output reports/old.json
python -m nrqa.sweep
python -m nrqa.link --device "${DEVICE:-cpu}" --output reports/link
python -m nrqa.report --old reports/old.json --new reports/new.json --link reports/link --output reports/index.html
