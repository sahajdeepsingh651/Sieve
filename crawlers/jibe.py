import re
import logging
from typing import List
from models import Job
from crawlers.base import BaseCrawler, to_iso_utc

logger = logging.getLogger(__name__)
PAGE = 100
MAX_JOBS = 1500


class JibeCrawler(BaseCrawler):
    """iCIMS Jibe career sites (careers.amd.com ...). endpoint_or_slug = the site host. The JSON feed at /api/jobs
    carries full descriptions. additional_params.location filters server-side (default India)."""

    def crawl(self) -> List[Job]:
        host = self.config.endpoint_or_slug.replace("https://", "").rstrip("/")
        location = self.config.additional_params.get("location", "India")

        def page(offset):
            d = self.get_json(f"https://{host}/api/jobs", params={"location": location, "limit": PAGE, "page": offset // PAGE + 1}, expect=dict)
            return d.get("jobs", []), d.get("totalCount")

        raw, _ = self.paginate(page, cap=MAX_JOBS, step=PAGE)
        jobs, seen = [], set()
        for item in raw:
            j = item.get("data", item)
            rid = str(j.get("req_id") or j.get("slug") or "")
            if not rid or rid in seen:
                continue
            seen.add(rid)
            loc = j.get("full_location") or ", ".join(x for x in (j.get("city"), j.get("state"), j.get("country")) if x) or "Unknown"
            cats = j.get("categories") or []
            dept = (cats[0].get("name") if cats and isinstance(cats[0], dict) else None) or "Engineering"
            jobs.append(Job(
                id=self.make_id(rid),
                company=self.config.name,
                title=(j.get("title") or "").strip(),
                url=j.get("apply_url") or f"https://{host}/careers-home/jobs/{rid}",
                location=loc,
                department=dept,
                description="".join(x for x in (j.get("description"), j.get("responsibilities"), j.get("qualifications")) if x),
                posted_at=to_iso_utc(j.get("posted_date")),
                is_remote=bool(re.search(r"remote", loc + " " + str(j.get("location_type", "")), re.I)),
            ))
        logger.info(f"[{self.config.name}] Successfully fetched {len(jobs)} jobs from Jibe.")
        return jobs
