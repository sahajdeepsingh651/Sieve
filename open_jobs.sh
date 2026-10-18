#!/usr/bin/env bash
# ==============================================================================
# open_jobs.sh - Instant Firefox Tab Launcher for Top Engineering Matches
#
# Usage:
#   ./open_jobs.sh                    -> Opens top 10 job postings directly in Firefox tabs
#   ./open_jobs.sh 5                  -> Opens top 5 job postings in Firefox tabs
#   ./open_jobs.sh <filename>         -> Extracts URLs from any file and opens in Firefox
#   ./open_jobs.sh --html             -> Opens the interactive HTML job dashboard in Firefox
# ==============================================================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPORTS_DIR="${SCRIPT_DIR}/reports"
LINKS_FILE="${REPORTS_DIR}/links_latest.txt"
HTML_FILE="${REPORTS_DIR}/daily_digest_latest.html"

# Ensure reports directory exists
mkdir -p "${REPORTS_DIR}"

# Case 1: User explicitly requests the interactive HTML dashboard
if [[ "${1:-}" == "--html" || "${1:-}" == "-h" ]]; then
    if [[ ! -f "$HTML_FILE" ]]; then
        "${SCRIPT_DIR}/.venv/bin/python" "${SCRIPT_DIR}/main.py" digest > /dev/null 2>&1 || true
    fi
    echo "🌐 Opening Interactive Job Dashboard in Firefox..."
    firefox "$HTML_FILE" &
    exit 0
fi

# Case 2: User passed a file argument (e.g. ./open_jobs.sh reports/daily_digest_2026-10-18.md or links.txt)
if [[ $# -ge 1 && -f "$1" ]]; then
    TARGET_FILE="$1"
    
    # If it's already an HTML file, launch directly in Firefox
    if [[ "$TARGET_FILE" == *.html ]]; then
        echo "🌐 Opening HTML report in Firefox: $TARGET_FILE"
        firefox "$TARGET_FILE" &
        exit 0
    fi
    
    # If text/markdown, parse and extract valid HTTP/HTTPS URLs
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

# Case 3: User passed a count (e.g., ./open_jobs.sh 5) or default to 10
COUNT=10
if [[ $# -ge 1 && "$1" =~ ^[0-9]+$ ]]; then
    COUNT="$1"
fi

# Make sure latest links file is generated
if [[ ! -f "$LINKS_FILE" ]]; then
    echo "⚙️ Generating latest digest and links..."
    "${SCRIPT_DIR}/.venv/bin/python" "${SCRIPT_DIR}/main.py" digest > /dev/null 2>&1 || true
fi

if [[ -f "$LINKS_FILE" ]]; then
    mapfile -t URLS < <(head -n "$COUNT" "$LINKS_FILE")
    if [[ ${#URLS[@]} -eq 0 ]]; then
        echo "❌ No URLs found in $LINKS_FILE. Try running: ./.venv/bin/python main.py run"
        exit 1
    fi
    echo "🚀 Launching top ${#URLS[@]} job applications into Firefox tabs..."
    firefox "${URLS[@]}" &
else
    echo "❌ Could not find $LINKS_FILE. Please run: ./.venv/bin/python main.py digest"
    exit 1
fi
