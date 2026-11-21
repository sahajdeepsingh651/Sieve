import time
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from typing import List, Optional, Tuple
from models import Job, CompanyConfig, CrawlSummary
from config import COMPANIES, DEFAULT_TARGET_PROFILE
from crawlers.registry import get_crawler
from analyzer.scorer import JobScorer
from db.storage import JobStorage
from notifier.reporter import DigestReporter

logger = logging.getLogger(__name__)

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

        all_jobs: List[Job] = []

        logger.info(f"Starting crawl run {run_id} across {len(target_companies)} companies...")

        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            future_to_company = {
                executor.submit(self._crawl_single_company, comp): comp
                for comp in target_companies
            }

            for future in as_completed(future_to_company):
                comp = future_to_company[future]
                error = None
                try:
                    jobs = future.result()
                    if not jobs:
                        error = "0 postings returned"
                except Exception as e:
                    jobs, error = [], f"{type(e).__name__}: {e}"[:300]

                if error:
                    summary.failed_companies += 1
                    summary.errors[comp.name] = error
                    logger.error(f"Failed to crawl {comp.name}: {error}")
                    self.storage.record_company_crawl(comp.name, None, error, started_at)
                    continue

                summary.successful_companies += 1
                summary.total_jobs_scanned += len(jobs)
                for job in jobs:
                    all_jobs.append(self.scorer.analyze_and_rank(job, comp.weight_multiplier))
                self.storage.record_company_crawl(comp.name, len(jobs), None, started_at)

        # Save to database and identify new jobs. Jobs carry last_seen_at = this run's start,
        # so a job whose company crawled OK but which wasn't seen is closed.
        new_count, _ = self.storage.save_jobs(all_jobs, seen_at=started_at)
        summary.new_jobs_found = new_count
        summary.completed_at = datetime.now().isoformat()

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

    def _crawl_single_company(self, config: CompanyConfig) -> List[Job]:
        crawler = get_crawler(config)
        if not crawler:
            logger.warning(f"No crawler registered for {config.name} ({config.crawler_type})")
            return []
        return crawler.crawl()
