"""
Sieve Autopilot: opens an application in a visible Chrome window, fills it, asks you the questions it can't
answer, and stops with the form ready for YOU to review and submit.

How it works
  * The fill logic is web/sieve.user.js (the same code Violentmonkey runs in Firefox). Autopilot injects it
    into a Playwright-driven Chrome and calls its window.__sieve API, so there is one filler, not two.
  * Questions the filler can't answer land in the `apply_questions` table; the board shows them, you answer,
    Autopilot types the answer in and saves it to `answers` so you are asked each question once.
  * It never submits. Two independent guards (see GUARD_JS): the injected script has no code path that clicks
    or submits, and the page blocks synthetic clicks on submit-like controls and submits with no recent human
    input. Only your real click goes through. (Any future LLM-driven step must keep this: its clicks are
    "trusted", so it needs its own refusal of submit-like targets.)

Many applications, one Chrome: each run is a tab in the same window. Press `f` for one job, or let the morning
batch (main.py autopilot) open the top N; a single runner process fills the tabs one after another and keeps the
window open on the finished forms until you submit or close them.

Run state lives in `apply_runs` (one row per run, status 'queued' -> ... -> 'ready' -> 'submitted'); the runner is
detached from the board server (systemd-run) so restarting the board does not close your review tabs.
"""
import os
import re
import sys
import json
import time
import base64
import fcntl
import signal
import sqlite3
import secrets
import logging
import subprocess
from datetime import datetime
from typing import Dict, List, Optional
from urllib.parse import urlparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from config import DB_PATH, LOGS_DIR            # noqa: E402
from assist import profile as prof              # noqa: E402

logger = logging.getLogger("autopilot")

DATA_DIR = os.getenv("SIEVE_DATA_DIR") or os.path.join(ROOT, "data", "autopilot")          # screenshots / videos: contain your details, git-ignored
PROFILE_DIR = os.path.expanduser(os.getenv("SIEVE_CHROME_PROFILE", "~/.sieve/chrome-profile"))
PROFILE_DIR_HEADLESS = PROFILE_DIR + "-headless"        # background fills never share a profile with the window you review in
FORCE_HEADLESS = bool(os.getenv("SIEVE_FORCE_HEADLESS"))   # tests: run the "visible" runner headless too
USERSCRIPT = os.path.join(ROOT, "web", "sieve.user.js")
ACTIVE = ("queued", "starting", "opening", "waiting_form", "filling", "needs_input", "ready")
FINISHED = ("submitted", "closed", "failed", "cancelled")
SUBMIT_TEXT = r"^(submit( your)?( application)?|send application|finish|complete application)$"
LOCAL_HOSTS = ("127.0.0.1", "localhost")


