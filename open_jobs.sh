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
    if ! curl -s "http://127.0.0.1:${PORT}/api/summary" > /dev/null 2>&1; then
        echo "🚀 Starting local UI server at ${URL}..."
        nohup "${SCRIPT_DIR}/.venv/bin/python" "${SCRIPT_DIR}/server.py" >> "${SCRIPT_DIR}/logs/server.log" 2>&1 &
        sleep 0.5
    fi
}

# Ensure reports exist
if [[ ! -f "$HTML_FILE" ]]; then
    "${SCRIPT_DIR}/.venv/bin/python" "${SCRIPT_DIR}/main.py" digest > /dev/null 2>&1 || true
fi

# Case 1: Direct multi-tab launch with count (e.g., ./open_jobs.sh 5 or ./open_jobs.sh --tabs)
if [[ $# -ge 1 && ("$1" =~ ^[0-9]+$ || "$1" == "--tabs") ]]; then
    COUNT=10
    if [[ "$1" =~ ^[0-9]+$ ]]; then
        COUNT="$1"
    fi
    start_server_if_needed
    if [[ -f "$LINKS_FILE" ]]; then
        mapfile -t URLS < <(head -n "$COUNT" "$LINKS_FILE")
        echo "🚀 Opening top ${#URLS[@]} jobs into Firefox tabs..."
        firefox "${URLS[@]}" &
        exit 0
    fi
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
echo "🌐 Opening Interactive Job Dashboard (with Checkboxes & Multi-Tab Launcher) in Firefox..."
firefox "${URL}" &
