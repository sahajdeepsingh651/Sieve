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

ALIVE, DEAD, UNKNOWN = "alive", "dead", "unknown"


class LinkChecker:
    def __init__(self, storage: Optional[JobStorage] = None, timeout: int = 10):
        self.storage = storage or JobStorage()
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update(HEADERS)

    def check_link(self, job: Job) -> Tuple[Job, str, str]:
        """Three-state check: returns (job, state, reason), state in ALIVE / DEAD / UNKNOWN.
        Only an explicit 'gone' signal (404/410, closed-posting text, redirect to the generic portal) is DEAD.
        Blocks (401/403/406/429, WAF pages), server errors, timeouts, DNS/network failures are UNKNOWN."""
        url = job.url
        if not url:
            return job, DEAD, "Empty URL"

        # Fast & reliable Greenhouse API check to avoid edge WAF rate-limiting
        if "greenhouse.io" in url:
            gh_match = re.search(r'greenhouse\.io/([^/]+)/jobs/(\d+)', url)
            if gh_match:
                api_url = f"https://boards-api.greenhouse.io/v1/boards/{gh_match.group(1)}/jobs/{gh_match.group(2)}"
                try:
                    gh_resp = self.session.get(api_url, timeout=self.timeout)
                    if gh_resp.status_code == 200:
                        return job, ALIVE, "Active (Greenhouse API 200)"
                    elif gh_resp.status_code in [404, 410]:
                        return job, DEAD, f"Greenhouse job not found (HTTP {gh_resp.status_code})"
                except Exception:
                    pass

        # Meta careers verification via server-side redirect resolver (/jobs/{id}/)
        if "metacareers.com" in url:
            m = re.search(r'/(?:job_details|jobs)/(\d+)', url)
            if m:
                try:
                    meta_resp = self.session.get(
                        f"https://www.metacareers.com/jobs/{m.group(1)}/",
                        headers={"User-Agent": "curl/8.5.0", "Accept": "*/*"},
                        timeout=self.timeout, allow_redirects=True)
                    if "position-not-available" in meta_resp.url or meta_resp.status_code in [404, 410]:
                        return job, DEAD, "Meta position closed (position-not-available)"
                    elif meta_resp.status_code == 200:
                        return job, ALIVE, "Active (Meta 200)"
                except Exception:
                    pass

        # IBM careers (AWS WAF answers HTTP 202 to headless clients: that is a challenge, not an answer)
        if "careers.ibm.com" in url:
            try:
                ibm_resp = self.session.get(url, timeout=self.timeout)
                if ibm_resp.status_code == 200:
                    return job, ALIVE, "Active (IBM Careers 200)"
                elif ibm_resp.status_code == 202:
                    return job, UNKNOWN, "IBM WAF challenge (HTTP 202)"
                elif ibm_resp.status_code in [404, 410]:
                    return job, DEAD, f"IBM job not found (HTTP {ibm_resp.status_code})"
            except Exception:
                pass

        req_headers = {"User-Agent": "curl/8.5.0", "Accept": "*/*"} if "metacareers.com" in url else None

        try:
            resp = self.session.get(url, headers=req_headers, timeout=self.timeout, allow_redirects=True)

            if resp.status_code in [404, 410]:
                return job, DEAD, f"HTTP {resp.status_code} (Not Found)"
            if resp.status_code in [401, 403, 406, 429]:
                return job, UNKNOWN, f"HTTP {resp.status_code} (blocked / rate limited, cannot tell)"
            if resp.status_code >= 500:
                return job, UNKNOWN, f"HTTP {resp.status_code} (server error)"
            if resp.status_code != 200:
                return job, UNKNOWN, f"HTTP {resp.status_code} (unexpected status)"

            # Redirected to generic careers page check
            original_url_clean = url.split("?")[0].rstrip("/")
            final_url_clean = resp.url.split("?")[0].rstrip("/")
            if original_url_clean != final_url_clean:
                if any(final_url_clean.endswith(p) for p in ["/careers", "/jobs", "/search", "/en-us", "/all-jobs", "/careers/"]):
                    return job, DEAD, f"Redirected to generic portal: {resp.url}"

            content_sample = resp.text[:100000].lower()
            # A WAF/challenge page says nothing about the job: decide that first.
            for b_marker in BLOCKED_CHALLENGE_MARKERS:
                if b_marker in content_sample:
                    return job, UNKNOWN, f"Security challenge/WAF block: '{b_marker}'"
            for marker in DEAD_MARKERS:
                if marker in content_sample:
                    return job, DEAD, f"Closed marker found: '{marker}'"

            if ("boards.greenhouse.io" in url or "job-boards.greenhouse.io" in url):
                if "job not found" in content_sample or "no longer available" in content_sample:
                    return job, DEAD, "Greenhouse posting closed"

            return job, ALIVE, "Active (HTTP 200)"

        except requests.exceptions.Timeout:
            return job, UNKNOWN, "Timeout"
        except requests.exceptions.RequestException as e:
            # A DNS failure looks the same when the laptop is offline, so it is not proof of a dead posting.
            return job, UNKNOWN, f"Network error: {type(e).__name__}"

    def check_single_job(self, job: Job) -> Tuple[Job, bool, str]:
        """Backward-compatible boolean form: False only when the link is definitely dead."""
        j, state, reason = self.check_link(job)
        return j, state != DEAD, reason

    def check_and_clean_jobs(self, jobs: List[Job], max_workers: int = 20, delete_dead: bool = False) -> Dict[str, Any]:
        """
        Concurrently checks links. Only jobs whose status is 'new' are examined or touched (pending / interviewing /
        offer / applied / archived are yours); only DEAD verdicts archive (or delete) and never on UNKNOWN.
        The write is an exact-id statement that re-checks status='new' at write time.
        """
        candidates = [j for j in jobs if j.status == "new"]
        skipped = len(jobs) - len(candidates)
        alive_count = dead_count = unknown_count = 0
        dead_jobs = []

        logger.info(f"Starting link validation for {len(candidates)} 'new' jobs ({skipped} others skipped) with {max_workers} workers...")

        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            future_to_job = {executor.submit(self.check_link, j): j for j in candidates}

            for future in as_completed(future_to_job):
                job = future_to_job[future]
                try:
                    checked_job, state, reason = future.result()
                except Exception as e:
                    logger.error(f"Error checking job {job.id}: {e}")
                    unknown_count += 1
                    continue
                if state == ALIVE:
                    alive_count += 1
                elif state == UNKNOWN:
                    unknown_count += 1
                    logger.info(f"Unknown: [{checked_job.company}] {checked_job.title} | {reason}")
                else:
                    dead_count += 1
                    dead_jobs.append((checked_job, reason))
                    logger.warning(f"Dead link: [{checked_job.company}] {checked_job.title} | {reason} | URL: {checked_job.url}")
                    if delete_dead:
                        self.storage.delete_if_new(checked_job.id)
                    else:
                        self.storage.archive_if_new(checked_job.id, f"Dead link: {reason}")

        logger.info(f"Validation complete: {alive_count} active, {dead_count} dead/closed, {unknown_count} unknown.")
        return {
            "total_checked": len(candidates),
            "alive": alive_count,
            "dead": dead_count,
            "unknown": unknown_count,
            "skipped_not_new": skipped,
            "dead_jobs": dead_jobs
        }
