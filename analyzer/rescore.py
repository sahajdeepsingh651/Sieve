"""Re-run the matcher over every stored job.

Writes ONLY the score-related columns (score, tier, score_breakdown, summary_reasons, key_technologies, seniority,
min_experience), in short batched transactions, so it can never clobber a title/description/url/location/status that a
concurrent crawl or the board wrote in the meantime. Never touches status, applied_at, notes or last_seen_at.
"""
import fcntl
import json
import os
from typing import Dict, Optional

from config import COMPANIES, DB_PATH
from analyzer.scorer import JobScorer
from assist import prefs as P
from db.storage import JobStorage
from models import Job

# Startup boards store each job under the startup's own name; their company-bar multiplier belongs to the board.
_BOARD_PREFIX = {"yc_": "YC Startups", "wellfound_": "Wellfound"}
_MULT: Dict[str, float] = {c.name: c.weight_multiplier for c in COMPANIES}
BATCH = 500

# Held (flock) by a running crawl; see engine.py.
CRAWL_LOCK = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "crawl.lock")


def multiplier_for(job: Job, source: Optional[str] = None) -> float:
    source = source or getattr(job, "source", None)
    if source and source in _MULT:
        return _MULT[source]
    for prefix, board in _BOARD_PREFIX.items():
        if job.id.startswith(prefix):
            return _MULT.get(board, 1.0)
    return _MULT.get(job.company, 1.0)


def crawl_lock_held(path: str = CRAWL_LOCK) -> bool:
    """True when another process holds the crawl lock (a crawl is running). Probes with LOCK_NB and releases at once."""
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return False              # no lock file: nothing has ever crawled with a lock
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except OSError:
            return True
        fcntl.flock(fd, fcntl.LOCK_UN)
        return False
    finally:
        os.close(fd)


def is_stale(scorer: JobScorer) -> bool:
    """True when the preferences were saved after `scorer` was built (so its scores are out of date). A crawl should
    check this after saving its jobs and, if stale, call rescore_all(storage, JobScorer())."""
    built_from = getattr(scorer, "prefs_version", None)
    return built_from is not None and P.version() != built_from


_SCORE_SQL = """UPDATE jobs SET score = ?, tier = ?, score_breakdown = ?, summary_reasons = ?, key_technologies = ?,
                seniority = ?, min_experience = ? WHERE id = ?"""


def rescore_all(storage: Optional[JobStorage] = None, scorer: Optional[JobScorer] = None) -> int:
    storage = storage or JobStorage()
    scorer = scorer or JobScorer()
    with storage._get_connection() as conn:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(jobs)")}
        ids = [r[0] for r in conn.execute("SELECT id FROM jobs")]
    sel = "id, company, title, url, location, department, description" + (", source" if "source" in cols else "")
    done = 0
    for i in range(0, len(ids), BATCH):
        chunk = ids[i:i + BATCH]
        with storage._get_connection() as conn:
            rows = conn.execute(f"SELECT {sel} FROM jobs WHERE id IN ({','.join('?' * len(chunk))})", chunk).fetchall()
        out = []
        for r in rows:
            job = Job(id=r["id"], company=r["company"], title=r["title"], url=r["url"], location=r["location"] or "Unknown",
                      department=r["department"] or "Engineering", description=r["description"] or "")
            scorer.analyze_and_rank(job, multiplier_for(job, r["source"] if "source" in cols else None))
            out.append((job.score, job.tier, json.dumps(job.score_breakdown), json.dumps(job.summary_reasons),
                        json.dumps(job.key_technologies), job.seniority, job.min_experience, job.id))
        with storage._get_connection() as conn:      # one short write transaction per batch
            conn.executemany(_SCORE_SQL, out)
            conn.commit()
        done += len(out)
    return done
