import logging
from typing import List
from models import Job
from crawlers.base import BaseCrawler, to_iso_utc

logger = logging.getLogger(__name__)


class AshbyCrawler(BaseCrawler):
    """Ashby public job board API. endpoint_or_slug = board slug (jobs.ashbyhq.com/<slug>)."""

    def crawl(self) -> List[Job]:
        slug = self.config.endpoint_or_slug
        data = self.get_json(f"https://api.ashbyhq.com/posting-api/job-board/{slug}",
                             params={"includeCompensation": "false"}, expect=dict, expect_key="jobs")
        jobs = []
        for item in data["jobs"]:
            if item.get("isListed") is False:
                continue
            country = ((item.get("address") or {}).get("postalAddress") or {}).get("addressCountry")
            locs = [item.get("location") or ""] + [l.get("location", "") for l in item.get("secondaryLocations") or []]
            location = "; ".join(l for l in locs if l) or "Unknown"
            if country and country.lower() not in location.lower():
                location += f", {country}"
            if item.get("isRemote") and "remote" not in location.lower():
                location += " (Remote)"
            jobs.append(Job(
                id=self.make_id(item['id']),
                company=self.config.name,
                title=item.get("title", "").strip(),
                url=item.get("jobUrl") or f"https://jobs.ashbyhq.com/{slug}/{item['id']}",
                location=location,
                department=item.get("department") or "Engineering",
                description=item.get("descriptionHtml") or item.get("descriptionPlain") or "",
                posted_at=to_iso_utc(item.get("publishedAt")),
                is_remote=bool(item.get("isRemote")),
            ))
        logger.info(f"[{self.config.name}] Successfully fetched {len(jobs)} jobs from Ashby.")
        return jobs