# ------------------------------------------------------------------ storage
def _conn():
    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS apply_runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT, job_id TEXT, url TEXT, title TEXT, company TEXT,
            status TEXT, message TEXT, pid INTEGER, headless INTEGER DEFAULT 0, record INTEGER DEFAULT 0,
            report TEXT, started_at TEXT, updated_at TEXT);
        CREATE TABLE IF NOT EXISTS apply_questions (
            id INTEGER PRIMARY KEY AUTOINCREMENT, run_id INTEGER, page INTEGER, idx INTEGER, label TEXT, kind TEXT,
            options TEXT, answer TEXT, state TEXT DEFAULT 'pending', created_at TEXT);
    """)
    conn.execute("CREATE TABLE IF NOT EXISTS job_answers (job_id TEXT, qnorm TEXT, answer TEXT, PRIMARY KEY (job_id, qnorm))")
    try:
        conn.execute("ALTER TABLE apply_runs ADD COLUMN focus INTEGER DEFAULT 0")
    except sqlite3.OperationalError:
        pass                                      # already there
    try:
        conn.execute("ALTER TABLE apply_runs ADD COLUMN parent_id INTEGER")
    except sqlite3.OperationalError:
        pass
    return conn


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def set_run(run_id: int, **fields):
    """Update a run. A write that would make a finished run (cancelled / closed / ...) active again is ignored:
    you pressed Stop or Review while the runner was mid-fill, and its late "ready" must not undo that."""
    fields["updated_at"] = _now()
    cols = ", ".join(f"{k} = ?" for k in fields)
    guard = ""
    if fields.get("status") in ACTIVE:
        guard = f" AND status NOT IN ({','.join('?' * len(FINISHED))})"
    with _conn() as conn:
        conn.execute(f"UPDATE apply_runs SET {cols} WHERE id = ?{guard}", (*fields.values(), run_id, *(FINISHED if guard else ())))
        conn.commit()


def get_run(run_id: int) -> Optional[Dict]:
    with _conn() as conn:
        row = conn.execute("SELECT * FROM apply_runs WHERE id = ?", (run_id,)).fetchone()
    return dict(row) if row else None


def _alive(pid) -> bool:
    try:
        os.kill(int(pid), 0)
    except (TypeError, ValueError, ProcessLookupError):
        return False
    except PermissionError:
        return True
    try:                                    # the pid may have been reused by an unrelated process
        with open(f"/proc/{int(pid)}/cmdline", "rb") as f:
            return b"assist.autopilot" in f.read()
    except OSError:
        return True


def _runner_lock_path(headless: bool = True) -> str:
    os.makedirs(DATA_DIR, exist_ok=True)
    return os.path.join(DATA_DIR, "runner.lock" if headless else "runner-visible.lock")


def runner_alive(headless: bool = True) -> bool:
    """Two runners: the background (headless) one fills; the visible one only opens what you ask to review.
    Each holds an exclusive flock for its whole life; if we can take it, nobody is running."""
    fd = os.open(_runner_lock_path(headless), os.O_CREAT | os.O_RDWR)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.flock(fd, fcntl.LOCK_UN)
        return False
    except OSError:
        return True
    finally:
        os.close(fd)


def active_runs() -> List[Dict]:
    with _conn() as conn:
        rows = [dict(r) for r in conn.execute(f"SELECT * FROM apply_runs WHERE status IN ({','.join('?' * len(ACTIVE))}) ORDER BY id", ACTIVE)]
    if not rows:
        return rows
    mode_alive = {True: runner_alive(True), False: runner_alive(False)}
    out = []
    for r in rows:
        alive = mode_alive[bool(r["headless"])] or (r["status"] not in ("queued", "starting") and _alive(r["pid"]))   # pid: survives runner upgrades
        age = (datetime.now() - datetime.fromisoformat(r["updated_at"])).total_seconds()
        if r["status"] == "ready" and r["headless"]:
            # Background fills close their tab once filled (reviewing reopens a fresh one), so no runner is expected.
            if age > 24 * 3600:
                set_run(r["id"], status="closed", message="Expired: filled more than a day ago. Press f on the job to prepare it again.")
                continue
            out.append(r)
            continue
        if not alive and r["status"] not in ("queued", "starting"):
            # The runner died without saying so (Chrome killed, crash): don't leave ghosts that block the board.
            set_run(r["id"], status="failed", message="Autopilot stopped unexpectedly (Chrome closed or the process was killed).")
            continue
        if not alive and r["status"] in ("queued", "starting") and age > 90:
            set_run(r["id"], status="failed", message="Autopilot never started; see logs/autopilot.log.")
            continue
        out.append(r)
    for mode in (True, False):
        if not mode_alive[mode] and any(r["status"] in ("queued", "starting") and bool(r["headless"]) == mode for r in out):
            ensure_runner(mode)          # e.g. the runner crashed with work still queued
    return out


def active_run() -> Optional[Dict]:
    runs = active_runs()
    return runs[0] if runs else None


def list_runs(limit: int = 40) -> List[Dict]:
    active_runs()   # reaps dead runs first
    with _conn() as conn:
        runs = [dict(r) for r in conn.execute("SELECT * FROM apply_runs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()]
        for r in runs:
            r["report"] = json.loads(r["report"]) if r["report"] else None
            r["questions"] = [dict(q) for q in conn.execute("SELECT * FROM apply_questions WHERE run_id = ? ORDER BY id", (r["id"],))]
            for q in r["questions"]:
                q["options"] = json.loads(q["options"] or "[]")
    return runs


def answer_question(qid: int, answer: Optional[str], skip: bool = False) -> bool:
    with _conn() as conn:
        row = conn.execute("SELECT * FROM apply_questions WHERE id = ? AND state = 'pending'", (qid,)).fetchone()
        if not row:
            return False
        answer = None if skip else (answer or "").strip()
        conn.execute("UPDATE apply_questions SET answer = ?, state = ? WHERE id = ?", (answer, "skipped" if skip else "answered", qid))
        if not skip and answer:
            def keep(q):                    # job-scoped copy: a long answer survives the review window refilling the form
                jid = (conn.execute("SELECT job_id FROM apply_runs WHERE id = ?", (q["run_id"],)).fetchone() or [None])[0]
                if jid:
                    conn.execute("INSERT OR REPLACE INTO job_answers (job_id, qnorm, answer) VALUES (?, ?, ?)",
                                 (jid, prof.normalize_question(q["label"]), answer))
            keep(row)
            # The same short question on the other tabs ("Nationality", "Privacy notice") gets the same answer.
            # Free text ("Why us?", cover letters) is company-specific: it must never land in another company's form.
            qn = prof.normalize_question(row["label"])
            for o in conn.execute("SELECT * FROM apply_questions WHERE state = 'pending' AND id != ?", (qid,)).fetchall():
                opts = json.loads(o["options"] or "[]")
                same = prof.normalize_question(o["label"]) == qn
                if same and ((opts and answer in opts) or (not opts and o["kind"] != "textarea" and len(answer) <= 100)):
                    conn.execute("UPDATE apply_questions SET answer = ?, state = 'answered' WHERE id = ?", (answer, o["id"]))
                    keep(o)
        conn.commit()
    return True


def job_answers(job_id: Optional[str]) -> Dict[str, str]:
    """Answers you gave for this specific job (any length): merged over the learned answers when its form is filled."""
    if not job_id:
        return {}
    with _conn() as conn:
        return {r["qnorm"]: r["answer"] for r in conn.execute("SELECT qnorm, answer FROM job_answers WHERE job_id = ?", (job_id,))}


# ------------------------------------------------------------------ what Autopilot may touch
def _match_regex(pat: str) -> Optional[str]:
    """A userscript @match pattern as a regex anchored on the real host: `*` in the host may only span hostname
    characters (never `/`, `?`, `@`, `:`), so https://evil.example/x.greenhouse.io/ cannot pass."""
    m = re.match(r"^(https?|\*)://([^/]+)(/.*)?$", pat)
    if not m:
        return None
    scheme = "https?" if m.group(1) == "*" else m.group(1)
    host = re.escape(m.group(2)).replace(r"\*", "[A-Za-z0-9.-]*")
    path = re.escape(m.group(3) or "/*").replace(r"\*", ".*")
    return f"^{scheme}://{host}{path}$"


