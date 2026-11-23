import os
import fcntl
import logging
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from typing import Dict, List, Optional, Tuple
from models import Job, CompanyConfig, CrawlSummary
from config import COMPANIES, DEFAULT_TARGET_PROFILE
from crawlers.registry import get_crawler
from analyzer.scorer import JobScorer
from db.storage import JobStorage
from notifier.reporter import DigestReporter

logger = logging.getLogger(__name__)

CRAWL_BUDGET_SECONDS = 240   # per company; override with additional_params["budget_seconds"]
LOCK_PATH = os.environ.get("SIEVE_CRAWL_LOCK") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "crawl.lock")


class CrawlAlreadyRunning(SystemExit):
    """Another crawl holds data/crawl.lock. A SystemExit so `main.py run` stops cleanly (non-zero, no traceback)."""
    def __init__(self, message: str):
        self.message = message
        super().__init__(75)


@contextmanager
def crawl_lock(path: str = LOCK_PATH):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fh = open(path, "a+")
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        fh.seek(0)
        holder = fh.read().strip()
        fh.close()
        msg = f"Another crawl is already running (lock {path}{', held by: ' + holder if holder else ''}). Exiting."
        logger.error(msg)
        raise CrawlAlreadyRunning(msg)
    try:
        fh.seek(0)
        fh.truncate()
        fh.write(f"pid {os.getpid()} since {datetime.now().isoformat(timespec='seconds')}\n")
        fh.flush()
        yield
    finally:
        try:
            fcntl.flock(fh, fcntl.LOCK_UN)
        finally:
            fh.close()


def _stub(job: Job) -> str:
    return f"{job.title} at {job.company}. Location: {job.location}."


