import logging
from typing import List
from models import Job
from crawlers.base import BaseCrawler, to_iso_utc

logger = logging.getLogger(__name__)

SEARCH = "https://www.amazon.jobs/en/search.json"
PAGE = 100
MAX_JOBS = 1500


class AmazonCrawler(BaseCrawler):
    def crawl(self) -> List[Job]:
        query = self.config.additional_params.get("query", "software")

        def page(offset):
            data = self.get_json(SEARCH, expect=dict, params={
                "base_query": query, "normalized_country_code[]": "IND",
                "result_limit": PAGE, "offset": offset, "sort": "recent"})
            return data.get("jobs", []), data.get("hits", 0)

        items, total = self.paginate(page, cap=MAX_JOBS, step=PAGE)
        jobs = {}
        for item in items:
            job_id = str(item.get("id_icims") or item.get("id"))
            title = item.get("title", "").strip()
            location = item.get("normalized_location") or item.get("location") or "India"
            description = "\n".join(filter(None, [
                item.get("description"),
                "Basic qualifications: " + item["basic_qualifications"] if item.get("basic_qualifications") else "",
                "Preferred qualifications: " + item["preferred_qualifications"] if item.get("preferred_qualifications") else "",
            ]))
            jobs[job_id] = Job(
                id=self.make_id(job_id),
                company=self.config.name,
                title=title,
                url=f"https://www.amazon.jobs{item.get('job_path', '')}",
                location=location,
                department=item.get("job_category", "Software Development"),
                description=description,
                posted_at=to_iso_utc(item.get("posted_date")),
                is_remote="virtual" in location.lower() or "remote" in location.lower(),
            )
        logger.info(f"[{self.config.name}] Successfully fetched {len(jobs)} India jobs from Amazon (total {total}).")
        return list(jobs.values())
