import logging
from typing import List
from models import Job
from crawlers.base import BaseCrawler

logger = logging.getLogger(__name__)

SEARCH = "https://www.amazon.jobs/en/search.json"
PAGE = 100


class AmazonCrawler(BaseCrawler):
    def crawl(self) -> List[Job]:
        query = self.config.additional_params.get("query", "software")
        jobs: List[Job] = []
        offset, total = 0, None
        while offset < 1500:
            resp = self.request("GET", SEARCH, params={
                "base_query": query, "normalized_country_code[]": "IND",
                "result_limit": PAGE, "offset": offset, "sort": "recent"})
            if resp.status_code != 200:
                raise RuntimeError(f"[{self.config.name}] Amazon returned HTTP {resp.status_code}")
            data = resp.json()
            total = data.get("hits", 0) if total is None else total
            page = data.get("jobs", [])
            for item in page:
                job_id = str(item.get("id_icims") or item.get("id"))
                title = item.get("title", "").strip()
                location = item.get("normalized_location") or item.get("location") or "India"
                description = "\n".join(filter(None, [
                    item.get("description"),
                    "Basic qualifications: " + item["basic_qualifications"] if item.get("basic_qualifications") else "",
                    "Preferred qualifications: " + item["preferred_qualifications"] if item.get("preferred_qualifications") else "",
                ]))
                jobs.append(Job(
                    id=f"{self.config.name.lower()}_{job_id}",
                    company=self.config.name,
                    title=title,
                    url=f"https://www.amazon.jobs{item.get('job_path', '')}",
                    location=location,
                    department=item.get("job_category", "Software Development"),
                    description=description,
                    posted_at=item.get("posted_date"),
                    is_remote="virtual" in location.lower() or "remote" in location.lower(),
                ))
            offset += PAGE
            if not page or offset >= total:
                break
        logger.info(f"[{self.config.name}] Successfully fetched {len(jobs)} India jobs from Amazon (total {total}).")
        return jobs
