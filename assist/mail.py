"""
Reads your Gmail (over IMAP with a Google *app password*) and picks out mail from companies you applied
to: application received, assessment, interview, rejection, offer. Each one is matched to the job on the board.

Nothing is sent anywhere: mail is fetched from Gmail to this machine and classified with plain keyword rules here
(no LLM). The app password lives in ~/.config/sieve/gmail.json (chmod 600), never in the repo or the database.

  python -m assist.mail check      fetch new mail now and print what matched
"""
import os
import re
import json
import html
import email
import imaplib
import sqlite3
import logging
import subprocess
import threading
from datetime import datetime, timedelta
from email.header import decode_header, make_header
from email.utils import parseaddr, parsedate_to_datetime
from typing import Dict, List, Optional

from config import DB_PATH

logger = logging.getLogger(__name__)

CRED_FILE = os.path.expanduser(os.getenv("SIEVE_GMAIL_CRED", "~/.config/sieve/gmail.json"))
FIRST_SYNC_DAYS = 30
# Applicant-tracking systems send on the employer's behalf; mail from these is about an application.
ATS_SENDERS = ("greenhouse.io", "greenhouse-mail.io", "lever.co", "hire.lever.co", "ashbyhq.com", "myworkday.com",
               "workday.com", "smartrecruiters.com", "keka.com", "darwinbox.in", "darwinbox.com", "workablemail.com",
               "workable.com", "icims.com", "successfactors.com", "taleo.net", "jobvite.com", "recruitee.com",
               "teamtailor.com", "freshteam.com", "zohorecruit.com", "zohorecruit.in", "eightfold.ai", "oraclecloud.com",
               "amazon.jobs", "hackerrank.com", "hackerearth.com", "codesignal.com", "codility.com", "calendly.com",
               "goodtime.io", "ycombinator.com", "workatastartup.com", "wellfound.com")
KINDS = [   # first match wins: a rejection that mentions "interview" is still a rejection
    ("offer", r"\boffer letter\b|pleased to (extend|offer)|extend (you )?an offer|offer of employment"),
    ("rejection", r"unfortunately|not (be )?moving forward|decided (not )?to (move|proceed) (forward )?with other|not been selected|"
                  r"were not selected|other candidates|position has (now )?been filled|will not be (progressing|proceeding)|"
                  r"regret to inform|decided not to proceed|no longer (being )?considered|pursue other candidates"),
    ("assessment", r"\bassessment\b|assignment|coding (challenge|test|round)|hackerrank|codesignal|take[- ]home|codility|hackerearth|online test"),
    ("interview", r"\binterview|schedule (a|your) (call|chat|conversation|time)|next (round|step)s? |your availability|calendly|"
                  r"goodtime|book a time|phone screen|recruiter (call|screen)|speak with you"),
    ("received", r"thank(s| you) for (applying|your application|your interest)|application (has been |was )?received|"
                 r"(we('ve| have)|have) received your application|successfully (submitted|applied)"),
]
IMPORTANT = ("offer", "interview", "assessment")


# ------------------------------------------------------------------ credentials
def configured() -> bool:
    return os.path.exists(CRED_FILE)


def _creds() -> Dict[str, str]:
    with open(CRED_FILE) as f:
        return json.load(f)


def account() -> Optional[str]:
    try:
        return _creds().get("user")
    except (OSError, ValueError):
        return None