def _userscript_hosts() -> List[str]:
    """The sites the userscript declares with @match: Autopilot honours the same list, nothing broader."""
    out = []
    for m in re.finditer(r"^// @match\s+(\S+)", open(USERSCRIPT).read(), re.M):
        pat = m.group(1)
        if "127.0.0.1" in pat:
            continue
        rx = _match_regex(pat)
        if rx:
            out.append(rx)
    return out


def url_allowed(url: str) -> bool:
    u = urlparse(url)
    if u.scheme in ("http", "https") and (u.hostname or "") in LOCAL_HOSTS and "@" not in (u.netloc or ""):
        return True
    return any(re.match(p, url) for p in _userscript_hosts())


GM_PATHS = ("/api/autofill", "/api/draft", "/api/resume.pdf", "/api/submitted", "/api/hello")


# JS injected before the userscript. GM_xmlhttpRequest is bridged to Python (so no browser CORS / private-network
# rules apply, and only GM_PATHS reach the board).
SHIM_JS = r"""
const GM_xmlhttpRequest = (o) => {          // a closure const: page scripts cannot see or call it
  const u = new URL(o.url);
  __B({ method: o.method, path: u.pathname + u.search, data: o.data || null, responseType: o.responseType || "json" })
    .then((r) => {
      let response = r.json;
      if (o.responseType === "blob") {
        const bin = atob(r.b64), arr = new Uint8Array(bin.length);
        for (let i = 0; i < bin.length; i++) arr[i] = bin.charCodeAt(i);
        response = new Blob([arr], { type: r.type });
      }
      o.onload({ status: r.status, response });
    })
    .catch(() => o.onerror && o.onerror());
};
"""

# Guard 2 of 2 (guard 1: the filler has no code path that clicks or submits).
#  - A real click has isTrusted=true; a script's `el.click()` does not -> blocked on submit-like controls.
#  - form.requestSubmit() fires a browser-made (trusted) submit event, so it is caught differently: a submit is
#    only allowed if a human clicked/typed in this tab within the last 90s (long enough for reCAPTCHA callbacks).
GUARD_JS = r"""
(function () {
  let humanAt = 0;
  for (const t of ["pointerdown", "mousedown", "keydown", "click", "touchstart"])
    addEventListener(t, (e) => { if (e.isTrusted) humanAt = Date.now(); }, true);
  const SUBMITISH = new RegExp(__SUBMIT__, "i");
  const text = (b) => ((b.innerText || b.value || "").replace(/\s+/g, " ").trim());
  const recent = () => Date.now() - humanAt <= 90000;
  // A <button> with no type inside a form IS a submit button, whatever it says on it.
  const isSubmitType = (b) => b.matches('input[type="submit"], input[type="image"], button[type="submit"]') || (b.matches("button:not([type])") && !!b.form);
  document.addEventListener("click", (e) => {
    if (e.isTrusted) return;
    const b = e.target.closest && e.target.closest('button, input[type="submit"], input[type="image"], [role="button"]');
    if (b && (isSubmitType(b) || SUBMITISH.test(text(b))) && !recent()) {
      e.preventDefault(); e.stopImmediatePropagation(); console.warn("[sieve-guard] blocked a synthetic click on", text(b));
    }
  }, true);
  // form.submit() fires no submit event at all, so wrap it.
  const nativeSubmit = HTMLFormElement.prototype.submit;
  HTMLFormElement.prototype.submit = function () {
    if (!recent()) { console.warn("[sieve-guard] blocked form.submit() nobody clicked"); return; }
    return nativeSubmit.apply(this, arguments);
  };
  document.addEventListener("submit", (e) => {
    if (!e.isTrusted || !recent()) { e.preventDefault(); e.stopImmediatePropagation(); console.warn("[sieve-guard] blocked a form submit nobody clicked"); }
  }, true);
})();
"""


def build_init_script(binding: str, extra_hosts: List[str]) -> str:
    allow = _userscript_hosts() + [f"^https?://{re.escape(h)}[:/]" for h in extra_hosts]
    shim = SHIM_JS
    guard = GUARD_JS.replace("__SUBMIT__", json.dumps(SUBMIT_TEXT))
    userscript = open(USERSCRIPT).read()
    return f"""(function () {{
  if (window.top !== window) return;
  const OK = {json.dumps(allow)};
  if (!OK.some((r) => new RegExp(r).test(location.href))) return;
  const __B = window[{json.dumps(binding)}];
  try {{ delete window[{json.dumps(binding)}]; }} catch (e) {{ /* the closure copy is the only one we use */ }}
  {shim}
  {guard}
  const go = () => {{ {userscript} }};
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", go, {{ once: true }}); else go();
}})();"""


# ------------------------------------------------------------------ the runner
def _api_base() -> str:
    return os.getenv("SIEVE_API") or f"http://127.0.0.1:{os.getenv('SIEVE_PORT', '5050')}"


