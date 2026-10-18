#!/usr/bin/env bash
set -e

# Resolve script directory
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" >/dev/null 2>&1 && pwd)"
cd "$DIR"

# Ensure venv python exists
PYTHON_BIN="$DIR/.venv/bin/python"
if [ ! -f "$PYTHON_BIN" ]; then
    echo "Virtual environment not found at $PYTHON_BIN. Please set up .venv first."
    exit 1
fi

echo "=================================================="
echo "🎯 Starting Daily Job Crawl: $(date)"
echo "=================================================="

# Run crawl across all 30 companies
"$PYTHON_BIN" main.py run

echo "=================================================="
echo "✅ Finished Daily Job Crawl: $(date)"
echo "=================================================="
