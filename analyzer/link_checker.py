import re
import logging
import requests
from typing import List, Tuple, Dict, Any, Optional
from concurrent.futures import ThreadPoolExecutor, as_completed
from models import Job
from db.storage import JobStorage

logger = logging.getLogger(__name__)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/129.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

DEAD_MARKERS = [
    "this job is no longer available",
    "this position has been filled",
    "job posting has expired",
    "no longer accepting applications",
    "opening is closed",
    "job not found",
    "requisition is no longer open",
    "the job you are looking for is no longer active",
    "we could not find the job",
    "this role is closed",
    "this listing has expired",
    "the requested job could not be found",
    "job has been removed",
    "this job posting is no longer available",
    "this requisition is closed",
    "job is closed",
    "position-not-available",
    "position no longer available"
]

BLOCKED_CHALLENGE_MARKERS = [
    "vercel security checkpoint",
    "the request could not be satisfied",
    "request blocked",
    "access denied",
    "attention required! | cloudflare",
    "security check to continue",
    "pardon our interruption",
]

class LinkChecker:
    def __init__(self, storage: Optional[JobStorage] = None, timeout: int = 10):
        self.storage = storage or JobStorage()
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update(HEADERS)

    def check_single_job(self, job: Job) -> Tuple[Job, bool, str]:
        """
        Tests whether a job's application URL is still live and actively accepting candidates.
        Returns: (job, is_alive, reason)
        """
        url = job.url
        if not url:
            return job, False, "Empty URL"

        # 0. Fast & reliable Greenhouse API check to avoid edge WAF rate-limiting
        if "greenhouse.io" in url:
            gh_match = re.search(r'greenhouse\.io/([^/]+)/jobs/(\d+)', url)
            if gh_match:
                slug, jid = gh_match.group(1), gh_match.group(2)
                api_url = f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs/{jid}"
                try:
                    gh_resp = self.session.get(api_url, timeout=self.timeout)
                    if gh_resp.status_code == 200:
                        return job, True, "Active (Greenhouse API 200)"
                    elif gh_resp.status_code in [404, 410]:
                        return job, False, f"Greenhouse job not found (HTTP {gh_resp.status_code})"
                except Exception:
                    pass

        # Meta careers verification via server-side redirect resolver (/jobs/{id}/)
        if "metacareers.com" in url:
            m = re.search(r'/(?:job_details|jobs)/(\d+)', url)
            if m:
                meta_id = m.group(1)
                meta_check_url = f"https://www.metacareers.com/jobs/{meta_id}/"
                try:
                    meta_resp = self.session.get(
                        meta_check_url,
                        headers={"User-Agent": "curl/8.5.0", "Accept": "*/*"},
                        timeout=self.timeout,
                        allow_redirects=True
                    )
                    if "position-not-available" in meta_resp.url or meta_resp.status_code in [404, 410]:
                        return job, False, "Meta position closed (position-not-available)"
                    elif meta_resp.status_code == 200:
                        return job, True, "Active (Meta 200)"
                except Exception:
                    pass

        # IBM careers verification (AWS WAF returns HTTP 202 challenge to headless clients)
        if "careers.ibm.com" in url:
            try:
                ibm_resp = self.session.get(url, timeout=self.timeout)
                if ibm_resp.status_code in [200, 202]:
                    return job, True, "Active (IBM Careers WAF/200)"
                elif ibm_resp.status_code in [404, 410]:
                    return job, False, f"IBM job not found (HTTP {ibm_resp.status_code})"
            except Exception:
                pass

        req_headers = None
        if "metacareers.com" in url:
            req_headers = {"User-Agent": "curl/8.5.0", "Accept": "*/*"}

        try:
            resp = self.session.get(url, headers=req_headers, timeout=self.timeout, allow_redirects=True)
            
            # 1. HTTP Status Check
            if resp.status_code in [404, 410]:
                return job, False, f"HTTP {resp.status_code} (Not Found)"
            elif resp.status_code in [401, 403]:
                return job, False, f"HTTP {resp.status_code} (Blocked / Forbidden)"
            elif resp.status_code in [406, 429]:
                return job, False, f"HTTP {resp.status_code} (Rate Limited / Challenge Blocked)"
            elif resp.status_code >= 500:
                return job, True, f"HTTP {resp.status_code} (Server error, keeping)"
            elif resp.status_code != 200:
                return job, False, f"HTTP {resp.status_code} (Inaccessible status)"

            final_url = resp.url.lower()
            
            # 2. Redirected to generic careers page check
            original_url_clean = url.split("?")[0].rstrip("/")
            final_url_clean = resp.url.split("?")[0].rstrip("/")
            if original_url_clean != final_url_clean:
                if any(final_url_clean.endswith(p) for p in ["/careers", "/jobs", "/search", "/en-us", "/all-jobs", "/careers/"]):
                    return job, False, f"Redirected to generic portal: {resp.url}"

            # 3. Content inspect for dead markers and challenge blocks
            content_sample = resp.text[:100000].lower()
            for marker in DEAD_MARKERS:
                if marker in content_sample:
                    return job, False, f"Closed marker found: '{marker}'"

            for b_marker in BLOCKED_CHALLENGE_MARKERS:
                if b_marker in content_sample:
                    return job, False, f"Security challenge/WAF block: '{b_marker}'"

            # 4. Greenhouse-specific checks
            if ("boards.greenhouse.io" in url or "job-boards.greenhouse.io" in url):
                if "job not found" in content_sample or "no longer available" in content_sample:
                    return job, False, "Greenhouse posting closed"

            return job, True, "Active (HTTP 200)"

        except requests.exceptions.Timeout:
            return job, True, "Timeout (kept as active)"
        except requests.exceptions.RequestException as e:
            if "NameResolutionError" in str(e) or "Failed to resolve" in str(e):
                return job, False, "Domain does not resolve"
            return job, True, f"Network error: {type(e).__name__}"

    def check_and_clean_jobs(self, jobs: List[Job], max_workers: int = 20, delete_dead: bool = False) -> Dict[str, Any]:
        """
        Concurrently checks links for given jobs.
        Updates storage for dead links (archives or deletes).
        """
        alive_count = 0
        dead_count = 0
        dead_jobs = []
        
        logger.info(f"Starting link validation for {len(jobs)} jobs with {max_workers} workers...")
        
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            future_to_job = {executor.submit(self.check_single_job, j): j for j in jobs}
            
            for future in as_completed(future_to_job):
                job = future_to_job[future]
                try:
                    checked_job, is_alive, reason = future.result()
                    if is_alive:
                        alive_count += 1
                    else:
                        dead_count += 1
                        dead_jobs.append((checked_job, reason))
                        logger.warning(f"❌ Dead Link: [{checked_job.company}] {checked_job.title} | {reason} | URL: {checked_job.url}")
                        
                        if delete_dead:
                            self.storage.delete_job(checked_job.id)
                        else:
                            self.storage.update_status(checked_job.id, "archived", notes=f"Dead link: {reason}")
                except Exception as e:
                    logger.error(f"Error checking job {job.id}: {e}")
                    alive_count += 1

        logger.info(f"Validation complete: {alive_count} active, {dead_count} dead/closed.")
        return {
            "total_checked": len(jobs),
            "alive": alive_count,
            "dead": dead_count,
            "dead_jobs": dead_jobs
        }
