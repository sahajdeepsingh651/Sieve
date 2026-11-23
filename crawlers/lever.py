import logging
from typing import List
from models import Job
from crawlers.base import BaseCrawler, to_iso_utc

logger = logging.getLogger(__name__)

class LeverCrawler(BaseCrawler):
    def crawl(self) -> List[Job]:
        slug = self.config.endpoint_or_slug
        url = f"https://api.lever.co/v0/postings/{slug}?mode=json"
        jobs: List[Job] = []
        postings = self.get_json(url, expect=list)
        for item in postings:
            job_id = item.get("id")
            title = (item.get("text") or "").strip()
            hosted_url = item.get("hostedUrl", "")

            cats = item.get("categories") or {}
            location = cats.get("location") or "Unknown"
            department = cats.get("team") or cats.get("department") or "Engineering"

            workplace_type = (item.get("workplaceType") or "").lower()
            is_remote = workplace_type == "remote" or "remote" in location.lower()

            description = item.get("descriptionPlain") or item.get("description") or ""

            jobs.append(Job(
                id=self.make_id(job_id),
                company=self.config.name,
                title=title,
                url=hosted_url,
                location=location,
                department=department,
                description=description,
                posted_at=to_iso_utc(item.get("createdAt")),
                is_remote=is_remote
            ))
        logger.info(f"[{self.config.name}] Successfully fetched {len(jobs)} jobs from Lever.")
        return jobs
