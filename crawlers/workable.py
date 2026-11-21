import logging
from typing import List
from models import Job
from crawlers.base import BaseCrawler

logger = logging.getLogger(__name__)


class WorkableCrawler(BaseCrawler):
    """Workable public widget API. endpoint_or_slug = account slug (apply.workable.com/<slug>)."""

    def crawl(self) -> List[Job]:
        slug = self.config.endpoint_or_slug
        resp = self.request("GET", f"https://apply.workable.com/api/v1/widget/accounts/{slug}", params={"details": "true"})
        if resp.status_code != 200:
            raise RuntimeError(f"[{self.config.name}] Workable returned HTTP {resp.status_code}")
        jobs = []
        for item in resp.json().get("jobs", []):
            parts = [item.get("city"), item.get("state"), item.get("country")]
            location = ", ".join(p for p in parts if p) or "Unknown"
            remote = bool(item.get("telecommuting"))
            if remote and "remote" not in location.lower():
                location += " (Remote)"
            code = item.get("shortcode") or item.get("id")
            jobs.append(Job(
                id=f"{self.config.name.lower()}_{code}",
                company=self.config.name,
                title=(item.get("title") or "").strip(),
                url=item.get("url") or f"https://apply.workable.com/{slug}/j/{code}/",
                location=location,
                department=item.get("department") or "Engineering",
                description=item.get("description") or "",
                posted_at=item.get("published_on") or item.get("created_at"),
                is_remote=remote,
            ))
        logger.info(f"[{self.config.name}] Successfully fetched {len(jobs)} jobs from Workable.")
        return jobs
