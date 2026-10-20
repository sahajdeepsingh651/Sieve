#!/usr/bin/env python3
"""
server.py - Lightweight Local Web Dashboard & REST API for Agentic Crawler
Runs with zero external dependencies (Python standard library only).
Allows marking jobs as Applied, Pending, or Archived directly from the browser UI.
"""

import os
import sys
import json
import logging
import subprocess
from datetime import datetime
from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs

# Add parent directory to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from db.storage import JobStorage
from config import DB_PATH, REPORTS_DIR

logger = logging.getLogger("crawler_server")
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

HOST = "127.0.0.1"
PORT = 5050

class CrawlerHTTPHandler(BaseHTTPRequestHandler):
    storage = JobStorage(DB_PATH)

    def _set_headers(self, status=200, content_type="application/json"):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_OPTIONS(self):
        self._set_headers(200, "text/plain")
        self.wfile.write(b"OK")

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)

        if path == "/" or path == "/index.html":
            self._serve_dashboard()
        elif path == "/api/jobs":
            self._handle_get_jobs(query)
        elif path == "/api/summary":
            self._handle_get_summary()
        else:
            self._set_headers(404, "application/json")
            self.wfile.write(json.dumps({"error": "Not Found"}).encode("utf-8"))

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path

        content_length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(content_length) if content_length > 0 else b"{}"
        try:
            payload = json.loads(body.decode("utf-8"))
        except Exception:
            payload = {}

        if path == "/api/status":
            self._handle_update_status(payload)
        elif path == "/api/open":
            self._handle_open_links(payload)
        else:
            self._set_headers(404, "application/json")
            self.wfile.write(json.dumps({"error": "Not Found"}).encode("utf-8"))

    def _serve_dashboard(self):
        html_file = os.path.join(REPORTS_DIR, "daily_digest_latest.html")
        if os.path.exists(html_file):
            with open(html_file, "rb") as f:
                content = f.read()
            self._set_headers(200, "text/html; charset=utf-8")
            self.wfile.write(content)
        else:
            self._set_headers(200, "text/html; charset=utf-8")
            self.wfile.write(b"<h1>No report generated yet. Run: python main.py digest</h1>")

    def _handle_get_jobs(self, query):
        status_filter = query.get("status", [None])[0]
        min_score = float(query.get("min_score", [55.0])[0])
        limit = int(query.get("limit", [100])[0])

        if status_filter:
            jobs = self.storage.get_jobs_by_status(status_filter, limit=limit)
        else:
            jobs = self.storage.get_top_jobs(limit=limit, min_score=min_score, exclude_applied=False)

        jobs_data = [j.dict() for j in jobs]
        self._set_headers(200)
        self.wfile.write(json.dumps({"jobs": jobs_data}).encode("utf-8"))

    def _handle_get_summary(self):
        counts = self.storage.get_status_counts()
        self._set_headers(200)
        self.wfile.write(json.dumps(counts).encode("utf-8"))

    def _handle_update_status(self, payload):
        job_id = payload.get("id")
        new_status = payload.get("status")
        notes = payload.get("notes")

        if not job_id or not new_status:
            self._set_headers(400)
            self.wfile.write(json.dumps({"error": "Missing 'id' or 'status'"}).encode("utf-8"))
            return

        try:
            updated = self.storage.update_status(job_id, new_status, notes=notes)
            if updated:
                logger.info(f"Updated job {job_id} -> {new_status}")
                self._set_headers(200)
                self.wfile.write(json.dumps({
                    "success": True,
                    "job": updated[0].dict(),
                    "summary": self.storage.get_status_counts()
                }).encode("utf-8"))
            else:
                self._set_headers(404)
                self.wfile.write(json.dumps({"error": f"Job {job_id} not found"}).encode("utf-8"))
        except Exception as e:
            logger.error(f"Error updating status: {e}")
            self._set_headers(500)
            self.wfile.write(json.dumps({"error": str(e)}).encode("utf-8"))

    def _handle_open_links(self, payload):
        urls = payload.get("urls", [])
        if urls:
            try:
                subprocess.Popen(["firefox"] + urls)
                self._set_headers(200)
                self.wfile.write(json.dumps({"success": True, "opened": len(urls)}).encode("utf-8"))
            except Exception as e:
                self._set_headers(500)
                self.wfile.write(json.dumps({"error": str(e)}).encode("utf-8"))
        else:
            self._set_headers(400)
            self.wfile.write(json.dumps({"error": "No URLs provided"}).encode("utf-8"))

def run_server():
    server = HTTPServer((HOST, PORT), CrawlerHTTPHandler)
    logger.info(f"🚀 Job Crawler UI Server running at http://{HOST}:{PORT}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        logger.info("Stopping server...")
        server.server_close()

if __name__ == "__main__":
    run_server()
