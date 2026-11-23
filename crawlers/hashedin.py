import json
import logging
from typing import List
from models import Job
from crawlers.base import BaseCrawler, CrawlError, to_iso_utc

logger = logging.getLogger(__name__)

FEEDS = ["experiencedJobs", "fresherJobs"]   # static JSON files behind hashedin.com/careers; fresher feed is often empty
BASE = "https://www.hashedin.com/data/careers/{}.json"


class HashedInCrawler(BaseCrawler):
    """HashedIn by Deloitte: the careers page renders from two static JSON feeds."""
    LEGACY_PREFIX = "hashedin"

    def crawl(self) -> List[Job]:
        jobs: List[Job] = []
        ok = 0
        for feed in FEEDS:
            resp = self.request("GET", BASE.format(feed))
            if resp.status_code != 200:
                self.mark_incomplete(f"feed {feed} returned HTTP {resp.status_code}")
                continue
            ok += 1
            body = resp.text.strip()
            if not body:          # an empty feed just means no openings of that kind right now
                continue
            try:
                items = json.loads(body)
            except ValueError as e:
                raise CrawlError(f"[{self.config.name}] feed {feed} is not JSON: {e}")
            for item in items:
                if (item.get("status") or "active").lower() != "active":
                    continue
                exp = item.get("experience") or ""
                jobs.append(Job(
                    id=self.make_id(item['id']),
                    company=self.config.name,
                    title=(item.get("title") or "").strip(),
                    url=item.get("detailedJdUrl") or "https://www.hashedin.com/careers/",
                    location=(item.get("location") or "").replace("/", "; ") or "India",
                    department="Digital product engineering",
                    description="\n".join(x for x in [f"Experience: {exp}" if exp else "", item.get("description") or ""] if x),
                    posted_at=to_iso_utc(item.get("lastUpdated")),
                ))
        if not ok:
            raise CrawlError(f"[{self.config.name}] no HashedIn feed responded")
        logger.info(f"[{self.config.name}] Successfully fetched {len(jobs)} jobs from HashedIn feeds.")
        return jobs