def _make_gm(state: Dict):
    import requests

    def gm(source, args):
        # Only the page we opened may call this, and only the few endpoints the filler needs.
        path = args.get("path") or ""
        page = source.get("page")
        page_url = page.url if page else ""
        if page is not None and source.get("frame") is not None and source["frame"] != page.main_frame:
            logger.warning("blocked gm call from a sub-frame of %s", page_url[:80])      # ads / embeds on the page
            return {"status": 403, "json": {"error": "not allowed"}}
        if not url_allowed(page_url) or not any(path.split("?")[0] == p for p in GM_PATHS):
            logger.warning("blocked gm call %s from %s", path, page_url[:80])
            return {"status": 403, "json": {"error": "not allowed"}}
        try:
            data = json.loads(args["data"]) if args.get("data") else None
        except ValueError:
            data = None
        # The userscript reports twice: when you click Submit (learn answers only) and, once the site really
        # accepted the form, with final=true. Only the second marks the run submitted.
        if path.startswith("/api/submitted") and page in state["page_run"] and (data or {}).get("final", True):
            state["submitted"].add(state["page_run"][page])
        try:
            resp = requests.request(args.get("method") or "GET", _api_base() + path, json=data,
                                    timeout=300 if path.startswith("/api/draft") else 90, headers={"X-Sieve": "1"})
        except requests.RequestException as e:
            return {"status": 502, "json": {"error": str(e)}}
        if args.get("responseType") == "blob":
            return {"status": resp.status_code, "b64": base64.b64encode(resp.content).decode(),
                    "type": resp.headers.get("Content-Type", "application/octet-stream")}
        try:
            return {"status": resp.status_code, "json": resp.json()}
        except ValueError:
            return {"status": resp.status_code, "json": {}}
    return gm




def _questions_from(report: List[Dict]) -> List[Dict]:
    out = []
    for f in report:
        if f["state"] != "you" or f["kind"] in ("file", "checkbox") or f["value"]:
            continue    # files/consent boxes are yours to do on the page; anything already filled is not a question
        out.append(f)
    return out


def _lost(before: List[Dict], after: List[Dict]) -> List[str]:
    """Fields the filler filled that are empty again: the site re-rendered the form (hydration) and wiped them."""
    now = {f["label"]: f["value"] for f in after}
    return [f["label"] for f in before if f["state"] in ("filled", "ai") and f["kind"] != "file" and f["value"] and not now.get(f["label"])]


def _snapshot(page, run_id, n, pages_done, fields, partial):
    shot = os.path.join(DATA_DIR, f"run_{run_id}_p{n}.png")
    try:
        page.screenshot(path=shot, full_page=True, timeout=20000)
    except Exception:                                                # noqa: BLE001
        shot = None
    entry = {"n": n, "url": page.url, "title": page.title(), "fields": fields, "shot": bool(shot), "partial": partial}
    pages = [p for p in pages_done if p["n"] != n] + [entry]
    pages_done[:] = sorted(pages, key=lambda p: p["n"])
    set_run(run_id, report=json.dumps({"pages": pages_done}))


class _Tab:
    """One run = one tab. phase: load -> (asking) -> ready; the runner ticks every tab in turn."""

    def __init__(self, run_id: int, page, job_id: Optional[str], headless: bool = True):
        self.id, self.page, self.job_id, self.headless = run_id, page, job_id, headless
        self.last_url = ""
        self.asking_since = 0.0
        self.pages_done: List[Dict] = []
        self.seen = set()
        self.phase = "load"
        self.n = 0
        self.url0 = ""
        self.announced = False
        self.done_at: Optional[float] = None
        self.next_check = 0.0


def _finalize(tab: _Tab):
    page, run_id = tab.page, tab.id
    final = page.evaluate("window.__sieve.report(false)")
    tab.seen.add((page.url.split("#")[0], tuple(sorted(r["label"] for r in final))))
    _snapshot(page, run_id, tab.n, tab.pages_done, final, partial=False)
    todo = sum(1 for f in final if f["state"] == "you" and not f["value"])
    bg = bool((get_run(run_id) or {}).get("headless"))
    set_run(run_id, status="ready",
            message=("Filled in the background — " if bg else "Ready for your review — ")
                    + (f"{todo} item{'s' if todo != 1 else ''} still need{'s' if todo == 1 else ''} you. " if todo else "")
                    + ("Click Review application to open it in Chrome, check it, then click Submit yourself." if bg
                       else "Check the tab in Chrome, then click Submit yourself."))
    tab.phase = "ready"


