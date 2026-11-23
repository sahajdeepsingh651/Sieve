import re
import logging
from typing import List, Optional, Dict, Any
from models import Job
from crawlers.base import BaseCrawler, to_iso_utc

logger = logging.getLogger(__name__)

PAGE_SIZE = 20     # Workday CXS rejects limit > 20 with HTTP 400
MAX_POSTINGS = 400  # beyond this the crawl is flagged incomplete (jobs not seen are then not closed)
_MULTI_LOC = re.compile(r"^\s*\d+\s+locations?\s*$", re.I)


def _location_hint(item: Dict[str, Any]) -> str:
    """locationsText for worth_details(). '3 Locations' says nothing about where, so treat it as unknown."""
    txt = item.get("locationsText") or ""
    return "" if _MULTI_LOC.match(txt) else txt


class WorkdayCrawler(BaseCrawler):
    def _fetch_workday_detail(self, detail_url: str) -> Optional[Dict[str, Any]]:
        r = self.request("GET", detail_url)
        if r.status_code == 200:
            return r.json().get("jobPostingInfo", {})
        return None

    def crawl(self) -> List[Job]:
        api_url = self.config.endpoint_or_slug
        base_url = self.config.additional_params.get("base_url", api_url.split("/wday/cxs/")[0])
        search = self.config.additional_params.get("search", "India")
        facets = self.config.additional_params.get("facets", {})
        headers = {"Content-Type": "application/json", "Accept": "application/json"}

        def page(offset):
            payload = {"appliedFacets": facets, "limit": PAGE_SIZE, "offset": offset, "searchText": search}
            data = self.get_json(api_url, method="POST", json=payload, headers=headers, expect=dict)
            # Workday only reports `total` on the first page (later pages say 0).
            return data.get("jobPostings", []), (data.get("total", 0) if offset == 0 else None)

        raw, _total = self.paginate(page, cap=MAX_POSTINGS, step=PAGE_SIZE)
        postings, seen = [], set()
        for p in raw:      # unsorted paging can repeat a posting
            key = p.get("externalPath") or p.get("title")
            if key not in seen:
                seen.add(key)
                postings.append(p)

        logger.info(f"[{self.config.name}] Fetching details for {len(postings)} Workday postings...")
        detail_prefix = api_url.split("/jobs")[0]
        details = self.fetch_details(
            postings,
            lambda p: self._fetch_workday_detail(f"{detail_prefix}{p['externalPath']}")
            if p.get("externalPath") and self.worth_details(p.get("title", ""), _location_hint(p)) else None,
            workers=10)

        jobs: List[Job] = []
        for item, info in zip(postings, details):
            title = item.get("title", "").strip()
            external_path = item.get("externalPath", "")
            job_url = f"{base_url}{external_path}" if external_path.startswith("/") else f"{base_url}/{external_path}"
            job_id = external_path.strip("/").split("/")[-1] if external_path else title
            info = info or {}

            locs = [info.get("location")] + list(info.get("additionalLocations") or [])
            locations = "; ".join(l for l in locs if l) or item.get("locationsText", "Unknown")
            bullet_fields = item.get("bulletFields", [])

            jobs.append(Job(
                id=self.make_id(job_id),
                company=self.config.name,
                title=title,
                url=info.get("externalUrl") or job_url,
                location=locations,
                department=bullet_fields[0] if bullet_fields else "Engineering",
                description=info.get("jobDescription") or None,
                fallback_description=f"Job at {self.config.name}: {title}.",
                posted_at=to_iso_utc(info.get("startDate") or item.get("postedOn")),
            ))
        logger.info(f"[{self.config.name}] Successfully fetched {len(jobs)} jobs from Workday (search={search!r}).")
        return jobs
