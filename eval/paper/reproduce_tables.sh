#!/usr/bin/env bash
# Recompute the paper's evaluation tables from the released per-case CSVs.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
uv run python eval/paper/compute_tables.py "$@"