def _fill_page(tab: _Tab):
    page, run_id = tab.page, tab.id
    tab.n = len(tab.pages_done) + 1
    tab.last_url = page.url.split("#")[0]
    set_run(run_id, status="filling", message=f"Filling page {tab.n}…" if tab.n > 1 else "Filling the form…")
    try:                                   # let the site finish loading/hydrating before typing into it
        page.wait_for_load_state("networkidle", timeout=8000)
    except Exception:                                                # noqa: BLE001
        pass
    page.wait_for_timeout(1500)
    rep = page.evaluate("window.__sieve.fill()")
    for _ in range(2):
        page.wait_for_timeout(2000)
        lost = _lost(rep, page.evaluate("window.__sieve.report(false)"))
        if not lost:
            break
        set_run(run_id, message=f"The page re-rendered and cleared {len(lost)} field(s); filling again…")
        rep = page.evaluate("window.__sieve.fill()")
    asks = _questions_from(rep)
    if not asks:
        return _finalize(tab)
    with _conn() as conn:
        for f in asks:
            conn.execute("INSERT INTO apply_questions (run_id, page, idx, label, kind, options, created_at) VALUES (?,?,?,?,?,?,?)",
                         (run_id, tab.n, f["i"], f["label"][:300], f["kind"], json.dumps(f["options"]), _now()))
        conn.commit()
    _snapshot(page, run_id, tab.n, tab.pages_done, rep, partial=True)   # lets you see what is filled while you answer
    set_run(run_id, status="needs_input", message=f"{len(asks)} question{'s' if len(asks) != 1 else ''} for you — answer on the board (Autopilot tab).")
    tab.phase, tab.url0, tab.asking_since = "asking", page.url, time.time()


def _apply_answers(tab: _Tab):
    """Non-blocking: type in whatever you have answered so far; finish the page when nothing is pending."""
    from playwright.sync_api import Error as PWError
    page = tab.page
    with _conn() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM apply_questions WHERE run_id = ? AND page = ?", (tab.id, tab.n))]
    for q in [q for q in rows if q["state"] == "answered"]:
        ok = False
        try:
            ok = page.evaluate("([i, v, l]) => window.__sieve.fillOne(i, v, l)", [q["idx"], q["answer"], q["label"]])
        except PWError:
            pass
        with _conn() as conn:
            conn.execute("UPDATE apply_questions SET state = ? WHERE id = ?", ("applied" if ok else "manual", q["id"]))
            conn.commit()
        if ok:
            prof.learn_answers([{"label": q["label"], "value": q["answer"]}])
    pending = [q for q in rows if q["state"] == "pending"]
    if page.url.split("#")[0] != tab.url0.split("#")[0]:       # you moved on to another page: those questions are stale
        with _conn() as conn:
            conn.execute("UPDATE apply_questions SET state = 'skipped' WHERE run_id = ? AND page = ? AND state = 'pending'", (tab.id, tab.n))
            conn.commit()
        pending = []
    if not pending:
        _finalize(tab)


def _close(page):
    try:
        page.close()
    except Exception:                                                # noqa: BLE001
        pass


def _raise_tab(page):
    """Switch Chrome to this tab and, best effort, bring its window in front of whatever is on screen."""
    import shutil
    try:
        page.bring_to_front()
        title = page.title()
    except Exception:                                                # noqa: BLE001
        return
    if shutil.which("wmctrl") and title:
        time.sleep(0.3)                                              # let the window manager see the new title
        subprocess.run(["wmctrl", "-a", title], capture_output=True, timeout=5, check=False, env={**os.environ, **_display_env()})


def _tick(tab: _Tab, state: Dict, ctx) -> bool:
    """Advance one tab. Returns False when the tab is finished and should be dropped."""
    from playwright.sync_api import Error as PWError
    page, rid = tab.page, tab.id
    row = get_run(rid)
    if not row or row["status"] in FINISHED and tab.done_at is None:          # stopped from the board
        _close(page)
        return False
    if page.is_closed():
        if tab.done_at is None:
            set_run(rid, status="closed", message="Tab closed without submitting.")
        return False
    if row.get("focus"):
        with _conn() as conn:
            conn.execute("UPDATE apply_runs SET focus = 0 WHERE id = ?", (rid,))
            conn.commit()
        _raise_tab(page)
    if rid in state["submitted"]:
        if tab.done_at is None:
            set_run(rid, status="submitted", message="Submitted ✓ — recorded as applied.")
            tab.done_at = time.time()
        return False            # the tab stays open on the site's confirmation page; closing it is up to you
    if tab.phase == "asking" and time.time() - tab.asking_since > 6 * 3600:
        set_run(rid, status="closed", message="Expired: nobody answered the questions for 6 hours. Press f on the job to start again.")
        _close(page)
        return False
    try:
        if tab.phase == "asking":
            _apply_answers(tab)
            if tab.phase == "ready" and tab.headless:
                _close(page)         # filled; reviewing opens a fresh window and refills from your saved answers
                return False
            return True
        if time.time() < tab.next_check:
            return True
        tab.next_check = time.time() + (1.0 if tab.phase == "load" else 2.5)
        if not page.evaluate("!!(window.__sieve && window.__sieve.formPresent())"):
            if not tab.announced and not tab.pages_done:
                set_run(rid, status="waiting_form",
                        message="Waiting for the application form. If the site asks you to sign in or click Apply, do it in this tab.")
                tab.announced = True
            return True
        rep = page.evaluate("window.__sieve.report(false)")
        sig = (page.url.split("#")[0], tuple(sorted(r["label"] for r in rep)))
        if sig in tab.seen:
            return True
        tab.seen.add(sig)
        if tab.phase == "ready" and sig[0] == tab.last_url:
            return True              # the same page grew a conditional field while you review: never refill over you
        _fill_page(tab)
        if tab.phase == "ready" and tab.headless:
            _close(page)
            return False
    except PWError:
        if page.is_closed():
            set_run(rid, status="closed", message="Tab closed without submitting.")
            return False                  # navigation in flight otherwise: the next tick sees the new page
    return True