def connect_account(user: str, app_password: str) -> None:
    """Test the login, then save it (owner-only file). Raises ValueError with a readable reason on failure."""
    user, pw = (user or "").strip(), re.sub(r"\s+", "", app_password or "")
    if not user or not pw:
        raise ValueError("Enter your Gmail address and an app password.")
    try:
        m = imaplib.IMAP4_SSL("imap.gmail.com", timeout=20)
        m.login(user, pw)
        m.logout()
    except imaplib.IMAP4.error as e:
        raise ValueError(f"Gmail refused the login ({e}). Use an app password, not your normal password.")
    except OSError as e:
        raise ValueError(f"Could not reach Gmail: {e}")
    os.makedirs(os.path.dirname(CRED_FILE), mode=0o700, exist_ok=True)
    fd = os.open(CRED_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    os.fchmod(fd, 0o600)                                   # an existing file keeps its old permissions otherwise
    with os.fdopen(fd, "w") as f:
        json.dump({"user": user, "app_password": pw}, f)


def disconnect() -> None:
    if configured():
        os.remove(CRED_FILE)


# ------------------------------------------------------------------ storage
def _conn():
    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("""CREATE TABLE IF NOT EXISTS mail_events (
        id INTEGER PRIMARY KEY AUTOINCREMENT, msgid TEXT UNIQUE, uid INTEGER, job_id TEXT, company TEXT, kind TEXT,
        subject TEXT, sender TEXT, received_at TEXT, snippet TEXT, seen INTEGER DEFAULT 0, created_at TEXT)""")
    try:
        conn.execute("ALTER TABLE mail_events ADD COLUMN validity TEXT")      # the mailbox's UIDVALIDITY when the uid was read
    except sqlite3.OperationalError:
        pass
    conn.execute("CREATE TABLE IF NOT EXISTS mail_state (key TEXT PRIMARY KEY, value TEXT)")
    return conn


def _state(conn, key, default=None):
    r = conn.execute("SELECT value FROM mail_state WHERE key = ?", (key,)).fetchone()
    return r["value"] if r else default


def _set_state(conn, key, value):
    conn.execute("INSERT INTO mail_state (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, str(value)))


def list_events(limit: int = 100) -> List[Dict]:
    with _conn() as conn:
        rows = conn.execute("SELECT e.*, j.title, j.status AS job_status FROM mail_events e LEFT JOIN jobs j ON j.id = e.job_id "
                            "ORDER BY e.received_at DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def mark_seen() -> int:
    """You looked at these on the Mail page: mark them seen here, and read + labelled "Sieve" in Gmail, so anything
    still unread in Gmail is something the board did not show you. Only these job emails are touched."""
    with _conn() as conn:
        rows = [(r["uid"], r["validity"]) for r in conn.execute("SELECT uid, validity FROM mail_events WHERE seen = 0 AND uid IS NOT NULL")]
        conn.execute("UPDATE mail_events SET seen = 1 WHERE seen = 0")
        conn.commit()
    if rows and configured():
        mark_read_in_gmail(rows)
    return len(rows)


def mark_read_in_gmail(rows: List) -> bool:
    """rows: (uid, uidvalidity-when-read). A uid is only touched while the mailbox still has that UIDVALIDITY:
    after Gmail renumbers it, the same number can be someone else's mail."""
    m = None
    try:
        cred = _creds()
        m = imaplib.IMAP4_SSL("imap.gmail.com", timeout=30)
        m.login(cred["user"], cred["app_password"])
        m.select("INBOX")
        cur = m.response("UIDVALIDITY")[1][0]
        cur = cur.decode() if isinstance(cur, bytes) else str(cur)
        uids = [u for u, v in rows if v == cur]
        if len(uids) != len(rows):
            logger.warning("UIDVALIDITY changed: skipped %d message(s)", len(rows) - len(uids))
        if not uids:
            return False
        ids = ",".join(str(u) for u in uids)
        m.uid("STORE", ids, "+FLAGS", "(\\Seen)")
        m.uid("STORE", ids, "+X-GM-LABELS", "(Sieve)")
        return True
    except (imaplib.IMAP4.error, OSError, ValueError) as e:
        logger.warning("could not mark mail read in Gmail: %s", e)
        return False
    finally:
        if m is not None:
            try:
                m.logout()
            except Exception:                                        # noqa: BLE001
                pass


def status() -> Dict:
    with _conn() as conn:
        unseen = conn.execute("SELECT count(*) FROM mail_events WHERE seen = 0 AND kind != 'received'").fetchone()[0]
        last = _state(conn, "last_check")
        err = _state(conn, "last_error")
    return {"configured": configured(), "account": account(), "unseen": unseen, "last_check": last, "last_error": err or None}


# ------------------------------------------------------------------ parsing / matching
def _dec(v) -> str:
    try:
        return str(make_header(decode_header(v or "")))
    except Exception:                                                # noqa: BLE001
        return v or ""


def _body(msg) -> str:
    plain, htm = "", ""
    for part in msg.walk() if msg.is_multipart() else [msg]:
        ct = part.get_content_type()
        if part.get_content_maintype() == "multipart" or part.get("Content-Disposition", "").startswith("attachment"):
            continue
        try:
            text = part.get_payload(decode=True).decode(part.get_content_charset() or "utf-8", "replace")
        except Exception:                                            # noqa: BLE001
            continue
        if ct == "text/plain" and not plain:
            plain = text
        elif ct == "text/html" and not htm:
            htm = text
    if not plain and htm:
        plain = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", htm, flags=re.S | re.I)
        plain = html.unescape(re.sub(r"<[^>]+>", " ", plain))
    return re.sub(r"\s+", " ", plain).strip()


def _companies() -> List[Dict]:
    """Companies you have acted on (saved / applied / interviewing / offer), most recent first."""
    with _conn() as conn:
        rows = conn.execute("SELECT id, company, title, url, status FROM jobs WHERE status IN ('pending','applied','interviewing','offer') "
                            "ORDER BY coalesce(applied_at, status_changed_at, discovered_at) DESC").fetchall()
    out, seen = [], set()
    for r in rows:
        name = (r["company"] or "").strip()
        if not name or name.lower() in seen:
            continue
        seen.add(name.lower())
        core = re.sub(r"\s*\(.*?\)|,? (inc|ltd|llc|pvt|private limited|technologies|labs)\.?$", "", name, flags=re.I).strip()
        out.append({"job_id": r["id"], "company": name, "core": core, "title": r["title"],
                    "host": re.sub(r"^(www|careers|jobs)\.", "", (re.match(r"https?://([^/]+)", r["url"] or "") or [None, ""])[1])})
    return out


def _match(companies, sender_name, sender_addr, subject, body) -> Optional[Dict]:
    dom = sender_addr.split("@")[-1].lower()
    via_ats = any(dom == a or dom.endswith("." + a) for a in ATS_SENDERS)
    head = f"{sender_name} {subject}"
    for c in companies:
        rx = re.compile(r"(?<![A-Za-z0-9])" + re.escape(c["core"]) + r"(?![A-Za-z0-9])", re.I)
        short = len(c["core"]) <= 5                  # "Ema", "Plane", "Open": only trust them with an ATS sender or own domain
        key = re.sub(r"[^a-z0-9]", "", c["core"].lower())
        labels = dom.split(".")[:-1]                 # "mail.canonical.com" -> mail, canonical
        own_domain = bool(key) and any(l == key or (len(key) >= 5 and l.startswith(key)) for l in labels)
        if own_domain or (rx.search(head) and (via_ats or not short)) or (via_ats and not short and rx.search(body[:1500])):
            return c
    return None


JOBISH = re.compile(r"\b(position|role|employment|salary|compensation|ctc|joining|candidate|application|onboarding)\b", re.I)


def _kind(subject: str, body: str) -> str:
    text = f"{subject} {body[:4000]}"
    for kind, rx in KINDS:
        if re.search(rx, text, re.I):
            if kind == "offer" and not JOBISH.search(text):
                continue                  # "pleased to offer you 20% off" from a company you applied to is not an offer
            return kind
    return "update"


# ------------------------------------------------------------------ sync
_check_lock = threading.Lock()


def check(notify: bool = True) -> Dict:
    """Fetch mail newer than the last check, store job-related ones. Returns counts."""
    if not configured():
        return {"configured": False}
    if not _check_lock.acquire(blocking=False):
        return {"configured": True, "busy": True}               # the 10-minute poll and a manual check never overlap
    try:
        return _check(notify)
    finally:
        _check_lock.release()


def _check(notify: bool) -> Dict:
    cred = _creds()
    companies = _companies()
    with _conn() as conn:
        saved_validity, last_saved = _state(conn, "uidvalidity"), int(_state(conn, "last_uid", 0) or 0)
    new_events, uids, validity, m = [], [], "", None
    try:                                  # the IMAP session holds no database lock: fetching can take minutes
        m = imaplib.IMAP4_SSL("imap.gmail.com", timeout=30)
        m.login(cred["user"], cred["app_password"])
        m.select("INBOX", readonly=True)                       # fetching never marks anything read (see mark_seen)
        validity = m.response("UIDVALIDITY")[1][0]
        validity = validity.decode() if isinstance(validity, bytes) else str(validity)
        last_uid = last_saved if saved_validity == validity else 0
        if last_uid:
            typ, data = m.uid("SEARCH", None, f"UID {last_uid + 1}:*")
        else:
            since = (datetime.now() - timedelta(days=FIRST_SYNC_DAYS)).strftime("%d-%b-%Y")
            typ, data = m.uid("SEARCH", None, f"SINCE {since}")
        uids = [int(u) for u in (data[0] or b"").split() if int(u) > last_uid]
        for uid in uids[-500:]:
            typ, msgdata = m.uid("FETCH", str(uid), "(BODY.PEEK[]<0.80000>)")
            raw = next((p[1] for p in msgdata if isinstance(p, tuple)), None)
            if not raw:
                continue
            msg = email.message_from_bytes(raw)
            name, addr = parseaddr(_dec(msg.get("From")))
            subject = _dec(msg.get("Subject"))
            body = _body(msg)
            c = _match(companies, name, addr, subject, body)
            if not c:
                continue
            try:
                when = parsedate_to_datetime(msg.get("Date")).astimezone().strftime("%Y-%m-%d %H:%M")
            except Exception:                                    # noqa: BLE001
                when = datetime.now().strftime("%Y-%m-%d %H:%M")
            new_events.append({"msgid": (msg.get("Message-ID") or f"uid-{uid}").strip(), "uid": uid, "job_id": c["job_id"],
                               "company": c["company"], "kind": _kind(subject, body), "subject": subject[:300],
                               "sender": f"{name} <{addr}>"[:200], "received_at": when, "snippet": body[:400], "validity": validity})
    except (imaplib.IMAP4.error, OSError) as e:
        with _conn() as conn:
            _set_state(conn, "last_error", f"{type(e).__name__}: {e}"[:300])
            conn.commit()
        logger.warning("Gmail check failed: %s", e)
        return {"configured": True, "error": str(e)}
    finally:
        if m is not None:
            try:
                m.logout()
            except Exception:                                    # noqa: BLE001
                pass
    stored = []
    with _conn() as conn:                 # one short write transaction
        for ev in new_events:
            cur = conn.execute("INSERT OR IGNORE INTO mail_events (msgid, uid, job_id, company, kind, subject, sender, received_at, snippet, validity, created_at) "
                               "VALUES (:msgid, :uid, :job_id, :company, :kind, :subject, :sender, :received_at, :snippet, :validity, datetime('now','localtime'))", ev)
            if cur.rowcount:
                stored.append(ev)
        if uids:
            _set_state(conn, "last_uid", max(uids))
        _set_state(conn, "uidvalidity", validity)
        _set_state(conn, "last_check", datetime.now().strftime("%Y-%m-%d %H:%M"))
        _set_state(conn, "last_error", "")
        conn.commit()
    important = [e for e in stored if e["kind"] in IMPORTANT or e["kind"] == "rejection"]
    if notify and important:
        _notify(important)
    return {"configured": True, "scanned": len(uids), "new": len(stored), "events": stored}


def _notify(events):
    import shutil
    if not shutil.which("notify-send"):
        return
    label = {"interview": "Interview", "assessment": "Assessment", "offer": "Offer", "rejection": "Update"}
    lines = [f"{label.get(e['kind'], e['kind'])}: {e['company']} — {e['subject'][:70]}" for e in events[:5]]
    subprocess.run(["notify-send", "-a", "Sieve", f"{len(events)} application email(s)", "\n".join(lines) + "\nOpen the Sieve board → Mail."],
                   timeout=10, check=False)


if __name__ == "__main__":
    import sys
    logging.basicConfig(level=logging.INFO)
    if len(sys.argv) > 1 and sys.argv[1] == "check":
        r = check(notify=False)
        print({k: v for k, v in r.items() if k != "events"})
        for e in r.get("events", []):
            print(f"  [{e['kind']}] {e['company']}: {e['subject']}")
