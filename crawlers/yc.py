import re
import html
import json
import time
import logging
from typing import List
from models import Job
from crawlers.base import BaseCrawler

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
        raise RuntimeError("YC page data not found (layout changed?)")
    return json.loads(html.unescape(m.group(1)))["props"]


class YCCrawler(BaseCrawler):
    """Y Combinator startup jobs (ycombinator.com/jobs, the Work at a Startup board).
    Company on each job is the startup; the hiring manager (often a founder) goes into the description."""

    def crawl(self) -> List[Job]:
        postings = {}
        for path in PAGES:
            resp = self.request("GET", BASE + path)
            if resp.status_code != 200:
                logger.warning(f"[{self.config.name}] YC returned HTTP {resp.status_code} for {path}")
                continue
            for p in _page_props(resp.text).get("jobPostings", []):
                postings[p["id"]] = p
        if not postings:
            raise RuntimeError(f"[{self.config.name}] no YC listing page could be read")
            time.sleep(0.5)

        jobs = []
        for p in postings.values():
            title, loc = p.get("title", "").strip(), p.get("location") or "Unknown"
            desc_parts = [f"Minimum experience: {p['minExperience']}" if p.get("minExperience") else "",
                          f"{p.get('companyName')} ({p.get('companyBatchName')}): {p.get('companyOneLiner') or ''}",
                          "Skills: " + ", ".join(p.get("skills") or []) if p.get("skills") else ""]
            if self.worth_details(title, loc):
                try:
                    job = _page_props(self.request("GET", BASE + p["url"], retries=1).text).get("job") or {}
                    hm = job.get("hiringManager") or {}
                    if hm.get("first_name"):
                        desc_parts.append(f"Hiring manager: {hm.get('first_name')} {hm.get('last_name', '')}".strip())
                    desc_parts.append(job.get("description") or "")
                    time.sleep(0.3)
                except Exception as e:
                    logger.debug(f"[YC] detail {p['id']} failed: {e}")
            jobs.append(Job(
                id=f"yc_{p['id']}",
                company=p.get("companyName") or "YC startup",
                title=title,
                url=BASE + p["url"],
                location=loc,
                department=f"YC {p.get('companyBatchName') or ''}".strip(),
                description="\n\n".join(x for x in desc_parts if x),
                posted_at=None,
                is_remote="remote" in loc.lower(),
            ))
        logger.info(f"[{self.config.name}] Successfully fetched {len(jobs)} YC startup jobs.")
        return jobs
