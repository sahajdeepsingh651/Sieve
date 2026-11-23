"""
End-to-end check of Autopilot against a local application form (no real company involved).

    .venv/bin/python tests/e2e_autopilot.py

Starts a throwaway board server (own DB, own port, own Chrome profile), runs Autopilot headless on
tests/fixtures/apply_form.html and asserts: questions get asked, answers land in the form, nothing is
submitted by Autopilot, a synthetic submit is blocked, a human-style click is not, the submission is
detected, and a second run does not re-ask what you already answered.
"""
import os
import sys
import json
import time
import shutil
import tempfile
import subprocess
import threading
import functools
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable
PORT, FIX_PORT, CDP = 5059, 5071, 9333
API = f"http://127.0.0.1:{PORT}"
H = {"X-Sieve": "1"}
tmp = tempfile.mkdtemp(prefix="sieve-e2e-")
env = {**os.environ, "SIEVE_FORCE_HEADLESS": "1", "SIEVE_DB": os.path.join(tmp, "jobs.db"), "SIEVE_PORT": str(PORT),
       "SIEVE_CHROME_PROFILE": os.path.join(tmp, "chrome"), "SIEVE_DATA_DIR": os.path.join(tmp, "data"), "SIEVE_CDP_PORT": str(CDP), "SIEVE_NO_SYSTEMD_RUN": "1"}
fails = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail and not cond else ""))
    if not cond:
        fails.append(name)


def api(path, body=None):
    r = requests.post(API + path, json=body, headers=H, timeout=30) if body is not None else requests.get(API + path, timeout=30)
    return r.status_code, r.json()


def runs():
    return api("/api/autopilot")[1]["runs"]


def wait_status(rid, want, timeout=120):
    t0 = time.time()
    while time.time() - t0 < timeout:
        r = next(x for x in runs() if x["id"] == rid)
        if r["status"] in want:
            return r
        if r["status"] in ("failed", "cancelled") and r["status"] not in want:
            return r
        time.sleep(1)
    return next(x for x in runs() if x["id"] == rid)


def trusted_page():
    from playwright.sync_api import sync_playwright
    pw = sync_playwright().start()
    browser = pw.chromium.connect_over_cdp(f"http://127.0.0.1:{CDP}")
    page = browser.contexts[0].pages[-1]
    return pw, page


