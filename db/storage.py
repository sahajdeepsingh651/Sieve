import re
import json
import sqlite3
import logging
from typing import List, Tuple, Optional, Dict, Any
from models import Job, CrawlSummary
from config import DB_PATH

logger = logging.getLogger(__name__)

# One shared liveness predicate. A job is LIVE when it has been seen, its source (the configured company/board
# whose crawl produced it, jobs.source) is still enabled, and the source's latest *complete* successful crawl saw
# it (last_seen_at >= last_success_at). Self-contained correlated subquery: it only needs the alias `j` for the
# jobs table, so it works inside any query (with or without a company_crawls join) and as a column
# (`({LIVE_SQL}) AS live`). Timestamps are naive datetime.now().isoformat() strings, compared as strings.
LIVE_SQL = """(j.last_seen_at IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM company_crawls cc WHERE cc.company = COALESCE(j.source, j.company)
      AND (cc.enabled = 0 OR (cc.last_success_at IS NOT NULL AND j.last_seen_at < cc.last_success_at))))"""

VALID_STATUSES = ("new", "pending", "applied", "interviewing", "offer", "archived")


class AmbiguousMatch(Exception):
    """A fuzzy identifier matched several jobs; the caller must pick one exact id."""
    def __init__(self, identifier: str, candidates: List[Tuple[str, str, str]]):
        self.identifier, self.candidates = identifier, candidates
        super().__init__(f"'{identifier}' matches {len(candidates)} jobs")


