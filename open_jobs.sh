#!/usr/bin/env bash
# ==============================================================================
# open_jobs.sh - Instant Firefox Tab Launcher & Interactive UI Dashboard
#
# Usage:
#   ./open_jobs.sh                    -> Opens Interactive Dashboard (with Checkboxes) in Firefox
#   ./open_jobs.sh 5                  -> Opens top 5 job postings in Firefox tabs
#   ./open_jobs.sh <filename>         -> Extracts URLs from any file and opens in Firefox
#   ./open_jobs.sh --tabs             -> Opens top 10 job links directly in tabs
# ==============================================================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPORTS_DIR="${SCRIPT_DIR}/reports"
LINKS_FILE="${REPORTS_DIR}/links_latest.txt"
HTML_FILE="${REPORTS_DIR}/daily_digest_latest.html"
PORT=5050
URL="http://127.0.0.1:${PORT}"

# Ensure reports directory exists
mkdir -p "${REPORTS_DIR}"

# Helper: start local server if not running
start_server_if_needed() {
    if curl -s "http://127.0.0.1:${PORT}/api/health" > /dev/null 2>&1; then
        return
    fi
    echo "🚀 Starting the job board at ${URL}..."
    # Prefer the systemd user service (single owner of the port); fall back to a plain background process.
    if systemctl --user cat job-crawler-ui.service > /dev/null 2>&1; then
        systemctl --user start job-crawler-ui.service
    else
        nohup "${SCRIPT_DIR}/.venv/bin/python" "${SCRIPT_DIR}/server.py" >> "${SCRIPT_DIR}/logs/server.log" 2>&1 &
    fi
    for _ in $(seq 1 20); do
        curl -s "http://127.0.0.1:${PORT}/api/health" > /dev/null 2>&1 && return
        sleep 0.5
    done
}

# Case 1: Direct multi-tab launch with count (e.g., ./open_jobs.sh 5 or ./open_jobs.sh --tabs)
# Pulls the top live, matched jobs straight from jobs.db (rejected / stretch / closed are excluded).
if [[ $# -ge 1 && ("$1" =~ ^[0-9]+$ || "$1" == "--tabs") ]]; then
    COUNT=10
    if [[ "$1" =~ ^[0-9]+$ ]]; then
        COUNT="$1"
    fi
    mapfile -t URLS < <("${SCRIPT_DIR}/.venv/bin/python" "${SCRIPT_DIR}/main.py" urls -l "$COUNT" 2>/dev/null)
    if [[ ${#URLS[@]} -eq 0 ]]; then
        echo "❌ No matching jobs found."
        exit 1
    fi
    echo "🚀 Opening top ${#URLS[@]} jobs into Firefox tabs..."
    firefox "${URLS[@]}" &
    exit 0
fi

# Case 2: User passed a file argument (e.g. ./open_jobs.sh reports/daily_digest_2026-10-18.md)
if [[ $# -ge 1 && -f "$1" ]]; then
    TARGET_FILE="$1"
    if [[ "$TARGET_FILE" == *.html ]]; then
        start_server_if_needed
        echo "🌐 Opening HTML report in Firefox: $TARGET_FILE"
        firefox "$TARGET_FILE" &
        exit 0
    fi
    echo "🔍 Extracting job application URLs from: $TARGET_FILE..."
    mapfile -t URLS < <(grep -o -E 'https?://[^ \t\r\n\)"\>]+' "$TARGET_FILE" | grep -v 'localhost' | grep -v '127.0.0.1' | head -n 15)
    if [[ ${#URLS[@]} -eq 0 ]]; then
        echo "❌ No valid URLs found in $TARGET_FILE"
        exit 1
    fi
    echo "🚀 Launching ${#URLS[@]} job postings into Firefox tabs..."
    firefox "${URLS[@]}" &
    exit 0
fi

# Default Case: Start server and open Interactive UI in Firefox
start_server_if_needed
echo "🌐 Opening the job board at ${URL} ..."
firefox "${URL}" &