def _queued(headless: bool = True) -> List[Dict]:
    with _conn() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM apply_runs WHERE status = 'queued' AND headless = ? ORDER BY id", (int(headless),))]


def _claim(run_id: int) -> bool:
    with _conn() as conn:
        cur = conn.execute("UPDATE apply_runs SET status = 'opening', pid = ?, message = 'Opening the application…', updated_at = ? "
                           "WHERE id = ? AND status = 'queued'", (os.getpid(), _now(), run_id))
        conn.commit()
        return cur.rowcount > 0


def _warm(job_id: Optional[str]):
    """Ask the board server to fetch the company brief now (it caches it), while the form loads."""
    if not job_id:
        return

    def go():
        try:
            import requests
            requests.post(_api_base() + "/api/autopilot/warm", json={"id": job_id}, headers={"X-Sieve": "1"}, timeout=10)
        except Exception:                                            # noqa: BLE001
            pass
    import threading
    threading.Thread(target=go, daemon=True).start()


def _notify(since: str):
    import shutil
    with _conn() as conn:
        ready, asking = [conn.execute("SELECT count(*) FROM apply_runs WHERE headless = 1 AND status = ? AND updated_at >= ?", (st, since)).fetchone()[0]
                         for st in ("ready", "needs_input")]
    if shutil.which("notify-send") and (asking or ready):
        subprocess.run(["notify-send", "-a", "Sieve", "Autopilot is done filling",
                        f"{ready} ready to review" + (f", {asking} need your answers" if asking else "") + ". Open the Sieve board → Today."],
                       timeout=10, check=False)


def serve(headless: bool = True):
    """A runner: one Chrome, one tab per run, until you close Chrome or everything is finished.
    headless=True is the background filler; headless=False is the window you review in (opened on request)."""
    from playwright.sync_api import sync_playwright
    lock = os.open(_runner_lock_path(headless), os.O_CREAT | os.O_RDWR)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return                                  # another runner is alive and will pick the queued runs up
    os.makedirs(DATA_DIR, exist_ok=True)
    profile_dir = PROFILE_DIR_HEADLESS if headless else PROFILE_DIR
    os.makedirs(profile_dir, exist_ok=True)
    first = None
    for _ in range(40):
        q = _queued(headless)
        if q:
            first = q[0]
            break
        time.sleep(0.5)
    if not first:
        return
    state: Dict = {"submitted": set(), "page_run": {}}
    binding = "__sg_" + secrets.token_hex(6)
    tabs: Dict[int, _Tab] = {}
    closed = {"v": False}
    with sync_playwright() as pw:
        kw = dict(channel="chrome", headless=headless or FORCE_HEADLESS, ignore_default_args=["--enable-automation"],
                  args=["--disable-blink-features=AutomationControlled",
                        # Many tabs are filled while hidden; stop Chrome from throttling their timers.
                        "--disable-background-timer-throttling", "--disable-renderer-backgrounding",
                        "--disable-backgrounding-occluded-windows"])
        if os.getenv("SIEVE_CDP_PORT") and not headless:      # tests only (the review window is the one a human acts in): lets a harness click Submit like a human would
            kw["args"].append(f"--remote-debugging-port={os.environ['SIEVE_CDP_PORT']}")
        if headless or FORCE_HEADLESS:
            kw["viewport"] = {"width": 1366, "height": 1000}
        else:
            kw["no_viewport"] = True
        if first["record"]:
            kw["record_video_dir"] = os.path.join(DATA_DIR, f"run_{first['id']}_video")
            kw["record_video_size"] = {"width": 1280, "height": 800}
        ctx = pw.chromium.launch_persistent_context(profile_dir, **kw)
        ctx.on("close", lambda *_: closed.update(v=True))
        ctx.expose_binding(binding, _make_gm(state))
        ctx.add_init_script(build_init_script(binding, list(LOCAL_HOSTS)))
        idle_since, notified, deadline, batch_since = None, True, time.time() + 24 * 3600, _now()
        try:
            while not closed["v"] and time.time() < deadline:
                for row in (_queued(headless) if time.time() < deadline - 300 else []):
                    if not _claim(row["id"]):
                        continue
                    blank = [p for p in ctx.pages if not p.is_closed() and p.url == "about:blank"]
                    page = blank[0] if blank and not tabs else ctx.new_page()
                    state["page_run"][page] = row["id"]
                    tab = tabs[row["id"]] = _Tab(row["id"], page, row["job_id"], headless)
                    if notified:
                        batch_since = _now()
                    notified = False
                    _warm(row["job_id"])
                    try:
                        page.goto(row["url"], wait_until="domcontentloaded", timeout=40000)
                    except Exception as e:                           # noqa: BLE001
                        set_run(row["id"], status="failed", message=f"Could not open the page: {str(e).splitlines()[0]}")
                        _close(page)
                        tabs.pop(row["id"], None)
                    else:
                        if not headless and row.get("parent_id"):
                            _raise_tab(page)         # you asked to review this one: put it in front of you
                for tab in list(tabs.values()):
                    try:
                        if not _tick(tab, state, ctx):
                            tabs.pop(tab.id, None)
                    except Exception as e:                           # noqa: BLE001
                        logger.exception("run %s crashed", tab.id)
                        set_run(tab.id, status="failed", message=f"{type(e).__name__}: {e}")
                        _close(tab.page)
                        tabs.pop(tab.id, None)
                if not notified and headless and not _queued(headless) and not any(t.phase == "load" for t in tabs.values()):
                    _notify(batch_since)
                    notified = True
                if not tabs and not _queued(headless) and headless:
                    idle_since = idle_since or time.time()
                    if time.time() - idle_since > 15:
                        break
                else:
                    idle_since = None          # the review window stays until you close Chrome
                time.sleep(0.7)
        finally:
            for tid in list(tabs):
                cur = get_run(tid)
                if cur and cur["status"] in ACTIVE:
                    set_run(tid, status="closed", message="Chrome closed without submitting.")
            try:
                ctx.close()          # closes cleanly so a recorded video is finalised, not truncated
            except Exception:        # noqa: BLE001
                pass


