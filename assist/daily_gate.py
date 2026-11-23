"""
Starts the daily crawl (and, via run_daily.sh, Autopilot) the first time you are at the laptop each day.

Why not a fixed 08:00 timer: a crawl at 08:00 with the laptop closed catches up later at some random moment, and
Chrome windows open on an unattended desktop. This watcher runs all day (a user service), and fires the crawl when
  - it is after EARLIEST_HOUR (default 05:00, so a 2 a.m. session doesn't count as "the morning"),
  - no successful crawl has finished today (the board's Crawl button counts),
  - your screen is unlocked, OR it is already 08:00 or later (then it goes regardless: "08:00 or when you open the
    laptop, whichever is first"),
  - the network answers,
  - and it hasn't already tried 3 times today / in the last 20 minutes.
It only ever starts `job-crawler.service`, which runs run_daily.sh. Everything else is unchanged.

  python -m assist.daily_gate            run forever (the systemd service)
  python -m assist.daily_gate --once     print what it would do now, and do it
  python -m assist.daily_gate --once --dry-run
"""
import os
import sys
import time
import socket
import sqlite3
import argparse
import subprocess
from datetime import datetime, timedelta
from typing import Optional

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.getenv("SIEVE_DB", os.path.join(ROOT, "jobs.db"))
EARLIEST_HOUR = int(os.getenv("SIEVE_CRAWL_EARLIEST_HOUR", "5"))
DEADLINE_HOUR = int(os.getenv("SIEVE_CRAWL_DEADLINE_HOUR", "8"))      # from here on, don't wait for you to unlock
POLL_SECONDS = 45
RETRY_AFTER = timedelta(minutes=20)
MAX_ATTEMPTS = 3
UNIT = "job-crawler.service"


def crawled_today(now: datetime) -> Optional[bool]:
    """True if a successful crawl finished since EARLIEST_HOUR today (a 00:30 crawl doesn't count as this morning's).
    None if the database can't be read."""
    since = now.strftime("%Y-%m-%d") + f"T{EARLIEST_HOUR:02d}"
    try:
        with sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True, timeout=10) as conn:
            row = conn.execute("SELECT 1 FROM crawl_runs WHERE completed_at >= ? AND successful_companies > 0 LIMIT 1", (since,)).fetchone()
        return bool(row)
    except sqlite3.Error:
        return None


def _sh(*cmd) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def at_the_laptop() -> bool:
    """True when one of your graphical sessions is active and not locked. Unknown counts as present."""
    uid = str(os.getuid())
    ids = [ln.split()[0] for ln in _sh("loginctl", "list-sessions", "--no-legend").splitlines() if len(ln.split()) > 1 and ln.split()[1] == uid]
    seen = False
    for sid in ids:
        info = dict(ln.split("=", 1) for ln in _sh("loginctl", "show-session", sid, "-p", "Active", "-p", "LockedHint").splitlines() if "=" in ln)
        if info.get("Active") == "yes":
            seen = True
            if info.get("LockedHint") != "yes":
                return True
    return not seen and not ids


def online() -> bool:
    for host in ("1.1.1.1", "8.8.8.8"):
        try:
            socket.create_connection((host, 443), timeout=3).close()
            return True
        except OSError:
            continue
    return False


def unit_active() -> bool:
    return _sh("systemctl", "--user", "is-active", UNIT).strip() in ("active", "activating")


def decide(now: datetime, state: dict) -> str:
    """Returns 'go' or the reason not to."""
    if now.hour < EARLIEST_HOUR:
        return f"before {EARLIEST_HOUR:02d}:00"
    if state.get("day") != now.strftime("%Y-%m-%d"):
        state.update(day=now.strftime("%Y-%m-%d"), attempts=0, last=None)
    done = crawled_today(now)
    if done is None:
        return "can't read the crawl history (database unreadable): not starting blindly"
    if done:
        return "already crawled today"
    if unit_active():
        return "crawl is running"
    if state["attempts"] >= MAX_ATTEMPTS:
        return f"gave up after {MAX_ATTEMPTS} attempts today"
    if state["last"] and now - state["last"] < RETRY_AFTER:
        return "waiting before retrying"
    if now.hour < DEADLINE_HOUR and not at_the_laptop():
        return f"screen is locked (goes at {DEADLINE_HOUR:02d}:00 regardless)"
    if not online():
        return "no network"
    return "go"


def fire(now: datetime, state: dict):
    state["attempts"] += 1
    state["last"] = now
    subprocess.run(["systemctl", "--user", "start", "--no-block", UNIT], check=False)
    print(f"{now:%F %T} started {UNIT} (attempt {state['attempts']})", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    state: dict = {"day": None, "attempts": 0, "last": None}
    last_msg = None
    while True:
        now = datetime.now()
        why = decide(now, state)
        if why == "go":
            if a.dry_run:
                print("would start the crawl now")
            else:
                fire(now, state)
        elif why != last_msg or a.once:
            print(f"{now:%F %T} not now: {why}", flush=True)
        last_msg = why
        if a.once:
            return
        time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    sys.exit(main())
