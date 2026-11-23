#!/usr/bin/env python3
"""
server.py - Local job board web app + JSON API (standard library only).

    python main.py serve        ->  http://127.0.0.1:5050

The page is web/index.html. Everything it shows comes live from jobs.db.
"""

import os
import re
import sys
import json
import html
import logging
import threading
import subprocess
from datetime import datetime
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from db.storage import JobStorage, VALID_STATUSES
from config import DB_PATH, COMPANIES, LOGS_DIR, RESUME_PATH
from assist import profile as prof, insights as ins, llm, prefs as prefs_mod, resume_intel, autopilot
from assist.apply_urls import apply_url
from assist import mail

logger = logging.getLogger("crawler_server")
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

HOST = "127.0.0.1"
PORT = int(os.getenv("SIEVE_PORT", "5050"))
ROOT = os.path.dirname(os.path.abspath(__file__))
WEB_DIR = os.path.join(ROOT, "web")

storage = JobStorage(DB_PATH)

# A job is "live" when its source's latest complete crawl saw it (one shared definition: db.storage.LIVE_SQL).
from db.storage import LIVE_SQL        # noqa: E402

LIST_COLUMNS = """
    j.id, j.company, j.title, j.url, j.location, j.discovered_at, j.posted_at, j.score, j.tier,
    j.score_breakdown, j.summary_reasons, j.key_technologies, j.status, j.applied_at, j.notes,
    j.status_changed_at, j.last_seen_at, ({live}) AS live
""".format(live=LIVE_SQL)


USERSCRIPT_VERSION = "1.4.0"