# ------------------------------------------------------------------ launch (board server / morning batch)
def _display_env() -> Dict[str, str]:
    env = {}
    want = ("DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS")
    for k in want:
        if os.getenv(k):
            env[k] = os.environ[k]
    if "DISPLAY" not in env or "XAUTHORITY" not in env:
        try:
            out = subprocess.run(["systemctl", "--user", "show-environment"], capture_output=True, text=True, timeout=5).stdout
            for line in out.splitlines():
                k, _, v = line.partition("=")
                if k in want and k not in env:
                    env[k] = v
        except (OSError, subprocess.SubprocessError):
            pass
    env.setdefault("DISPLAY", ":0")
    return env


def ensure_runner(headless: bool = True):
    """Start the runner if it isn't running. Detached via systemd-run so that neither restarting the board nor the
    daily crawl service finishing closes the Chrome window you are reviewing in."""
    import shutil
    if runner_alive(headless):
        return
    os.makedirs(LOGS_DIR, exist_ok=True)
    log = os.path.join(LOGS_DIR, "autopilot.log")
    env = {**_display_env(), "SIEVE_API": _api_base(), "PYTHONUNBUFFERED": "1"}
    env.update({k: v for k, v in os.environ.items() if k.startswith("SIEVE_") and k != "SIEVE_API"})
    cmd = [sys.executable, "-m", "assist.autopilot", "--serve"] + ([] if headless else ["--visible"])
    if shutil.which("systemd-run") and not os.getenv("SIEVE_NO_SYSTEMD_RUN"):
        sd = ["systemd-run", "--user", "--collect", "--quiet", f"--unit=sieve-autopilot-{'bg' if headless else 'view'}-{int(time.time())}",
              f"--working-directory={ROOT}", "-p", f"StandardOutput=append:{log}", "-p", f"StandardError=append:{log}"]
        for k, v in env.items():
            sd += ["--setenv", f"{k}={v}"]
        if subprocess.run(sd + cmd, capture_output=True, text=True).returncode == 0:
            return
    with open(log, "a") as lf:
        subprocess.Popen(cmd, cwd=ROOT, env={**os.environ, **env}, stdout=lf, stderr=subprocess.STDOUT, start_new_session=True)


