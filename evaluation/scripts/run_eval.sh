#!/usr/bin/env bash
# Run the full evaluation (agentic vs baseline) and print the comparison.
# Usage: ./evaluation/scripts/run_eval.sh [base_url]
set -euo pipefail
BASE="${1:-http://localhost:8000}"

echo "Running evaluation against $BASE ..."
curl -sS -X POST "$BASE/api/evaluate" \
  -H 'Content-Type: application/json' \
  -d '{"system":"both"}'
echo
echo
echo "Comparison:"
curl -sS "$BASE/api/analytics/comparison"
echo
echo
echo "Per-question results (latest 20):"
curl -sS "$BASE/api/evaluate/results" | head -c 4000
echo