def job_for_url(url: str):
    """Map an ATS page URL back to a job row via the posting id embedded in it."""
    tokens = re.findall(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|(?<![\w])\d{6,}|R-?\d{5,}(?:-\d+)?|JR\d{6,}|_\d{6,}(?:-\d)?", url or "", re.I)
    with storage._get_connection() as conn:
        for tok in tokens:
            tok = tok.lstrip("_")
            rows = conn.execute("SELECT * FROM jobs WHERE id LIKE ? OR url LIKE ? LIMIT 3",
                                (f"%{tok}", f"%{tok}%")).fetchall()
            if len(rows) == 1:
                return dict(rows[0])
    return None


def _row_to_dict(row) -> dict:
    d = dict(row)
    d["apply_url"] = apply_url(d.get("company"), d.get("url"))
    for k in ("score_breakdown", "summary_reasons", "key_technologies"):
        try:
            d[k] = json.loads(d[k]) if d[k] else ({} if k == "score_breakdown" else [])
        except (TypeError, ValueError):
            d[k] = {} if k == "score_breakdown" else []
    d["live"] = bool(d.get("live"))
    return d


def description_blocks(raw: str) -> list:
    """Turn ATS HTML (often double-escaped) into [{t: 'h'|'p'|'li', x: text}] blocks."""
    from bs4 import BeautifulSoup
    text = html.unescape(html.unescape(raw or ""))
    soup = BeautifulSoup(text, "html.parser")
    blocks = []
    for el in soup.find_all(["h1", "h2", "h3", "h4", "h5", "strong", "b", "p", "li", "div"]):
        if el.find(["p", "li", "div", "ul", "ol"]):
            continue  # only leaf-ish blocks
        if el.name in ("strong", "b") and el.parent and el.parent.name in ("p", "li"):
            continue
        t = " ".join(el.get_text(" ").split())
        if not t:
            continue
        if el.name != "li" and re.match(r"^[-•*·]\s+", t):
            blocks.append({"t": "li", "x": re.sub(r"^[-•*·]\s+", "", t)})
            continue
        kind = "li" if el.name == "li" else ("h" if el.name in ("h1", "h2", "h3", "h4", "h5", "strong", "b") or (len(t) < 60 and t.endswith(":")) else "p")
        if blocks and blocks[-1]["x"] == t:
            continue
        blocks.append({"t": kind, "x": t})
    if not blocks:
        plain = " ".join(soup.get_text(" ").split())
        blocks = [{"t": "p", "x": s} for s in re.split(r"(?<=[.!?])\s{2,}|\n{2,}", plain) if s.strip()]
    return blocks


def pipeline_counts() -> dict:
    """Live, untouched jobs by verdict: what the Inbox and Stretch views would show."""
    with storage._get_connection() as conn:
        rows = dict(conn.execute(f"""
            SELECT j.tier, count(*) FROM jobs j LEFT JOIN company_crawls c ON c.company = j.company
            WHERE j.status = 'new' AND {LIVE_SQL} GROUP BY j.tier""").fetchall())
    return {"inbox": sum(rows.get(t, 0) for t in ("TOP_TIER", "HIGH_MATCH", "GOOD_MATCH")), "stretch": rows.get("STRETCH", 0)}


_prefs_lock = threading.Lock()


def apply_prefs(new_prefs=None, reset=False) -> dict:
    """Save preferences, re-rank every job, report what changed. Refuses while a crawl is writing."""
    from analyzer.rescore import rescore_all, crawl_lock_held
    from analyzer.scorer import JobScorer
    if crawler.state()["running"] or crawl_lock_held():     # the board's own crawl, or the daily one (holds data/crawl.lock)
        raise RuntimeError("A crawl is running; try again when it finishes.")
    if not _prefs_lock.acquire(blocking=False):
        raise RuntimeError("Already re-ranking; wait a few seconds.")
    try:
        before = pipeline_counts()
        t0 = datetime.now()
        saved = prefs_mod.reset_prefs() if reset else prefs_mod.save_prefs(new_prefs)
        rescore_all(storage, JobScorer())      # built from the saved prefs: same tier cut-offs as the crawl and `main.py rescore`
        return {"prefs": saved, "before": before, "after": pipeline_counts(),
                "seconds": round((datetime.now() - t0).total_seconds(), 1)}
    finally:
        _prefs_lock.release()


def prefs_payload() -> dict:
    p = prefs_mod.get_prefs()
    return {"prefs": p, "derived": prefs_mod.derive(p["years"], p.get("staff")),
            "library": list(prefs_mod.SKILL_LIBRARY),
            "roles": [{"key": k, "label": v[0], "hint": v[2]} for k, v in prefs_mod.ROLE_FAMILIES.items()],
            "cities": [{"key": k, "label": v[0]} for k, v in prefs_mod.CITIES.items()],
            "resume": resume_intel.status()}


class CrawlRunner:
    """Runs `main.py run` in a subprocess so the UI stays responsive."""

    def __init__(self):
        self.lock = threading.Lock()
        self.proc = None
        self.started_at = None
        self.last_exit = None

    def start(self) -> bool:
        with self.lock:
            if self.proc and self.proc.poll() is None:
                return False
            with open(os.path.join(LOGS_DIR, "web_crawl.log"), "a") as log:      # the child keeps its own copy of the handle
                self.proc = subprocess.Popen([sys.executable, os.path.join(ROOT, "main.py"), "run"],
                                             cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
            self.started_at = datetime.now().isoformat(timespec="seconds")
            return True

    def state(self) -> dict:
        with self.lock:
            running = bool(self.proc and self.proc.poll() is None)
            if self.proc and not running:
                self.last_exit = self.proc.returncode
            return {"running": running, "started_at": self.started_at, "last_exit": self.last_exit}


crawler = CrawlRunner()
DAILY_FILE = os.getenv("SIEVE_DAILY_FILE") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "daily_run.json")


def crawl_state() -> dict:
    """The crawl started from this board, or the daily run (started by the laptop-open gate / timer / run_daily.sh)."""
    st = crawler.state()
    if st["running"]:
        return {**st, "phase": "Crawling all sources"}
    try:
        with open(DAILY_FILE) as f:
            d = json.load(f)
        if (datetime.now() - datetime.fromisoformat(d["updated_at"][:19])).total_seconds() < 6 * 3600 and \
                subprocess.run(["systemctl", "--user", "is-active", "job-crawler.service"], capture_output=True, text=True, timeout=5).stdout.strip() in ("active", "activating"):
            return {"running": True, "started_at": d["started_at"][:19], "last_exit": st["last_exit"], "phase": d["phase"], "daily": True}
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        pass
    return st


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        if not self.path.startswith("/api/health"):
            logger.info("%s %s", self.command, self.path)

    def _send(self, status=200, body=None, content_type="application/json"):
        data = body if isinstance(body, (bytes, bytearray)) else json.dumps(body).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _body(self) -> dict:
        n = int(self.headers.get("Content-Length", 0) or 0)
        try:
            return json.loads(self.rfile.read(n).decode("utf-8")) if n else {}
        except ValueError:
            return {}

    def _job_from_payload(self, payload):
        if payload.get("id"):
            with storage._get_connection() as conn:
                row = conn.execute("SELECT * FROM jobs WHERE id = ?", (payload["id"],)).fetchone()
            return dict(row) if row else None
        return job_for_url(payload.get("url", ""))

    # ------------------------------------------------------------------ GET
    def _host_ok(self) -> bool:
        # Blocks DNS-rebinding pages from reading profile/resume through a hostname they control.
        return (self.headers.get("Host") or "").split(":")[0] in ("127.0.0.1", "localhost")

    def do_GET(self):
        if not self._host_ok():
            return self._send(403, {"error": "bad host"})
        parsed = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(parsed.query).items()}
        routes = {
            "/api/jobs": self.get_jobs,
            "/api/job": self.get_job,
            "/api/rejected": self.get_rejected,
            "/api/health": self.get_health,
            "/api/summary": lambda q: self._send(200, storage.get_status_counts()),  # legacy digest page
            "/api/profile": lambda q: self._send(200, {"fields": prof.PROFILE_FIELDS, "values": prof.get_profile(),
                                                       "resume": bool(prof.resume_path()),
                                                       "resume_file": os.path.basename(prof.resume_path() or "") or None}),
            "/api/answers": lambda q: self._send(200, {"answers": prof.list_answers()}),
            "/api/prefs": lambda q: self._send(200, prefs_payload()),
            "/api/insights": lambda q: self._send(200, {"pipeline": ins.pipeline_stats()} if q.get("part") == "pipeline" else ins.insights()),
            "/api/autofill": self.get_autofill,
            "/api/autopilot": lambda q: self._send(200, {"runs": autopilot.list_runs()}),
            "/api/mail": lambda q: self._send(200, {**mail.status(), "events": mail.list_events()}),
            "/api/hello": lambda q: (logger.info("autofill script v%s loaded on %s", q.get("v"), (q.get("url") or "")[:120]),
                                     self._send(200, {"ok": True}))[1],
        }
        try:
            if parsed.path == "/sieve.user.js":
                with open(os.path.join(WEB_DIR, "sieve.user.js"), "rb") as f:
                    return self._send(200, f.read(), "application/javascript; charset=utf-8")
            if parsed.path == "/api/resume.pdf":
                path = prof.resume_path()
                if not path:
                    return self._send(404, {"error": f"No resume PDF found in {os.path.dirname(RESUME_PATH)}; put it there or set RESUME_PATH in .env"})
                with open(path, "rb") as f:
                    return self._send(200, f.read(), "application/pdf")
            if parsed.path == "/api/autopilot/shot":
                shot = os.path.join(autopilot.DATA_DIR, f"run_{int(q.get('run', 0))}_p{int(q.get('page', 1))}.png")
                if not os.path.exists(shot):
                    return self._send(404, {"error": "no screenshot"})
                with open(shot, "rb") as f:
                    return self._send(200, f.read(), "image/png")
            if parsed.path in ("/", "/index.html"):
                with open(os.path.join(WEB_DIR, "index.html"), "rb") as f:
                    return self._send(200, f.read(), "text/html; charset=utf-8")
            if parsed.path in routes:
                return routes[parsed.path](q)
            self._send(404, {"error": "Not found"})
        except Exception as e:
            logger.exception("GET %s failed", self.path)
            self._send(500, {"error": str(e)})

    def get_jobs(self, q):
        """Every job worth a look (eligible/stretch) plus everything already in the pipeline."""
        with storage._get_connection() as conn:
            rows = conn.execute(f"""
                SELECT {LIST_COLUMNS} FROM jobs j LEFT JOIN company_crawls c ON c.company = j.company
                WHERE j.tier != 'REJECTED' OR j.status != 'new'
            """).fetchall()
        self._send(200, {"jobs": [_row_to_dict(r) for r in rows]})

    def get_autofill(self, q):
        job = job_for_url(q.get("url", ""))
        self._send(200, {
            "version": USERSCRIPT_VERSION,
            "profile": prof.get_profile(),
            "answers": {**prof.get_answers(), **(autopilot.job_answers(job["id"]) if job else {})},    # job-specific wins
            "job": {k: job[k] for k in ("id", "title", "company", "status")} if job else None,
        })

    def get_job(self, q):
        with storage._get_connection() as conn:
            row = conn.execute(f"""
                SELECT {LIST_COLUMNS}, j.description FROM jobs j
                LEFT JOIN company_crawls c ON c.company = j.company WHERE j.id = ?
            """, (q.get("id", ""),)).fetchone()
        if not row:
            return self._send(404, {"error": "Job not found"})
        d = _row_to_dict(row)
        d["blocks"] = description_blocks(d.pop("description") or "")
        self._send(200, d)

    def get_rejected(self, q):
        """Audit view: live, untouched jobs the filter threw out, with the reason."""
        gate = q.get("gate", "")
        term = f"%{q.get('q', '').strip().lower()}%"
        limit = min(int(q.get("limit", 400)), 2000)
        params = [term, term]
        sql = f"""
            SELECT j.id, j.company, j.title, j.location, j.url, j.discovered_at, j.summary_reasons,
                   json_extract(j.score_breakdown, '$.gate') AS gate
            FROM jobs j LEFT JOIN company_crawls c ON c.company = j.company
            WHERE j.tier = 'REJECTED' AND j.status = 'new' AND {LIVE_SQL}
              AND (lower(j.title) LIKE ? OR lower(j.company) LIKE ?)
        """
        if gate:
            sql += " AND json_extract(j.score_breakdown, '$.gate') = ?"
            params.append(gate)
        with storage._get_connection() as conn:
            counts = dict(conn.execute(f"""
                SELECT json_extract(j.score_breakdown, '$.gate'), count(*) FROM jobs j
                LEFT JOIN company_crawls c ON c.company = j.company
                WHERE j.tier = 'REJECTED' AND j.status = 'new' AND {LIVE_SQL} GROUP BY 1
            """).fetchall())
            # India-located rejections first: those are the ones worth double-checking.
            rows = conn.execute(sql + """
                ORDER BY (lower(j.location) LIKE '%india%' OR lower(j.location) LIKE '%bengaluru%'
                          OR lower(j.location) LIKE '%bangalore%' OR lower(j.location) LIKE '%hyderabad%'
                          OR lower(j.location) LIKE '%pune%' OR lower(j.location) LIKE '%gurugram%'
                          OR lower(j.location) LIKE '%mumbai%' OR lower(j.location) LIKE '%noida%') DESC,
                         j.discovered_at DESC LIMIT ?
            """, params + [limit]).fetchall()
        jobs = []
        for r in rows:
            d = dict(r)
            d["reason"] = (json.loads(d.pop("summary_reasons") or "[]") or [""])[0]
            jobs.append(d)
        self._send(200, {"counts": counts, "jobs": jobs})

    def get_health(self, q):
        with storage._get_connection() as conn:
            run = conn.execute("SELECT * FROM crawl_runs ORDER BY started_at DESC LIMIT 1").fetchone()
            live = conn.execute(f"""
                SELECT count(*) FROM jobs j LEFT JOIN company_crawls c ON c.company = j.company
                WHERE {LIVE_SQL}
            """).fetchone()[0]
        crawls = {c["company"]: c for c in storage.get_company_crawls()}
        sources = []
        for comp in (c for c in COMPANIES if c.enabled):
            c = crawls.get(comp.name, {})
            sources.append({
                "company": comp.name, "type": comp.crawler_type,
                "last_success_at": c.get("last_success_at"), "last_attempt_at": c.get("last_attempt_at"),
                "count": c.get("last_count"), "error": c.get("last_error"),
            })
        self._send(200, {
            "last_run": dict(run) if run else None,
            "live_postings": live,
            "sources": sources,
            "crawl": crawl_state(),
        })

    # ----------------------------------------------------------------- POST
    def do_POST(self):
        path = urlparse(self.path).path
        # Custom header = browsers must preflight cross-site requests, which we never approve.
        # Stops any website you visit from changing your data on this local server.
        if not self._host_ok() or self.headers.get("X-Sieve") != "1":
            return self._send(403, {"error": "missing X-Sieve header"})
        payload = self._body()
        try:
            if path == "/api/profile":
                return self._send(200, {"values": prof.save_profile(payload.get("values") or {})})
            if path == "/api/prefs":
                try:
                    result = apply_prefs(payload.get("prefs") or {})
                except RuntimeError as e:
                    return self._send(409, {"error": str(e)})
                if payload.get("mark_resume_seen"):
                    resume_intel.mark_reviewed()
                return self._send(200, result)
            if path == "/api/prefs/reset":
                try:
                    return self._send(200, apply_prefs(reset=True))
                except RuntimeError as e:
                    return self._send(409, {"error": str(e)})
            if path == "/api/resume/seen":
                resume_intel.mark_reviewed()
                return self._send(200, {"ok": True})
            if path == "/api/answers/delete":
                prof.delete_answer(payload.get("qnorm", ""))
                return self._send(200, {"ok": True})
            if path == "/api/draft":
                job = self._job_from_payload(payload)
                try:
                    text = llm.draft_answer(payload.get("question", ""), job, int(payload.get("max_words") or 150))
                except llm.LLMUnavailable as e:
                    return self._send(503, {"error": str(e)})
                return self._send(200, {"text": text, "needs_user": not text})
            if path == "/api/referral":
                job = self._job_from_payload(payload)
                if not job:
                    return self._send(404, {"error": "Job not found"})
                try:
                    msg, ai = llm.draft_referral(job), True
                except llm.LLMUnavailable:
                    msg, ai = llm.referral_template(job), False
                from urllib.parse import quote
                search = ("https://www.linkedin.com/search/results/people/?keywords="
                          + quote(f"{job['company']} software engineer") + "&origin=GLOBAL_SEARCH_HEADER")
                return self._send(200, {"message": msg, "ai": ai, "search_url": search})
            if path == "/api/submitted":
                learned = prof.learn_answers(payload.get("fields") or [])
                job = job_for_url(payload.get("url", ""))
                marked = None
                # final=false: you clicked Submit (learn the answers only). final=true (or absent, older scripts): the
                # site accepted the form, so the job is Applied.
                if job and payload.get("final", True) is not False and job["status"] not in ("applied", "interviewing", "offer"):
                    marked = storage.set_status_exact(job["id"], "applied").status
                logger.info("Submission captured: %s (learned %d answers)", job["id"] if job else payload.get("url"), learned)
                return self._send(200, {"ok": True, "learned": learned, "job": job and job["id"], "status": marked})
            if path == "/api/autopilot/start":
                job = self._job_from_payload(payload) if payload.get("id") else None
                url = apply_url(job["company"], job["url"]) if job else payload.get("url", "")
                try:
                    run = autopilot.start(job["id"] if job else None, url, job["title"] if job else "", job["company"] if job else "",
                                          headless=payload["headless"] if "headless" in payload else None, record=bool(payload.get("record")))
                except ValueError as e:
                    return self._send(400, {"error": str(e)})
                except RuntimeError as e:
                    return self._send(409, {"error": str(e)})
                if job and job["status"] == "new":
                    storage.set_status_exact(job["id"], "pending")
                if job:
                    llm.warm_company_context(job)   # reads the company's site while the form loads
                return self._send(202, {"run": run})
            if path == "/api/autopilot/warm":
                job = self._job_from_payload(payload)
                if job:
                    llm.warm_company_context(job)
                return self._send(200, {"ok": bool(job)})
            if path == "/api/autopilot/batch":
                picks = autopilot.enqueue_batch(max(1, min(25, int(payload.get("n") or 10))), headless=payload.get("headless", True))
                return self._send(202, {"queued": [{"company": j["company"], "title": j["title"], "run_id": j["run_id"]} for j in picks]})
            if path == "/api/autopilot/answer":
                ok = autopilot.answer_question(int(payload.get("id", 0)), payload.get("answer"), bool(payload.get("skip")))
                return self._send(200 if ok else 409, {"ok": ok, **({} if ok else {"error": "That question is already answered or its tab is gone."})})
            if path == "/api/mail/connect":
                try:
                    mail.connect_account(payload.get("user", ""), payload.get("app_password", ""))
                except ValueError as e:
                    return self._send(400, {"error": str(e)})
                threading.Thread(target=mail.check, daemon=True).start()
                return self._send(200, mail.status())
            if path == "/api/mail/disconnect":
                mail.disconnect()
                return self._send(200, mail.status())
            if path == "/api/mail/check":
                r = mail.check()
                return self._send(200 if not r.get("error") else 502, {k: v for k, v in r.items() if k != "events"} | {"error": r.get("error")})
            if path == "/api/mail/seen":
                threading.Thread(target=mail.mark_seen, daemon=True).start()   # Gmail round trip: don't block the page
                return self._send(200, {"ok": True})
            if path == "/api/autopilot/focus":
                res = autopilot.review(int(payload.get("run", 0)))
                if not res["ok"] and not res.get("error"):
                    res["error"] = "That Chrome tab is closed. Press f on the job to open it again."
                return self._send(200 if res["ok"] else 409, res)
            if path == "/api/autopilot/stop":
                return self._send(200, {"ok": autopilot.stop(int(payload.get("run", 0)))})
            if path == "/api/status":
                status = payload.get("status")
                if status not in VALID_STATUSES:
                    return self._send(400, {"error": f"status must be one of {VALID_STATUSES}"})
                job = storage.set_status_exact(payload.get("id", ""), status, payload.get("notes"))
                if not job:
                    return self._send(404, {"error": "Job not found"})
                return self._send(200, {"ok": True, "status": job.status, "applied_at": job.applied_at})
            if path == "/api/notes":
                with storage._get_connection() as conn:
                    conn.execute("UPDATE jobs SET notes = ? WHERE id = ?",
                                 (payload.get("notes") or None, payload.get("id", "")))
                    conn.commit()
                return self._send(200, {"ok": True})
            if path == "/api/crawl":
                started = crawler.start()
                return self._send(202 if started else 409, {"started": started, **crawler.state()})
            self._send(404, {"error": "Not found"})
        except Exception as e:
            logger.exception("POST %s failed", path)
            self._send(500, {"error": str(e)})


def _mail_loop():
    """Check Gmail every 10 minutes while the board runs (only once you have connected it in Profile)."""
    import time
    while True:
        try:
            if mail.configured():
                mail.check()
        except Exception:                                            # noqa: BLE001
            logger.exception("mail check failed")
        time.sleep(600)


def run_server():
    threading.Thread(target=_mail_loop, daemon=True, name="mail").start()
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    logger.info(f"Job board running at http://{HOST}:{PORT}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.server_close()


if __name__ == "__main__":
    run_server()
