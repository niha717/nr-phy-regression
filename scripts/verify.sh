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
PYTHONPATH="$legacy_dir" python -m nrqa.trace --output reports/trace-old.json
python -m nrqa.trace --output reports/trace-new.json
python -m nrqa.sweep
python -m nrqa.link --device "${DEVICE:-cpu}" --baseline evidence/cpu.json --output reports/link
python -m nrqa.report --grid reports/grid/summary.json --triage data/triage.json