class CrawlEngine:
    def __init__(self, companies: List[CompanyConfig] = None, profile: dict = None):
        self.companies = companies or [c for c in COMPANIES if c.enabled]
        self.scorer = JobScorer(profile or DEFAULT_TARGET_PROFILE)
        self.storage = JobStorage()
        self.reporter = DigestReporter()

    def rescore_all(self) -> int:
        """Re-run the matcher over every stored job without touching pipeline state."""
        from analyzer.rescore import rescore_all
        return rescore_all(self.storage, self.scorer)

    def run(self, company_filter: Optional[List[str]] = None, max_workers: int = 5) -> Tuple[CrawlSummary, List[Job]]:
        with crawl_lock():
            return self._run(company_filter, max_workers)

    def _run(self, company_filter: Optional[List[str]], max_workers: int) -> Tuple[CrawlSummary, List[Job]]:
        run_id = f"run_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
        started_at = datetime.now().isoformat()

        target_companies = self.companies
        if company_filter:
            filter_lower = [f.strip().lower() for f in company_filter]
            target_companies = [c for c in self.companies if c.name.lower() in filter_lower]

        summary = CrawlSummary(
            run_id=run_id,
            started_at=started_at,
            total_companies=len(target_companies)
        )
        new_count = 0

        logger.info(f"Starting crawl run {run_id} across {len(target_companies)} companies...")

        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            future_to_company = {
                executor.submit(self._crawl_one, comp): comp
                for comp in target_companies
            }

            for future in as_completed(future_to_company):
                comp = future_to_company[future]
                try:
                    jobs, complete, note = future.result()
                except Exception as e:
                    error = f"{type(e).__name__}: {e}"[:300]
                    summary.failed_companies += 1
                    summary.errors[comp.name] = error
                    logger.error(f"Failed to crawl {comp.name}: {error}")   # the only place a crawl failure is logged
                    self._safe_record_failure(comp.name, error, started_at)
                    continue

                # An empty list from a crawler that did not raise is a genuinely empty board (success, count 0).
                try:
                    scored, untouched = self._score(jobs, comp)
                    new, _ = self.storage.save_company_crawl(comp.name, scored, started_at, complete=complete,
                                                             note=note or None, touch_ids=untouched)
                except Exception as e:
                    error = f"save failed: {type(e).__name__}: {e}"[:300]
                    summary.failed_companies += 1
                    summary.errors[comp.name] = error
                    logger.error(f"Failed to store {comp.name}: {error}")
                    self._safe_record_failure(comp.name, error, started_at)
                    continue

                new_count += new
                summary.successful_companies += 1
                summary.total_jobs_scanned += len(jobs)
                if not complete:
                    summary.errors[comp.name] = f"partial: {note}"
                    logger.warning(f"{comp.name}: partial crawl ({len(jobs)} jobs saved, unseen jobs not closed): {note}")

        summary.new_jobs_found = new_count
        summary.completed_at = datetime.now().isoformat()

        # Jobs of companies that were removed from config or disabled stop counting as live.
        try:
            enabled = {c.name for c in COMPANIES if c.enabled} | {c.name for c in self.companies}
            self.storage.sync_enabled_sources(enabled)
        except Exception as e:
            logger.error(f"Could not sync enabled sources: {e}")

        # Preferences saved while this crawl ran: the scores written above used the old ones. Re-score now (still holding the lock).
        try:
            from analyzer.rescore import is_stale, rescore_all
            if is_stale(self.scorer):
                logger.info("Preferences changed during the crawl: re-scoring all jobs")
                rescore_all(self.storage, JobScorer(self.scorer.profile) if hasattr(self.scorer, "profile") else JobScorer())
        except Exception as e:
            logger.error(f"Could not re-score after a preference change: {e}")

        # Get top ranked jobs
        top_jobs = self.storage.get_top_jobs(limit=100, min_score=self.scorer.min_threshold)
        summary.top_ranked_jobs = len(top_jobs)

        # Record run in database
        self.storage.record_run(summary)

        # Generate daily reports (Markdown, interactive HTML dashboard, and links list)
        reports = self.reporter.generate_all_reports(summary, top_jobs)
        self.reporter.display_terminal_summary(summary, top_jobs)

        logger.info(f"Run completed. Scanned: {summary.total_jobs_scanned}, New: {new_count}, Top matches: {len(top_jobs)}")
        return summary, top_jobs

    def _safe_record_failure(self, name: str, error: str, at: str):
        try:
            self.storage.record_company_crawl(name, None, error, at)
        except Exception as e:
            logger.error(f"Could not record failure for {name}: {e}")

    def _score(self, jobs: List[Job], comp: CompanyConfig) -> Tuple[List[Job], List[str]]:
        """Score one company's jobs. A job whose detail fetch came back empty is scored on its STORED description
        (so the verdict cannot flip); only brand-new jobs fall back to the crawler's stub text. A job that cannot
        be scored is not dropped (that would close it): it is returned in `untouched` just to refresh last_seen_at."""
        empty = [j.id for j in jobs if not (j.description or "").strip()]
        stored = self.storage.get_descriptions(empty) if empty else {}
        scored, untouched = [], []
        for job in jobs:
            job.source = comp.name
            if not (job.description or "").strip():
                job.description = stored.get(job.id) or job.fallback_description or _stub(job)
            try:
                scored.append(self.scorer.analyze_and_rank(job, comp.weight_multiplier))
            except Exception as e:
                logger.error(f"Scoring failed for {job.id} ({job.title!r}): {type(e).__name__}: {e}")
                untouched.append(job.id)
        return scored, untouched

    def _crawl_one(self, config: CompanyConfig) -> Tuple[List[Job], bool, str]:
        """Returns (jobs, complete, note). Raises on failure, including an unknown crawler type."""
        crawler = get_crawler(config)
        if not crawler:
            raise RuntimeError(f"No crawler registered for {config.name} ({config.crawler_type})")
        crawler.budget = float(config.additional_params.get("budget_seconds", CRAWL_BUDGET_SECONDS))
        jobs = crawler.crawl()
        return jobs, crawler.complete, crawler.incomplete_note

    def _crawl_single_company(self, config: CompanyConfig) -> List[Job]:
        return self._crawl_one(config)[0]
