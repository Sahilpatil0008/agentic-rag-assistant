#!/usr/bin/env bash
# Runs the evaluation set through the agent and the baseline. Results go to evaluation/results/.
# Stop the app first: both use the same database and the same local model.
# Usage: evaluation/scripts/run_eval.sh [--category multi-hop] [--ids db-01 db-02] [--web]
set -euo pipefail
cd "$(dirname "$0")/../../backend"
python=.venv/bin/python
[ -x "$python" ] || python=python3
exec "$python" -m app.evaluation.cli "$@"
