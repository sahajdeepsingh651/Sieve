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

# Progress marker the board reads to show "Daily run in progress: <phase>" (removed when this script ends).
STATUS_FILE="${SIEVE_DAILY_FILE:-$DIR/data/daily_run.json}"
mkdir -p "$(dirname "$STATUS_FILE")"
STARTED="$(date -Iseconds)"
phase() { printf '{"phase": "%s", "started_at": "%s", "updated_at": "%s"}\n' "$1" "$STARTED" "$(date -Iseconds)" > "$STATUS_FILE"; }
trap 'rm -f "$STATUS_FILE"' EXIT
phase "Starting"

echo "=================================================="
echo "🎯 Starting Daily Job Crawl: $(date)"
echo "=================================================="

# The timer can fire on resume before networking is up (Persistent=true catch-up).
# Wait up to 5 minutes for DNS before crawling, otherwise every company fails.
phase "Waiting for the network"
for i in $(seq 1 30); do
    if getent hosts boards-api.greenhouse.io >/dev/null 2>&1; then
        break
    fi
    echo "Network not ready (attempt $i/30), waiting 10s..."
    sleep 10
done

# Run crawl across all companies (exits non-zero if nothing was scanned)
phase "Crawling all sources"
"$PYTHON_BIN" main.py run

# Desktop ping with today's new matches and due follow-ups
phase "Ranking new matches"
"$PYTHON_BIN" main.py notify || true

# Autopilot: open the top jobs (default 10, see Preferences) as tabs in one Chrome window and fill them,
# so the application forms are ready for you to review when you sit down. It never submits.
# Skipped when today's batch already ran, or the batch size is 0.
phase "Starting Autopilot (opening your top applications in Chrome)"
"$PYTHON_BIN" main.py autopilot || true

echo "=================================================="
echo "✅ Finished Daily Job Crawl: $(date)"
echo "=================================================="
