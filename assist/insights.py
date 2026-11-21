"""
What the market is asking for vs what your resume shows, plus pipeline hygiene (follow-ups, daily goal).
"""
import re
import json
import sqlite3
from datetime import datetime, timedelta
from typing import Dict, List

from analyzer.scorer import clean_text
from assist.profile import resume_text, get_profile
from config import DB_PATH

from assist.prefs import SKILL_LIBRARY

RADAR = list(SKILL_LIBRARY.items())   # label, regex: one skill vocabulary for matcher, radar and resume detection


def _conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


LIVE = """j.last_seen_at IS NOT NULL AND (c.last_success_at IS NULL OR j.last_seen_at >= c.last_success_at)"""


_radar_cache = {}


def skill_radar() -> Dict:
    # Only changes when a crawl or rescore lands; ~1.5s to compute, so cache on the data's fingerprint.
    with _conn() as conn:
        fp = tuple(conn.execute("SELECT max(last_seen_at), count(*), sum(score) FROM jobs WHERE tier != 'REJECTED'").fetchone())
    if fp in _radar_cache:
        return _radar_cache[fp]
    _radar_cache.clear()
    _radar_cache[fp] = _compute_radar()
    return _radar_cache[fp]


def _compute_radar() -> Dict:
    with _conn() as conn:
        rows = conn.execute(f"""
            SELECT j.title, j.description FROM jobs j LEFT JOIN company_crawls c ON c.company = j.company
            WHERE j.tier NOT IN ('REJECTED') AND {LIVE}
        """).fetchall()
    texts = [f"{r['title']}\n{clean_text(r['description'])}" for r in rows]
    resume = resume_text()
    total = len(texts) or 1
    out = []
    for label, pat in RADAR:
        rx = re.compile(pat, re.I)
        n = sum(1 for t in texts if rx.search(t))
        out.append({"skill": label, "jobs": n, "pct": round(100 * n / total), "on_resume": bool(rx.search(resume))})
    out.sort(key=lambda x: -x["jobs"])
    gaps = [x for x in out if not x["on_resume"] and x["pct"] >= 8][:6]
    return {"total_jobs": len(texts), "skills": out, "gaps": gaps}


def pipeline_stats() -> Dict:
    now = datetime.now()
    today = now.strftime("%Y-%m-%d")
    week_ago = (now - timedelta(days=7)).strftime("%Y-%m-%d")
    with _conn() as conn:
        applied = [dict(r) for r in conn.execute(
            "SELECT id, company, title, url, applied_at, status FROM jobs WHERE applied_at IS NOT NULL").fetchall()]
    applied_today = sum(1 for a in applied if (a["applied_at"] or "").startswith(today))
    applied_week = sum(1 for a in applied if (a["applied_at"] or "") >= week_ago)
    cutoff = (now - timedelta(days=7)).strftime("%Y-%m-%d %H:%M")
    follow_ups = sorted([a for a in applied if a["status"] == "applied" and (a["applied_at"] or "") <= cutoff],
                        key=lambda a: a["applied_at"])
    # Streak: consecutive days (ending today or yesterday) with >= 1 application.
    days = {(a["applied_at"] or "")[:10] for a in applied}
    streak, d = 0, now.date()
    if d.isoformat() not in days:
        d -= timedelta(days=1)
    while d.isoformat() in days:
        streak += 1
        d -= timedelta(days=1)
    try:
        goal = int(get_profile().get("daily_goal") or 5)
    except ValueError:
        goal = 5
    return {"applied_today": applied_today, "applied_week": applied_week, "goal": goal, "streak": streak,
            "follow_ups": follow_ups, "follow_up_ids": [a["id"] for a in follow_ups]}


def insights() -> Dict:
    return {"radar": skill_radar(), "pipeline": pipeline_stats()}


def new_matches_since(iso_ts: str) -> List[Dict]:
    with _conn() as conn:
        return [dict(r) for r in conn.execute(f"""
            SELECT j.id, j.company, j.title, j.score FROM jobs j LEFT JOIN company_crawls c ON c.company = j.company
            WHERE j.tier NOT IN ('REJECTED', 'STRETCH') AND j.status = 'new' AND j.discovered_at >= ? AND {LIVE}
            ORDER BY j.score DESC
        """, (iso_ts,)).fetchall()]