def _insert_run(conn, job_id, url, title, company, headless=False, record=False, parent_id=None) -> int:
    now = _now()
    msg = "Queued — filling in the background…" if headless else "Queued — opening in Chrome…"
    return conn.execute("INSERT INTO apply_runs (job_id, url, title, company, status, message, headless, record, parent_id, started_at, updated_at) "
                        "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                        (job_id, url, title, company, "queued", msg, int(headless), int(record), parent_id, now, now)).lastrowid


def start(job_id: Optional[str], url: str, title: str = "", company: str = "", headless: Optional[bool] = None,
          record: bool = False) -> Dict:
    from assist.apply_urls import support_level
    if headless is None:                  # one-page forms fill in the background; sign-in sites need you in a window
        headless = support_level(url) == "full"
    if not url_allowed(url):
        raise ValueError("Autopilot only runs on supported application sites (Greenhouse, Lever, Ashby, Workday, …).")
    active_runs()                          # reap dead runs first (this writes, so it cannot be inside the transaction below)
    marks = ",".join("?" * len(ACTIVE))
    with _conn() as conn:
        conn.execute("BEGIN IMMEDIATE")    # check + insert as one step: a double click must not create two runs
        dup = conn.execute(f"SELECT title, url FROM apply_runs WHERE status IN ({marks}) AND ((? IS NOT NULL AND job_id = ?) OR url = ?)",
                           (*ACTIVE, job_id, job_id, url)).fetchone()
        if dup:
            conn.rollback()
            raise RuntimeError(f"Autopilot already has “{dup['title'] or dup['url'][:50]}” open. Find it on the Today page.")
        rid = _insert_run(conn, job_id, url, title, company, headless, record)
        conn.commit()
    ensure_runner(headless)
    return get_run(rid)


def review(run_id: int) -> Dict:
    """Review button. A background (headless) fill is reopened in a visible Chrome window, filled again from your
    saved answers and cached drafts, and raised in front of you. A run already in a window is just brought forward."""
    marks = ",".join("?" * len(ACTIVE))
    with _conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        r = conn.execute("SELECT * FROM apply_runs WHERE id = ?", (run_id,)).fetchone()
        r = dict(r) if r else None
        if r and r["status"] == "cancelled":                       # a second click on the run we just replaced
            child = conn.execute(f"SELECT id FROM apply_runs WHERE parent_id = ? AND status IN ({marks}) ORDER BY id DESC", (run_id, *ACTIVE)).fetchone()
            if child:
                conn.rollback()
                return {"ok": request_focus(child["id"]), "mode": "focus", "run": get_run(child["id"])}
        if not r or r["status"] not in ACTIVE:
            conn.rollback()
            return {"ok": False, "error": "That application is no longer open. Press f on the job to start it again."}
        if not r["headless"]:
            conn.rollback()
            return {"ok": request_focus(run_id), "mode": "focus", "run": r}
        new_id = _insert_run(conn, r["job_id"], r["url"], r["title"], r["company"], headless=False, parent_id=run_id)
        conn.execute("UPDATE apply_runs SET status = 'cancelled', message = ?, updated_at = ? WHERE id = ?",
                     ("Reopened in a Chrome window for your review.", _now(), run_id))      # the background tab closes itself
        conn.commit()
    ensure_runner(False)
    return {"ok": True, "mode": "opened", "run": get_run(new_id)}


def request_focus(run_id: int) -> bool:
    """Ask the visible runner to bring this run's Chrome tab to the front. False if the tab is gone."""
    r = get_run(run_id)
    if not r or r["status"] not in ACTIVE or r["headless"] or not runner_alive(False):
        return False
    with _conn() as conn:
        conn.execute("UPDATE apply_runs SET focus = 1 WHERE id = ?", (run_id,))
        conn.commit()
    return True


def stop(run_id: int) -> bool:
    r = get_run(run_id)
    if not r or r["status"] not in ACTIVE:
        return False
    set_run(run_id, status="cancelled", message="Stopped.")     # the runner closes the tab on its next tick
    return True


# ------------------------------------------------------------------ the morning batch
def pick_batch(n: int) -> List[Dict]:
    """Best jobs not yet acted on, on sites Autopilot can do unattended (one-page forms, no account)."""
    from assist.insights import LIVE
    from assist.apply_urls import apply_url, support_level
    with _conn() as conn:
        rows = conn.execute(f"""
            SELECT j.id, j.company, j.title, j.url, j.score FROM jobs j LEFT JOIN company_crawls c ON c.company = j.company
            WHERE j.tier NOT IN ('REJECTED', 'STRETCH') AND j.status = 'new' AND {LIVE}
              AND j.id NOT IN (SELECT job_id FROM apply_runs WHERE job_id IS NOT NULL)
              AND NOT EXISTS (SELECT 1 FROM apply_runs r WHERE r.company = j.company AND lower(r.title) = lower(j.title))   -- same role re-posted
            ORDER BY j.score DESC""").fetchall()
    out, seen, per_co = [], set(), {}
    for r in rows:
        url = apply_url(r["company"], r["url"])
        key = (r["company"], r["title"].lower())
        if support_level(url) != "full" or key in seen or url in seen or per_co.get(r["company"], 0) >= 2:
            continue          # at most 2 per company: ten tabs of one employer is a bad morning
        seen.update((key, url))
        per_co[r["company"]] = per_co.get(r["company"], 0) + 1
        out.append({**dict(r), "apply_url": url})
        if len(out) >= n:
            break
    return out


def _ensure_server():
    import requests
    try:
        if requests.get(_api_base() + "/api/health", timeout=3).ok:
            return
    except requests.RequestException:
        pass
    subprocess.run(["systemctl", "--user", "start", "job-crawler-ui.service"], capture_output=True, timeout=20)
    for _ in range(20):
        try:
            if requests.get(_api_base() + "/api/health", timeout=2).ok:
                return
        except requests.RequestException:
            time.sleep(1)


def enqueue_batch(n: int, headless: bool = True) -> List[Dict]:
    """Queue the top n jobs; they become tabs in one Chrome. Queued jobs move from Inbox to Saved."""
    from db.storage import JobStorage
    _ensure_server()
    picks = pick_batch(n)
    storage = JobStorage()
    with _conn() as conn:
        for j in picks:
            j["run_id"] = _insert_run(conn, j["id"], j["apply_url"], j["title"], j["company"], headless)
        conn.commit()
    for j in picks:
        storage.set_status_exact(j["id"], "pending")
    if picks:
        ensure_runner(headless)
    return picks


def morning_batch(n: Optional[int] = None, force: bool = False) -> Dict:
    from assist import prefs as P
    n = P.get_prefs()["autopilot_batch"] if n is None else n
    today = datetime.now().strftime("%Y-%m-%d")
    if n <= 0:
        return {"skipped": "off (Preferences → Autopilot batch = 0)"}
    if not force and P.get_state("autopilot_batch_day") == today:
        return {"skipped": "already queued today"}
    picks = enqueue_batch(n)
    if picks:
        P.set_state("autopilot_batch_day", today)
    return {"queued": [(j["company"], j["title"], j["score"]) for j in picks]}


if __name__ == "__main__":
    import argparse
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    ap = argparse.ArgumentParser()
    ap.add_argument("--serve", action="store_true")
    ap.add_argument("--visible", action="store_true", help="the review window (headed) instead of the background filler")
    serve(headless=not ap.parse_args().visible)