def main():
    fix = ThreadingHTTPServer(("127.0.0.1", FIX_PORT), functools.partial(SimpleHTTPRequestHandler, directory=os.path.join(ROOT, "tests", "fixtures")))
    fix.RequestHandlerClass.log_message = lambda *a: None
    threading.Thread(target=fix.serve_forever, daemon=True).start()
    srv = subprocess.Popen([PY, os.path.join(ROOT, "server.py")], cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(40):
            try:
                if requests.get(API + "/api/health", timeout=1).status_code == 200:
                    break
            except requests.RequestException:
                time.sleep(0.5)
        url = f"http://127.0.0.1:{FIX_PORT}/apply_form.html"
        # a made-up profile: the throwaway DB starts empty and the code holds no personal details
        api("/api/profile", {"values": {"first_name": "Test", "last_name": "Candidate", "email": "test.candidate@example.com",
                                        "phone": "+91 90000 00000", "linkedin": "https://www.linkedin.com/in/test-candidate", "github": "https://github.com/test-candidate", "location": "Pune, Maharashtra, India", "university": "Example University",
                                        "degree": "Bachelor of Technology", "years_experience": "1.5", "needs_sponsorship": "No",
                                        "work_auth_india": "Yes", "willing_to_relocate": "Yes"}})

        # refuses sites it has no business on
        code, body = api("/api/autopilot/start", {"url": "https://www.linkedin.com/jobs/view/1"})
        check("refuses unsupported site (LinkedIn)", code == 400, body)

        # ---- run 1
        code, body = api("/api/autopilot/start", {"url": url, "headless": True})
        check("start accepted", code == 202, body)
        rid = body["run"]["id"]
        code2, body2 = api("/api/autopilot/start", {"url": url, "headless": True})
        check("second concurrent run refused", code2 == 409, body2)

        r = wait_status(rid, ("needs_input",))
        check("reaches needs_input", r["status"] == "needs_input", r["message"])
        labels = sorted(q["label"].lower() for q in r["questions"])
        check("asks the database question", any("favourite database" in l for l in labels), labels)
        check("asks the Rust question with options", any("rust" in q["label"].lower() and q["options"] == ["Yes", "No"] for q in r["questions"]), r["questions"])
        check("narrative 'visa/travel' question is asked, not guessed from the sponsorship rule", any("willing and able" in l for l in labels), labels)
        check("'high school' question is asked, not filled with the university", any("mathematics" in l for l in labels), labels)
        check("does NOT ask about gender / consent / resume / known fields",
              not any(k in l for l in labels for k in ("gender", "privacy", "resume", "first name", "email", "authorized")), labels)
        for q in r["questions"]:
            ans = "PostgreSQL" if "database" in q["label"].lower() else "Strong" if "mathematics" in q["label"].lower() else "No"
            api("/api/autopilot/answer", {"id": q["id"], "answer": ans})

        r = wait_status(rid, ("ready",))
        check("reaches ready", r["status"] == "ready", r["message"])
        fields = {f["label"].lower(): f for f in r["report"]["pages"][0]["fields"]}
        get = lambda k: next(v for l, v in fields.items() if k in l)
        check("first name from profile", get("first name")["value"] == "Test" and get("first name")["src"] == "profile", get("first name"))
        check("email from profile", "@" in get("email")["value"])
        check("auth select = Yes", get("authorized")["value"] == "Yes", get("authorized"))
        check("resume attached", ".pdf" in get("resume")["value"].lower(), get("resume"))
        check("db answer typed in", get("favourite database")["value"] == "PostgreSQL", get("favourite database"))
        check("travel answered by user not profile", get("willing and able")["src"] == "you answered", get("willing and able"))
        check("rust radio answered No", get("rust")["value"] == "No", get("rust"))
        check("gender left blank", get("gender")["value"] == "" and get("gender")["state"] == "eeo", get("gender"))
        check("consent left for the human", get("privacy")["value"] == "", get("privacy"))
        st, _ = requests.get(API + f"/api/autopilot/shot?run={rid}&page=1"), 0
        check("screenshot served", st.status_code == 200 and st.headers["Content-Type"] == "image/png")

        # reviewing reopens it in a window (in tests: a second Chrome that we can drive over CDP like a human)
        code, body = api("/api/autopilot/focus", {"run": rid})
        check("review opens the filled form in a window", code == 200 and body.get("mode") == "opened", body)
        vid = body["run"]["id"]
        rv = wait_status(vid, ("ready", "needs_input"))
        check("visible run is ready", rv["status"] == "ready", (rv["status"], rv["message"]))
        pw, page = trusted_page()
        check("page scripts cannot reach the local-API bridge",
              not page.evaluate("typeof window.GM_xmlhttpRequest !== 'undefined' || Object.keys(window).some((k) => k.startsWith('__sg_'))"))
        check("autopilot did not submit", page.evaluate("window.realSubmits") == 0)
        page.evaluate("document.getElementById('consent').checked = true")      # the human ticks consent
        page.evaluate("document.getElementById('submit').click()")               # synthetic click: must be blocked
        page.evaluate("document.getElementById('app').requestSubmit()")          # synthetic submit: must be blocked
        page.evaluate("HTMLFormElement.prototype.submit.call(document.getElementById('app'))")   # form.submit() (fires no event): must be blocked
        time.sleep(0.5)
        check("synthetic click / requestSubmit / form.submit() blocked by guard", page.evaluate("window.realSubmits") == 0)
        page.click("#submit")                                                    # trusted click = the human
        time.sleep(0.5)
        check("human click goes through", page.evaluate("window.realSubmits") == 1)
        pw.stop()
        r = wait_status(vid, ("submitted",), 30)
        check("submission detected", r["status"] == "submitted", r["message"])

        learned = api("/api/answers")[1]["answers"]
        check("answers saved for next time", any("favourite database" in a["question"].lower() and a["answer"] == "PostgreSQL" for a in learned), learned)

        # ---- a submit the site rejects (consent unticked) must not be recorded as submitted
        code, body = api("/api/autopilot/start", {"url": url + "?strict=1", "headless": True})
        sid = body["run"]["id"]
        wait_status(sid, ("ready", "needs_input"))
        code, body = api("/api/autopilot/focus", {"run": sid})
        vid2 = body["run"]["id"]
        wait_status(vid2, ("ready", "needs_input"))
        pw, page = trusted_page()
        page.click("#submit")
        time.sleep(7)
        st = next(x for x in runs() if x["id"] == vid2)["status"]
        check("a submit the site rejects is not recorded as submitted", st == "ready", st)
        page.check("#consent")
        page.click("#submit")
        pw.stop()
        r = wait_status(vid2, ("submitted",), 30)
        check("an accepted submit is recorded", r["status"] == "submitted", r["message"])

        # ---- run 2: nothing to ask any more
        code, body = api("/api/autopilot/start", {"url": url, "headless": True})
        check("second run starts after first ends", code == 202, body)
        r2 = wait_status(body["run"]["id"], ("ready", "needs_input"))
        check("second run: no repeat questions", r2["status"] == "ready" and not r2["questions"], (r2["status"], r2["message"], [q["label"] for q in r2["questions"]]))
        api("/api/autopilot/stop", {"run": r2["id"]})
        time.sleep(3)

        # ---- several jobs at once: one Chrome, one tab each, an answer given once is reused on the other tabs
        ids = []
        for k in (1, 2, 3):
            code, body = api("/api/autopilot/start", {"url": url + f"?tab={k}", "headless": True})
            check(f"tab {k} queued", code == 202, body)
            ids.append(body["run"]["id"])
        # a different run for the same page can't be double-queued
        code, body = api("/api/autopilot/start", {"url": url + "?tab=2", "headless": True})
        check("duplicate of an open run refused", code == 409, body)
        # the db/rust answers were learned in run 1, so remove them to force questions on every tab
        for a in api("/api/answers")[1]["answers"]:
            api("/api/answers/delete", {"qnorm": a["qnorm"]})
        deadline = time.time() + 240
        while time.time() < deadline:
            rs = {x["id"]: x for x in runs() if x["id"] in ids}
            if all(r["status"] in ("needs_input", "ready") for r in rs.values()):
                break
            time.sleep(2)
        check("all three tabs reach needs_input/ready", all(r["status"] in ("needs_input", "ready") for r in rs.values()), {i: r["status"] for i, r in rs.items()})
        asked = [r for r in rs.values() if r["status"] == "needs_input"]
        check("every tab asked the database question", len(asked) == 3, {i: r["status"] for i, r in rs.items()})
        first = asked[0]
        for q in first["questions"]:
            ans = "PostgreSQL" if "database" in q["label"].lower() else "Strong" if "mathematics" in q["label"].lower() else "No"
            api("/api/autopilot/answer", {"id": q["id"], "answer": ans})
        for _ in range(120):
            rs = {x["id"]: x for x in runs() if x["id"] in ids}
            if all(r["status"] == "ready" for r in rs.values()):
                break
            time.sleep(2)
        check("answering once resolves the same questions on the other tabs", all(r["status"] == "ready" for r in rs.values()), {i: r["status"] for i, r in rs.items()})
        check("one runner (one Chrome) served all three", len({r["pid"] for r in rs.values()}) == 1, {i: r["pid"] for i, r in rs.items()})
        code, body = api("/api/autopilot/focus", {"run": ids[0]})
        check("review reopens a background fill in a window", code == 200 and body.get("mode") == "opened" and body["run"]["headless"] == 0 and body["run"]["parent_id"] == ids[0], body)
        new = body["run"]["id"]
        r2 = wait_status(new, ("ready", "needs_input"))
        check("review run fills again from saved answers and is ready", r2["status"] == "ready", (r2["status"], r2["message"]))
        check("background run was closed", next(x for x in runs() if x["id"] == ids[0])["status"] == "cancelled")
        code, body = api("/api/autopilot/focus", {"run": new})
        check("pressing review again just brings the window forward", code == 200 and body.get("mode") == "focus", body)
        for _ in range(30):
            if not next(x for x in runs() if x["id"] == new).get("focus"):
                break
            time.sleep(0.5)
        check("window runner picked the focus request up", not next(x for x in runs() if x["id"] == new).get("focus"))
        ids.append(new)
        for i in ids:
            api("/api/autopilot/stop", {"run": i})
        time.sleep(4)
        code, body = api("/api/autopilot/focus", {"run": ids[0]})
        check("focus on a stopped run is refused", code == 409, body)
    finally:
        # the runner is detached from the server; stop only the ones started by this test (marked by our temp data dir)
        for pid in filter(str.isdigit, os.listdir("/proc")):
            try:
                if f"SIEVE_DATA_DIR={tmp}".encode() in open(f"/proc/{pid}/environ", "rb").read() and int(pid) != os.getpid():
                    os.kill(int(pid), 15)
            except OSError:
                pass
        time.sleep(2)
        srv.terminate()
        fix.shutdown()
        shutil.rmtree(tmp, ignore_errors=True)
    print("\n%d failed" % len(fails) if fails else "\nall passed")
    sys.exit(1 if fails else 0)


main()
