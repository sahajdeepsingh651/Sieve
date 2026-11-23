import re
import html
import json
import time
import logging
from typing import List
from models import Job
from crawlers.base import BaseCrawler, CrawlError, CrawlTimeout

logger = logging.getLogger(__name__)

BASE = "https://www.ycombinator.com"
# Listing pages that can contain India-workable engineering roles.
# Each page returns only ~20-50 postings, so walk the role x city pages (53 -> ~160 unique postings, Nov 2026).
PAGES = ["/jobs/role/software-engineer/india", "/jobs/location/india", "/jobs/role/software-engineer/remote",
         "/jobs/role/backend-engineer/india", "/jobs/role/full-stack-engineer/india", "/jobs/role/machine-learning-engineer/india",
         "/jobs/role/software-engineer/bangalore", "/jobs/location/bangalore", "/jobs/role/software-engineer/hyderabad",
         "/jobs/role/software-engineer/mumbai", "/jobs/role/software-engineer/pune", "/jobs/role/software-engineer/delhi",
         "/jobs/role/software-engineer/gurgaon", "/jobs/location/remote", "/jobs/role/backend-engineer/remote",
         "/jobs/role/full-stack-engineer/remote", "/jobs/role/machine-learning-engineer/remote"]


def _page_props(text: str) -> dict:
    m = re.search(r'data-page="([^"]+)"', text)
    if not m:
        raise CrawlError("YC page data not found (layout changed?)")
    return json.loads(html.unescape(m.group(1)))["props"]


class YCCrawler(BaseCrawler):
    """Y Combinator startup jobs (ycombinator.com/jobs, the Work at a Startup board).
    Company on each job is the startup; the hiring manager (often a founder) goes into the description."""
    LEGACY_PREFIX = "yc"

    def crawl(self) -> List[Job]:
        postings = {}
        for i, path in enumerate(PAGES):
            if i:
                time.sleep(0.5)      # be polite between the listing pages
            try:
                resp = self.request("GET", BASE + path)
                if resp.status_code != 200:
                    raise CrawlError(f"HTTP {resp.status_code}")
                for p in _page_props(resp.text).get("jobPostings", []):
                    postings[p["id"]] = p
            except CrawlTimeout:
                raise
            except Exception as e:
                self.mark_incomplete(f"listing page {path} failed ({e})")
        if not postings:
            raise CrawlError(f"[{self.config.name}] no YC listing page could be read")

        plist = list(postings.values())

        def detail(p):
            title, loc = p.get("title", "").strip(), p.get("location") or "Unknown"
            if not self.worth_details(title, loc):
                return None
            return _page_props(self.request("GET", BASE + p["url"], retries=1).text).get("job") or {}

        details = self.fetch_details(plist, detail, workers=1, delay=0.3)

        jobs = []
        for p, job in zip(plist, details):
            title, loc = p.get("title", "").strip(), p.get("location") or "Unknown"
            desc_parts = [f"Minimum experience: {p['minExperience']}" if p.get("minExperience") else "",
                          f"{p.get('companyName')} ({p.get('companyBatchName')}): {p.get('companyOneLiner') or ''}",
                          "Skills: " + ", ".join(p.get("skills") or []) if p.get("skills") else ""]
            listing_text = "\n\n".join(x for x in desc_parts if x)
            description = None
            if job is not None:
                hm = job.get("hiringManager") or {}
                full = list(desc_parts)
                if hm.get("first_name"):
                    full.append(f"Hiring manager: {hm.get('first_name')} {hm.get('last_name', '')}".strip())
                full.append(job.get("description") or "")
                if job.get("description"):
                    description = "\n\n".join(x for x in full if x)
            jobs.append(Job(
                id=self.make_id(p['id']),
                company=p.get("companyName") or "YC startup",
                title=title,
                url=BASE + p["url"],
                location=loc,
                department=f"YC {p.get('companyBatchName') or ''}".strip(),
                description=description,
                fallback_description=listing_text,
                posted_at=None,
                is_remote="remote" in loc.lower(),
            ))
        logger.info(f"[{self.config.name}] Successfully fetched {len(jobs)} YC startup jobs.")
        return jobs
