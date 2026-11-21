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
    try:
        conn.execute("ALTER TABLE apply_runs ADD COLUMN focus INTEGER DEFAULT 0")
    except sqlite3.OperationalError:
        pass                                      # already there
    return conn


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def set_run(run_id: int, **fields):
    fields["updated_at"] = _now()
    cols = ", ".join(f"{k} = ?" for k in fields)
    with _conn() as conn:
        conn.execute(f"UPDATE apply_runs SET {cols} WHERE id = ?", (*fields.values(), run_id))
        conn.commit()


def get_run(run_id: int) -> Optional[Dict]:
    with _conn() as conn:
        row = conn.execute("SELECT * FROM apply_runs WHERE id = ?", (run_id,)).fetchone()
    return dict(row) if row else None


def _alive(pid) -> bool:
    try:
        os.kill(int(pid), 0)
        return True
    except (TypeError, ValueError, ProcessLookupError):
        return False
    except PermissionError:
        return True


def _runner_lock_path() -> str:
    os.makedirs(DATA_DIR, exist_ok=True)
    return os.path.join(DATA_DIR, "runner.lock")


def runner_alive() -> bool:
    """The runner holds an exclusive flock for its whole life; if we can take it, nobody is running."""
    fd = os.open(_runner_lock_path(), os.O_CREAT | os.O_RDWR)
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
    alive = runner_alive()
    out = []
    for r in rows:
        age = (datetime.now() - datetime.fromisoformat(r["updated_at"])).total_seconds()
        if not alive and r["status"] not in ("queued", "starting"):
            # The runner died without saying so (Chrome killed, crash): don't leave ghosts that block the board.
            set_run(r["id"], status="failed", message="Autopilot stopped unexpectedly (Chrome closed or the process was killed).")
            continue
        if not alive and r["status"] in ("queued", "starting") and age > 90:
            set_run(r["id"], status="failed", message="Autopilot never started; see logs/autopilot.log.")
            continue
        out.append(r)
    if not alive and any(r["status"] in ("queued", "starting") for r in out):
        ensure_runner()          # e.g. the runner crashed with work still queued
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
            # The same question on the other tabs ("Nationality", "Privacy notice") gets the same answer.
            qn = prof.normalize_question(row["label"])
            for o in conn.execute("SELECT * FROM apply_questions WHERE state = 'pending' AND id != ?", (qid,)).fetchall():
                opts = json.loads(o["options"] or "[]")
                if prof.normalize_question(o["label"]) == qn and (not opts or answer in opts):
                    conn.execute("UPDATE apply_questions SET answer = ?, state = 'answered' WHERE id = ?", (answer, o["id"]))
        conn.commit()
    return True


# ------------------------------------------------------------------ what Autopilot may touch
def _userscript_hosts() -> List[str]:
    """The sites the userscript declares with @match: Autopilot honours the same list, nothing broader."""
    out = []
    for m in re.finditer(r"^// @match\s+(\S+)", open(USERSCRIPT).read(), re.M):
        pat = m.group(1)
        if "127.0.0.1" in pat:
            continue
        out.append("^" + re.escape(pat).replace(r"\*", ".*") + "$")
    return out


def url_allowed(url: str) -> bool:
    if (urlparse(url).hostname or "") in LOCAL_HOSTS:
        return True
    return any(re.match(p, url) for p in _userscript_hosts())


GM_PATHS = ("/api/autofill", "/api/draft", "/api/resume.pdf", "/api/submitted", "/api/hello")


# JS injected before the userscript. GM_xmlhttpRequest is bridged to Python (so no browser CORS / private-network
# rules apply, and only GM_PATHS reach the board).
SHIM_JS = r"""
window.GM_xmlhttpRequest = (o) => {
  const u = new URL(o.url);
  window[__BINDING__]({ method: o.method, path: u.pathname + u.search, data: o.data || null, responseType: o.responseType || "json" })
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
  document.addEventListener("click", (e) => {
    if (e.isTrusted) return;
    const b = e.target.closest && e.target.closest('button, input[type="submit"], [role="button"]');
    if (b && (b.matches('input[type="submit"]') || SUBMITISH.test(text(b)))) {
      e.preventDefault(); e.stopImmediatePropagation(); console.warn("[sieve-guard] blocked a synthetic click on", text(b));
    }
  }, true);
  document.addEventListener("submit", (e) => {
    if (!e.isTrusted || Date.now() - humanAt > 90000) { e.preventDefault(); e.stopImmediatePropagation(); console.warn("[sieve-guard] blocked a form submit nobody clicked"); }
  }, true);
})();
"""