class JobStorage:
    def __init__(self, db_path: str = DB_PATH):
        self.db_path = db_path
        self._init_db()

    def _get_connection(self):
        conn = sqlite3.connect(self.db_path, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout = 30000")
        try:
            conn.execute("PRAGMA journal_mode = WAL")   # persistent; readers (the board) no longer block the crawl
            conn.execute("PRAGMA synchronous = NORMAL")
        except sqlite3.OperationalError:
            pass  # another connection holds the DB; WAL gets enabled on a later connection
        return conn

    def _init_db(self):
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY,
                    company TEXT NOT NULL,
                    title TEXT NOT NULL,
                    url TEXT NOT NULL,
                    location TEXT,
                    department TEXT,
                    description TEXT,
                    posted_at TEXT,
                    discovered_at TEXT NOT NULL,
                    score REAL DEFAULT 0.0,
                    tier TEXT DEFAULT 'NORMAL',
                    score_breakdown TEXT,
                    summary_reasons TEXT,
                    key_technologies TEXT,
                    seniority TEXT,
                    is_remote INTEGER DEFAULT 0,
                    status TEXT DEFAULT 'new',
                    applied_at TEXT,
                    notes TEXT
                )
            """)
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_jobs_company ON jobs (company);
            """)
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_jobs_score ON jobs (score DESC);
            """)
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs (status);
            """)
            
            # Migration check: ensure new columns exist for existing databases
            cursor.execute("PRAGMA table_info(jobs)")
            cols = [col["name"] for col in cursor.fetchall()]
            if "applied_at" not in cols:
                cursor.execute("ALTER TABLE jobs ADD COLUMN applied_at TEXT")
            if "notes" not in cols:
                cursor.execute("ALTER TABLE jobs ADD COLUMN notes TEXT")
            if "min_experience" not in cols:
                cursor.execute("ALTER TABLE jobs ADD COLUMN min_experience REAL DEFAULT 2.0")
            if "last_seen_at" not in cols:
                cursor.execute("ALTER TABLE jobs ADD COLUMN last_seen_at TEXT")
            if "status_changed_at" not in cols:
                cursor.execute("ALTER TABLE jobs ADD COLUMN status_changed_at TEXT")
            if "source" not in cols:
                cursor.execute("ALTER TABLE jobs ADD COLUMN source TEXT")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_jobs_source ON jobs (source)")
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS company_crawls (
                    company TEXT PRIMARY KEY,
                    last_attempt_at TEXT,
                    last_success_at TEXT,
                    last_count INTEGER,
                    last_error TEXT
                )
            """)
            cursor.execute("PRAGMA table_info(company_crawls)")
            ccols = [col["name"] for col in cursor.fetchall()]
            if "enabled" not in ccols:
                cursor.execute("ALTER TABLE company_crawls ADD COLUMN enabled INTEGER DEFAULT 1")
            if "last_note" not in ccols:
                cursor.execute("ALTER TABLE company_crawls ADD COLUMN last_note TEXT")
            self._backfill_source(cursor)
            self._normalise_old_posted_at(cursor)
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS crawl_runs (
                    run_id TEXT PRIMARY KEY,
                    started_at TEXT NOT NULL,
                    completed_at TEXT,
                    total_companies INTEGER,
                    successful_companies INTEGER,
                    failed_companies INTEGER,
                    total_jobs_scanned INTEGER,
                    new_jobs_found INTEGER,
                    top_ranked_jobs INTEGER,
                    errors TEXT
                )
            """)
            conn.commit()

    @staticmethod
    def _backfill_source(cursor):
        """jobs.source = the configured name of the crawl that produced the row. YC / Wellfound rows are stored under
        the startup's own name, so they are identified by id prefix (only those crawlers emit yc_/wellfound_ ids),
        including the startups that share a name with a configured company. Everything else: source = company."""
        if not cursor.execute("SELECT 1 FROM jobs WHERE source IS NULL LIMIT 1").fetchone():
            return
        board = {"yc": "YC Startups", "wellfound": "Wellfound"}
        try:
            from config import COMPANIES
            for c in COMPANIES:
                if c.crawler_type in board:
                    board[c.crawler_type] = c.name
        except Exception:
            pass
        cursor.execute("UPDATE jobs SET source = ? WHERE source IS NULL AND id GLOB 'yc_*'", (board["yc"],))
        cursor.execute("UPDATE jobs SET source = ? WHERE source IS NULL AND id GLOB 'wellfound_*'", (board["wellfound"],))
        cursor.execute("UPDATE jobs SET source = company WHERE source IS NULL")

    @staticmethod
    def _normalise_old_posted_at(cursor):
        """Old crawls stored display text ('Posted 30+ Days Ago', 'October 16, 2026') in posted_at. Absolute dates
        become ISO UTC; relative text (unknowable now) becomes NULL."""
        glob = "[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]*"
        rows = cursor.execute(
            "SELECT DISTINCT posted_at FROM jobs WHERE posted_at IS NOT NULL AND posted_at NOT GLOB ?", (glob,)).fetchall()
        if not rows:
            return
        from crawlers.base import to_iso_utc
        for (val,) in [tuple(r) for r in rows]:
            cursor.execute("UPDATE jobs SET posted_at = ? WHERE posted_at = ?", (to_iso_utc(val), val))

    def save_jobs(self, jobs: List[Job], seen_at: Optional[str] = None) -> Tuple[int, int]:
        """Saves jobs to SQLite, distinguishing between brand new jobs and existing ones.
        seen_at marks the jobs as present in a live crawl; rescoring passes None."""
        with self._get_connection() as conn:
            result = self._upsert_jobs(conn, jobs, seen_at)
            conn.commit()
        return result

    def save_company_crawl(self, source: str, jobs: List[Job], at: str, complete: bool = True,
                           note: Optional[str] = None, touch_ids: Optional[List[str]] = None) -> Tuple[int, int]:
        """One transaction per company: upsert its jobs (last_seen_at = `at`), then record the crawl. A company
        therefore never looks empty while its crawl is in flight, and a dead run leaves old state intact.
        complete=False (capped / partial listing) saves what was seen but does NOT advance last_success_at, so
        unseen jobs are not closed. touch_ids: already-stored jobs that were seen but could not be re-scored."""
        with self._get_connection() as conn:
            result = self._upsert_jobs(conn, jobs, at)
            if touch_ids:
                self._touch_seen(conn, touch_ids, at)
            self._record_crawl(conn, source, len(jobs), None, at, complete, note)
            conn.commit()
        return result

    @staticmethod
    def _chunks(seq, n=400):
        for i in range(0, len(seq), n):
            yield seq[i:i + n]

    def get_descriptions(self, ids: List[str]) -> Dict[str, str]:
        """Stored non-empty descriptions for the given job ids."""
        out: Dict[str, str] = {}
        with self._get_connection() as conn:
            for chunk in self._chunks(list(ids)):
                q = f"SELECT id, description FROM jobs WHERE id IN ({','.join('?' * len(chunk))}) AND description IS NOT NULL AND description != ''"
                out.update({r["id"]: r["description"] for r in conn.execute(q, chunk)})
        return out

    @staticmethod
    def _touch_seen(conn, ids, seen_at):
        conn.executemany("""UPDATE jobs SET last_seen_at = MAX(COALESCE(last_seen_at, ''), ?) WHERE id = ?""",
                         [(seen_at, i) for i in ids])

    def _upsert_jobs(self, conn, jobs: List[Job], seen_at: Optional[str]) -> Tuple[int, int]:
        by_id: Dict[str, Job] = {}
        for j in jobs:
            by_id[j.id] = j          # a crawl can list the same id twice (IBM); last wins
        jobs = list(by_id.values())
        existing = set()
        for chunk in self._chunks([j.id for j in jobs]):
            existing.update(r["id"] for r in conn.execute(
                f"SELECT id FROM jobs WHERE id IN ({','.join('?' * len(chunk))})", chunk))

        inserts, updates = [], []
        for job in jobs:
            blob = (json.dumps(job.score_breakdown), json.dumps(job.summary_reasons), json.dumps(job.key_technologies))
            min_exp = getattr(job, "min_experience", None)
            if job.id in existing:
                job.is_new = False
                updates.append((job.title, job.url, job.location, job.department, job.description,
                                job.posted_at, job.score, job.tier, blob[0], blob[1], blob[2], job.seniority,
                                min_exp, 1 if job.is_remote else 0, seen_at, job.source, job.id))
            else:
                job.is_new = True
                inserts.append((job.id, job.company, job.title, job.url, job.location, job.department,
                                job.description, job.posted_at, job.discovered_at, job.score, job.tier,
                                blob[0], blob[1], blob[2], job.seniority, min_exp,
                                1 if job.is_remote else 0, "new", seen_at, job.source or job.company))
        if inserts:
            conn.executemany("""
                INSERT INTO jobs (
                    id, company, title, url, location, department, description,
                    posted_at, discovered_at, score, tier, score_breakdown,
                    summary_reasons, key_technologies, seniority, min_experience, is_remote, status,
                    last_seen_at, source
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, inserts)
        if updates:
            # description / posted_at: a missing value never erases a stored one. last_seen_at only moves forward
            # (scalar MAX() is NULL if either side is NULL, hence the COALESCEs).
            conn.executemany("""
                UPDATE jobs SET
                    title = ?, url = ?, location = ?, department = ?,
                    description = COALESCE(NULLIF(?, ''), description),
                    posted_at = COALESCE(?, posted_at),
                    score = ?, tier = ?, score_breakdown = ?, summary_reasons = ?, key_technologies = ?,
                    seniority = ?, min_experience = ?, is_remote = ?,
                    last_seen_at = NULLIF(MAX(COALESCE(last_seen_at, ''), COALESCE(?, '')), ''),
                    source = COALESCE(?, source)
                WHERE id = ?
            """, updates)
        return len(inserts), len(updates)

    def sync_enabled_sources(self, enabled_names) -> int:
        """Flag every source as enabled/disabled to match config, so jobs of removed or disabled companies stop
        counting as live (LIVE_SQL checks company_crawls.enabled). Call at the end of a crawl. Sources that have
        jobs but no company_crawls row (removed from config) get a disabled row."""
        enabled = set(enabled_names)
        with self._get_connection() as conn:
            conn.execute("""INSERT OR IGNORE INTO company_crawls (company, enabled)
                            SELECT DISTINCT COALESCE(source, company), 1 FROM jobs""")
            rows = conn.execute("SELECT company, COALESCE(enabled, 1) AS e FROM company_crawls").fetchall()
            changes = [(1 if r["company"] in enabled else 0, r["company"]) for r in rows
                       if (r["company"] in enabled) != bool(r["e"])]
            conn.executemany("UPDATE company_crawls SET enabled = ? WHERE company = ?", changes)
            conn.commit()
        return len(changes)

    def archive_if_new(self, job_id: str, notes: str) -> bool:
        """Exact-id archive that only ever touches an untouched ('new') job."""
        from datetime import datetime
        with self._get_connection() as conn:
            cur = conn.execute("UPDATE jobs SET status = 'archived', notes = ?, status_changed_at = ? WHERE id = ? AND status = 'new'",
                               (notes, datetime.now().isoformat(timespec="seconds"), job_id))
            conn.commit()
            return cur.rowcount > 0

    def delete_if_new(self, job_id: str) -> bool:
        with self._get_connection() as conn:
            cur = conn.execute("DELETE FROM jobs WHERE id = ? AND status = 'new'", (job_id,))
            conn.commit()
            return cur.rowcount > 0

    @staticmethod
    def clean_job_url(url: str) -> str:
        if not url:
            return ""
        # Strip tracking query params only, keeping essential job ID query params (jobId, gh_jid, etc.)
        u = re.sub(r"[?&](?:source|utm_[a-z]+|ref|gh_src|tracking)=[^&]*", "", url, flags=re.I)
        u = re.sub(r"\?&", "?", u)
        u = re.sub(r"\?$", "", u)
        return u.rstrip("/").lower()

    @staticmethod
    def normalize_title(title: str) -> str:
        t = re.sub(r'\((?:hybrid|in-office|remote|india|bangalore|bengaluru|pune|gurugram|noida)\)', '', title, flags=re.I)
        t = re.sub(r'[^a-z0-9]', ' ', t.lower())
        return ' '.join(t.split())

    def get_top_jobs(self, limit: int = 50, min_score: float = 55.0, only_new: bool = False, exclude_applied: bool = True, deduplicate: bool = True) -> List[Job]:
        # Only live postings that passed the matcher (not rejected, not stretch).
        query = f"""
            SELECT j.* FROM jobs j
            WHERE j.score >= ? AND j.tier NOT IN ('REJECTED', 'STRETCH') AND {LIVE_SQL}
        """
        params = [min_score]
        if only_new:
            query += " AND j.status = 'new'"
        elif exclude_applied:
            query += " AND j.status NOT IN ('applied', 'archived')"
            
        fetch_limit = limit * 4 if deduplicate else limit
        query += " ORDER BY j.score DESC, j.discovered_at DESC LIMIT ?"
        params.append(fetch_limit)
        
        jobs = []
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(query, params)
            for row in cursor.fetchall():
                jobs.append(self._row_to_job(row))

        if not deduplicate:
            return jobs[:limit]

        seen_roles = {}
        seen_urls = set()
        deduped = []
        for j in jobs:
            clean_url = self.clean_job_url(j.url)
            norm_t = self.normalize_title(j.title)
            norm_l = re.sub(r'[^a-z0-9]', '', (j.location or '').lower())[:15]
            key = (j.company.lower().strip(), norm_t, norm_l)

            if key in seen_roles or (clean_url and clean_url in seen_urls):
                continue
            seen_roles[key] = j
            if clean_url:
                seen_urls.add(clean_url)
            deduped.append(j)
            if len(deduped) >= limit:
                break

        return deduped

    def deduplicate_database(self, delete: bool = True) -> Dict[str, Any]:
        """
        Scans all jobs in the database and cleans duplicates.
        Duplicates are identified by identical (company, normalized_title, normalized_location) or clean URL.
        Primary record kept:
          1. Any job with status == 'applied'
          2. Any job with status == 'pending'
          3. Highest score
          4. Most recent discovered_at
        Duplicates are permanently deleted (if delete=True) or archived.
        """
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT id, company, title, url, location, score, status, discovered_at FROM jobs")
            rows = cursor.fetchall()

            groups = {}
            for r in rows:
                norm_t = self.normalize_title(r["title"])
                norm_l = re.sub(r'[^a-z0-9]', '', (r["location"] or '').lower())[:15]
                key = (r["company"].lower().strip(), norm_t, norm_l)
                if key not in groups:
                    groups[key] = []
                groups[key].append(r)

            duplicates_to_process = []
            for key, members in groups.items():
                if len(members) > 1:
                    def sort_key(item):
                        status = item["status"]
                        score = item["score"] or 0.0
                        disc = item["discovered_at"] or ""
                        priority = 0
                        if status == "applied":
                            priority = 3
                        elif status == "pending":
                            priority = 2
                        elif status == "new":
                            priority = 1
                        return (priority, score, disc)

                    sorted_members = sorted(members, key=sort_key, reverse=True)
                    primary = sorted_members[0]
                    for d in sorted_members[1:]:
                        duplicates_to_process.append((d["id"], primary["id"], d["company"], d["title"]))

            if delete:
                for dup_id, primary_id, comp, title in duplicates_to_process:
                    cursor.execute("DELETE FROM jobs WHERE id = ?", (dup_id,))
            else:
                for dup_id, primary_id, comp, title in duplicates_to_process:
                    cursor.execute("UPDATE jobs SET status = 'archived', notes = ? WHERE id = ?", (f"Duplicate of {primary_id}", dup_id))

            conn.commit()
            return {
                "total_duplicates": len(duplicates_to_process),
                "deleted": delete,
                "duplicates": duplicates_to_process
            }

    def delete_job(self, identifier: str) -> List[str]:
        """
        Deletes job(s) from SQLite by exact ID, or matching title/company/URL.
        Returns list of deleted job IDs.
        """
        with self._get_connection() as conn:
            cursor = conn.cursor()
            deleted_ids = self._resolve(cursor, identifier)
            if not deleted_ids:
                return []
            for jid in deleted_ids:
                cursor.execute("DELETE FROM jobs WHERE id = ?", (jid,))
            conn.commit()
            return deleted_ids

    def update_status(self, identifier: str, new_status: str, notes: Optional[str] = None) -> List[Job]:
        """
        Updates the status of a job by ID, URL, or company/title substring.
        Valid statuses: 'new', 'pending', 'applied', 'archived'
        """
        from datetime import datetime
        valid_statuses = VALID_STATUSES
        if new_status not in valid_statuses:
            raise ValueError(f"Invalid status: {new_status}. Must be one of {valid_statuses}")
            
        with self._get_connection() as conn:
            cursor = conn.cursor()
            ids = self._resolve(cursor, identifier)
            if not ids:
                return []
            cursor.execute(f"SELECT * FROM jobs WHERE id IN ({','.join('?' * len(ids))})", ids)
            rows = cursor.fetchall()
                
            updated_jobs = []
            applied_timestamp = datetime.now().strftime("%Y-%m-%d %H:%M") if new_status == "applied" else None
            
            for row in rows:
                job_id = row["id"]
                current_applied_at = row["applied_at"]
                final_applied_at = applied_timestamp if (new_status == "applied" and not current_applied_at) else current_applied_at
                
                cursor.execute("""
                    UPDATE jobs SET
                        status = ?,
                        applied_at = ?,
                        notes = COALESCE(?, notes),
                        status_changed_at = ?
                    WHERE id = ?
                """, (new_status, final_applied_at, notes, datetime.now().isoformat(timespec="seconds"), job_id))
                
                # Fetch updated
                cursor.execute("SELECT * FROM jobs WHERE id = ?", (job_id,))
                updated_jobs.append(self._row_to_job(cursor.fetchone()))
                
            conn.commit()
            return updated_jobs

    @staticmethod
    def _resolve(cursor, identifier: str) -> List[str]:
        """Exact id or URL wins. Otherwise a substring of id/url/title, which must be unique:
        `apply cisco` used to mark every Cisco job."""
        cursor.execute("SELECT id FROM jobs WHERE id = ? OR url = ?", (identifier, identifier))
        exact = [r["id"] for r in cursor.fetchall()]
        if exact:
            return exact
        pat = f"%{identifier.lower()}%"
        cursor.execute("""
            SELECT id, company, title FROM jobs
            WHERE lower(id) LIKE ? OR lower(url) LIKE ? OR lower(title) LIKE ?
            ORDER BY score DESC
        """, (pat, pat, pat))
        rows = cursor.fetchall()
        if len(rows) > 1:
            raise AmbiguousMatch(identifier, [(r["id"], r["company"], r["title"]) for r in rows])
        return [r["id"] for r in rows]

    def get_jobs_by_status(self, status: str, limit: int = 50) -> List[Job]:
        query = "SELECT * FROM jobs WHERE status = ? ORDER BY score DESC, discovered_at DESC LIMIT ?"
        jobs = []
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(query, (status, limit))
            for row in cursor.fetchall():
                jobs.append(self._row_to_job(row))
        return jobs

    def get_status_counts(self) -> Dict[str, int]:
        counts = {s: 0 for s in VALID_STATUSES}
        counts["total"] = 0
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT status, count(*) FROM jobs GROUP BY status")
            for status, count in cursor.fetchall():
                if status in counts:
                    counts[status] = count
            cursor.execute("SELECT count(*) FROM jobs")
            counts["total"] = cursor.fetchone()[0]
        return counts

    def search_jobs(self, keyword: str, limit: int = 50) -> List[Job]:
        query = """
            SELECT * FROM jobs 
            WHERE title LIKE ? OR description LIKE ? OR key_technologies LIKE ?
            ORDER BY score DESC LIMIT ?
        """
        pattern = f"%{keyword}%"
        jobs = []
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(query, (pattern, pattern, pattern, limit))
            for row in cursor.fetchall():
                jobs.append(self._row_to_job(row))
        return jobs

    def record_run(self, summary: CrawlSummary):
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                INSERT OR REPLACE INTO crawl_runs (
                    run_id, started_at, completed_at, total_companies,
                    successful_companies, failed_companies, total_jobs_scanned,
                    new_jobs_found, top_ranked_jobs, errors
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                summary.run_id, summary.started_at, summary.completed_at,
                summary.total_companies, summary.successful_companies,
                summary.failed_companies, summary.total_jobs_scanned,
                summary.new_jobs_found, summary.top_ranked_jobs,
                json.dumps(summary.errors)
            ))
            conn.commit()

    def set_status_exact(self, job_id: str, new_status: str, notes: Optional[str] = None) -> Optional[Job]:
        """Exact-id status change for the web UI (update_status does fuzzy LIKE matching)."""
        if new_status not in VALID_STATUSES:
            raise ValueError(f"Invalid status: {new_status}")
        from datetime import datetime
        now = datetime.now()
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                UPDATE jobs SET
                    status = ?,
                    applied_at = CASE WHEN ? = 'applied' AND applied_at IS NULL THEN ? ELSE applied_at END,
                    notes = COALESCE(?, notes),
                    status_changed_at = ?
                WHERE id = ?
            """, (new_status, new_status, now.strftime("%Y-%m-%d %H:%M"), notes,
                  now.isoformat(timespec="seconds"), job_id))
            if cursor.rowcount == 0:
                return None
            conn.commit()
            cursor.execute("SELECT * FROM jobs WHERE id = ?", (job_id,))
            return self._row_to_job(cursor.fetchone())

    def record_company_crawl(self, company: str, count: Optional[int], error: Optional[str], at: str,
                             complete: bool = True, note: Optional[str] = None):
        with self._get_connection() as conn:
            self._record_crawl(conn, company, count, error, at, complete, note)
            conn.commit()

    @staticmethod
    def _record_crawl(conn, company, count, error, at, complete=True, note=None):
        """Failure: only last_attempt_at/last_error move. Partial (complete=False): count and note recorded but
        last_success_at is NOT advanced (so unseen jobs stay live). Both timestamps are monotonic."""
        success_at = None if (error or not complete) else at
        conn.execute("""
            INSERT INTO company_crawls (company, last_attempt_at, last_success_at, last_count, last_error, last_note)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(company) DO UPDATE SET
                last_attempt_at = NULLIF(MAX(COALESCE(company_crawls.last_attempt_at, ''), excluded.last_attempt_at), ''),
                last_success_at = NULLIF(MAX(COALESCE(company_crawls.last_success_at, ''), COALESCE(excluded.last_success_at, '')), ''),
                last_count = COALESCE(excluded.last_count, company_crawls.last_count),
                last_error = excluded.last_error,
                last_note = excluded.last_note
        """, (company, at, success_at, None if error else count, error, None if error else note))

    def get_company_crawls(self) -> List[Dict[str, Any]]:
        with self._get_connection() as conn:
            rows = conn.execute("SELECT * FROM company_crawls ORDER BY company").fetchall()
            return [dict(r) for r in rows]

    def iter_all_jobs(self, live_only: bool = False) -> List[Job]:
        """live_only=True skips closed postings (nobody sees them; they are re-scored when a crawl sees them again)."""
        q = "SELECT j.* FROM jobs j" + (f" WHERE {LIVE_SQL}" if live_only else "")
        with self._get_connection() as conn:
            return [self._row_to_job(r) for r in conn.execute(q).fetchall()]

    def _row_to_job(self, row) -> Job:
        keys = row.keys()
        return Job(
            id=row["id"],
            company=row["company"],
            title=row["title"],
            url=row["url"],
            location=row["location"] or "Unknown",
            department=row["department"] or "Engineering",
            description=row["description"] or "",
            posted_at=row["posted_at"],
            discovered_at=row["discovered_at"],
            score=row["score"],
            tier=row["tier"],
            score_breakdown=json.loads(row["score_breakdown"]) if row["score_breakdown"] else {},
            summary_reasons=json.loads(row["summary_reasons"]) if row["summary_reasons"] else [],
            key_technologies=json.loads(row["key_technologies"]) if row["key_technologies"] else [],
            seniority=row["seniority"],
            min_experience=row["min_experience"] if "min_experience" in keys else None,
            is_remote=bool(row["is_remote"]),
            status=row["status"],
            source=row["source"] if "source" in keys else None,
            applied_at=row["applied_at"] if "applied_at" in keys else None,
            notes=row["notes"] if "notes" in keys else None
        )
