import json
import sqlite3
import logging
from typing import List, Tuple, Optional
from models import Job, CrawlSummary
from config import DB_PATH

logger = logging.getLogger(__name__)

class JobStorage:
    def __init__(self, db_path: str = DB_PATH):
        self.db_path = db_path
        self._init_db()

    def _get_connection(self):
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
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
                    status TEXT DEFAULT 'new'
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

    def save_jobs(self, jobs: List[Job]) -> Tuple[int, int]:
        """Saves jobs to SQLite, distinguishing between brand new jobs and existing ones."""
        new_count = 0
        updated_count = 0
        
        with self._get_connection() as conn:
            cursor = conn.cursor()
            for job in jobs:
                cursor.execute("SELECT id, status FROM jobs WHERE id = ?", (job.id,))
                row = cursor.fetchone()
                
                breakdown_json = json.dumps(job.score_breakdown)
                reasons_json = json.dumps(job.summary_reasons)
                techs_json = json.dumps(job.key_technologies)
                
                if not row:
                    new_count += 1
                    job.is_new = True
                    cursor.execute("""
                        INSERT INTO jobs (
                            id, company, title, url, location, department, description,
                            posted_at, discovered_at, score, tier, score_breakdown,
                            summary_reasons, key_technologies, seniority, is_remote, status
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """, (
                        job.id, job.company, job.title, job.url, job.location, job.department,
                        job.description, job.posted_at, job.discovered_at, job.score, job.tier,
                        breakdown_json, reasons_json, techs_json, job.seniority,
                        1 if job.is_remote else 0, "new"
                    ))
                else:
                    updated_count += 1
                    job.is_new = False
                    cursor.execute("""
                        UPDATE jobs SET
                            title = ?, url = ?, location = ?, department = ?, description = ?,
                            posted_at = ?, score = ?, tier = ?, score_breakdown = ?,
                            summary_reasons = ?, key_technologies = ?, seniority = ?, is_remote = ?
                        WHERE id = ?
                    """, (
                        job.title, job.url, job.location, job.department, job.description,
                        job.posted_at, job.score, job.tier, breakdown_json,
                        reasons_json, techs_json, job.seniority, 1 if job.is_remote else 0, job.id
                    ))
            conn.commit()
            
        return new_count, updated_count

    def get_top_jobs(self, limit: int = 50, min_score: float = 55.0, only_new: bool = False) -> List[Job]:
        query = "SELECT * FROM jobs WHERE score >= ?"
        params = [min_score]
        if only_new:
            query += " AND status = 'new'"
        query += " ORDER BY score DESC, discovered_at DESC LIMIT ?"
        params.append(limit)
        
        jobs = []
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(query, params)
            for row in cursor.fetchall():
                jobs.append(self._row_to_job(row))
        return jobs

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

    def _row_to_job(self, row) -> Job:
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
            is_remote=bool(row["is_remote"]),
            status=row["status"]
        )