def build_init_script(binding: str, extra_hosts: List[str]) -> str:
    allow = _userscript_hosts() + [f"^https?://{re.escape(h)}[:/]" for h in extra_hosts]
    shim = SHIM_JS.replace("__BINDING__", json.dumps(binding))
    guard = GUARD_JS.replace("__SUBMIT__", json.dumps(SUBMIT_TEXT))
    userscript = open(USERSCRIPT).read()
    return f"""(function () {{
  if (window.top !== window) return;
  const OK = {json.dumps(allow)};
  if (!OK.some((r) => new RegExp(r).test(location.href))) return;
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
        page_url = source["page"].url if source.get("page") else ""
        if not url_allowed(page_url) or not any(path.split("?")[0] == p for p in GM_PATHS):
            logger.warning("blocked gm call %s from %s", path, page_url[:80])
            return {"status": 403, "json": {"error": "not allowed"}}
        if path.startswith("/api/submitted") and source.get("page") in state["page_run"]:
            state["submitted"].add(state["page_run"][source["page"]])
        try:
            data = json.loads(args["data"]) if args.get("data") else None
            resp = requests.request(args.get("method") or "GET", _api_base() + path, json=data, timeout=90,
                                    headers={"X-Sieve": "1"})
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

    def __init__(self, run_id: int, page, job_id: Optional[str]):
        self.id, self.page, self.job_id = run_id, page, job_id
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
    set_run(run_id, status="ready",
            message=("Ready for your review — " + (f"{todo} item{'s' if todo != 1 else ''} still need{'s' if todo == 1 else ''} you. " if todo else "")
                     + "Check the tab in Chrome, then click Submit yourself."))
    tab.phase = "ready"


def _fill_page(tab: _Tab):
    page, run_id = tab.page, tab.id
    tab.n = len(tab.pages_done) + 1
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
    tab.phase, tab.url0 = "asking", page.url


def _apply_answers(tab: _Tab):
    """Non-blocking: type in whatever you have answered so far; finish the page when nothing is pending."""
    from playwright.sync_api import Error as PWError
    page = tab.page
    with _conn() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM apply_questions WHERE run_id = ? AND page = ?", (tab.id, tab.n))]
    for q in [q for q in rows if q["state"] == "answered"]:
        ok = False
        try:
            ok = page.evaluate("([i, v]) => window.__sieve.fillOne(i, v)", [q["idx"], q["answer"]])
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
        if time.time() - tab.done_at > 8:
            if len([p for p in ctx.pages if not p.is_closed()]) > 1:          # keep the last tab: closing it quits Chrome
                _close(page)
            return False
        return True
    try:
        if tab.phase == "asking":
            _apply_answers(tab)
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
        _fill_page(tab)
    except PWError:
        if page.is_closed():
            set_run(rid, status="closed", message="Tab closed without submitting.")
            return False                  # navigation in flight otherwise: the next tick sees the new page
    return True


def _queued() -> List[Dict]:
    with _conn() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM apply_runs WHERE status = 'queued' ORDER BY id")]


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


def _notify(tabs: Dict[int, "_Tab"]):
    import shutil
    asking = sum(1 for t in tabs.values() if t.phase == "asking")
    ready = sum(1 for t in tabs.values() if t.phase == "ready")
    if shutil.which("notify-send") and (asking or ready):
        subprocess.run(["notify-send", "-a", "Sieve", "Autopilot is done filling",
                        f"{ready} ready to review" + (f", {asking} need your answers" if asking else "") + ". Open the Sieve board → Autopilot."],
                       timeout=10, check=False)


def serve():
    """The runner: one Chrome, one tab per run, until you close Chrome or everything is finished."""
    from playwright.sync_api import sync_playwright
    lock = os.open(_runner_lock_path(), os.O_CREAT | os.O_RDWR)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return                                  # another runner is alive and will pick the queued runs up
    os.makedirs(DATA_DIR, exist_ok=True)
    os.makedirs(PROFILE_DIR, exist_ok=True)
    first = None
    for _ in range(40):
        q = _queued()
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
        kw = dict(channel="chrome", headless=bool(first["headless"]), ignore_default_args=["--enable-automation"],
                  args=["--disable-blink-features=AutomationControlled",
                        # Many tabs are filled while hidden; stop Chrome from throttling their timers.
                        "--disable-background-timer-throttling", "--disable-renderer-backgrounding",
                        "--disable-backgrounding-occluded-windows"])
        if os.getenv("SIEVE_CDP_PORT"):      # tests only: lets a harness click Submit like a human would
            kw["args"].append(f"--remote-debugging-port={os.environ['SIEVE_CDP_PORT']}")
        if first["headless"]:
            kw["viewport"] = {"width": 1366, "height": 1000}
        else:
            kw["no_viewport"] = True
        if first["record"]:
            kw["record_video_dir"] = os.path.join(DATA_DIR, f"run_{first['id']}_video")
            kw["record_video_size"] = {"width": 1280, "height": 800}
        ctx = pw.chromium.launch_persistent_context(PROFILE_DIR, **kw)
        ctx.on("close", lambda *_: closed.update(v=True))
        ctx.expose_binding(binding, _make_gm(state))
        ctx.add_init_script(build_init_script(binding, list(LOCAL_HOSTS)))
        idle_since, notified, deadline = None, True, time.time() + 24 * 3600
        try:
            while not closed["v"] and time.time() < deadline:
                for row in _queued():
                    if not _claim(row["id"]):
                        continue
                    blank = [p for p in ctx.pages if not p.is_closed() and p.url == "about:blank"]
                    page = blank[0] if blank and not tabs else ctx.new_page()
                    state["page_run"][page] = row["id"]
                    tab = tabs[row["id"]] = _Tab(row["id"], page, row["job_id"])
                    notified = False
                    _warm(row["job_id"])
                    try:
                        page.goto(row["url"], wait_until="domcontentloaded", timeout=40000)
                    except Exception as e:                           # noqa: BLE001
                        set_run(row["id"], status="failed", message=f"Could not open the page: {str(e).splitlines()[0]}")
                        _close(page)
                        tabs.pop(row["id"], None)
                for tab in list(tabs.values()):
                    try:
                        if not _tick(tab, state, ctx):
                            tabs.pop(tab.id, None)
                    except Exception as e:                           # noqa: BLE001
                        logger.exception("run %s crashed", tab.id)
                        set_run(tab.id, status="failed", message=f"{type(e).__name__}: {e}")
                        _close(tab.page)
                        tabs.pop(tab.id, None)
                if tabs and not notified and not _queued() and all(t.phase in ("asking", "ready") or t.done_at for t in tabs.values()):
                    _notify(tabs)
                    notified = True
                if not tabs and not _queued():
                    idle_since = idle_since or time.time()
                    if time.time() - idle_since > 15:
                        break
                else:
                    idle_since = None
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


def ensure_runner():
    """Start the runner if it isn't running. Detached via systemd-run so that neither restarting the board nor the
    daily crawl service finishing closes the Chrome window you are reviewing in."""
    import shutil
    if runner_alive():
        return
    os.makedirs(LOGS_DIR, exist_ok=True)
    log = os.path.join(LOGS_DIR, "autopilot.log")
    env = {**_display_env(), "SIEVE_API": _api_base(), "PYTHONUNBUFFERED": "1"}
    env.update({k: v for k, v in os.environ.items() if k.startswith("SIEVE_") and k != "SIEVE_API"})
    cmd = [sys.executable, "-m", "assist.autopilot", "--serve"]
    if shutil.which("systemd-run") and not os.getenv("SIEVE_NO_SYSTEMD_RUN"):
        sd = ["systemd-run", "--user", "--collect", "--quiet", f"--unit=sieve-autopilot-{int(time.time())}",
              f"--working-directory={ROOT}", "-p", f"StandardOutput=append:{log}", "-p", f"StandardError=append:{log}"]
        for k, v in env.items():
            sd += ["--setenv", f"{k}={v}"]
        if subprocess.run(sd + cmd, capture_output=True, text=True).returncode == 0:
            return
    subprocess.Popen(cmd, cwd=ROOT, env={**os.environ, **env}, stdout=open(log, "a"), stderr=subprocess.STDOUT, start_new_session=True)


def _insert_run(conn, job_id, url, title, company, headless=False, record=False) -> int:
    now = _now()
    return conn.execute("INSERT INTO apply_runs (job_id, url, title, company, status, message, headless, record, started_at, updated_at) "
                        "VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (job_id, url, title, company, "queued", "Queued — opening in Chrome…", int(headless), int(record), now, now)).lastrowid


def start(job_id: Optional[str], url: str, title: str = "", company: str = "", headless: bool = False,
          record: bool = False) -> Dict:
    if not url_allowed(url):
        raise ValueError("Autopilot only runs on supported application sites (Greenhouse, Lever, Ashby, Workday, …).")
    for r in active_runs():
        if (job_id and r["job_id"] == job_id) or r["url"] == url:
            raise RuntimeError(f"Autopilot already has “{r['title'] or r['url'][:50]}” open. Find it on the Autopilot tab.")
    with _conn() as conn:
        rid = _insert_run(conn, job_id, url, title, company, headless, record)
        conn.commit()
    ensure_runner()
    return get_run(rid)


def request_focus(run_id: int) -> bool:
    """Ask the runner to bring this run's Chrome tab to the front. False if the tab is gone."""
    r = get_run(run_id)
    if not r or r["status"] not in ACTIVE or not runner_alive():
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


def enqueue_batch(n: int, headless: bool = False) -> List[Dict]:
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
        ensure_runner()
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
    ap.parse_args()
    serve()
