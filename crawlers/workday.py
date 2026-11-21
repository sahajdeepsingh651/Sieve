import logging
from typing import List, Optional, Dict, Any
from concurrent.futures import ThreadPoolExecutor
from models import Job
from crawlers.base import BaseCrawler

logger = logging.getLogger(__name__)

PAGE_SIZE = 20     # Workday CXS rejects limit > 20 with HTTP 400
MAX_POSTINGS = 400


class WorkdayCrawler(BaseCrawler):
    def _fetch_workday_detail(self, detail_url: str) -> Optional[Dict[str, Any]]:
        try:
            r = self.session.get(detail_url, timeout=self.timeout)
            if r.status_code == 200:
                return r.json().get("jobPostingInfo", {})
        except Exception:
            pass
        return None

    def crawl(self) -> List[Job]:
        api_url = self.config.endpoint_or_slug
        base_url = self.config.additional_params.get("base_url", api_url.split("/wday/cxs/")[0])
        search = self.config.additional_params.get("search", "India")
        facets = self.config.additional_params.get("facets", {})
        headers = {"Content-Type": "application/json", "Accept": "application/json"}

        try:
            postings: List[Dict[str, Any]] = []
            offset, total = 0, None
            while offset < MAX_POSTINGS and (total is None or offset < total):
                payload = {"appliedFacets": facets, "limit": PAGE_SIZE, "offset": offset, "searchText": search}
                resp = self.request("POST", api_url, json=payload, headers=headers)
                if resp.history and any(k in resp.url for k in ("maintenance", "outage")):
                    # Workday takes whole data centres (wd1, wd5, ...) offline for scheduled maintenance and
                    # redirects every API call to an HTML page; say so instead of a JSON decode error.
                    raise RuntimeError(f"[{self.config.name}] Workday {api_url.split('.')[1]} is down for maintenance ({resp.url})")
                if resp.status_code != 200:
                    raise RuntimeError(f"[{self.config.name}] Workday returned HTTP {resp.status_code}")
                if "json" not in resp.headers.get("content-type", ""):
                    raise RuntimeError(f"[{self.config.name}] Workday returned {resp.headers.get('content-type')} instead of JSON")
                data = resp.json()
                page = data.get("jobPostings", [])
                if total is None:
                    total = data.get("total", 0)
                if not page:
                    break
                postings.extend(page)
                offset += PAGE_SIZE

            logger.info(f"[{self.config.name}] Fetching details for {len(postings)} Workday postings...")
            detail_prefix = api_url.split("/jobs")[0]
            paths = [p.get("externalPath", "") for p in postings]
            with ThreadPoolExecutor(max_workers=10) as executor:
                details = dict(zip(paths, executor.map(
                    lambda p: self._fetch_workday_detail(f"{detail_prefix}{p['externalPath']}")
                    if p.get("externalPath") and self.worth_details(p.get("title", "")) else None, postings)))

            jobs: List[Job] = []
            for item in postings:
                title = item.get("title", "").strip()
                external_path = item.get("externalPath", "")
                job_url = f"{base_url}{external_path}" if external_path.startswith("/") else f"{base_url}/{external_path}"
                job_id = external_path.strip("/").split("/")[-1] if external_path else title
                info = details.get(external_path) or {}

                locs = [info.get("location")] + list(info.get("additionalLocations") or [])
                locations = "; ".join(l for l in locs if l) or item.get("locationsText", "Unknown")
                bullet_fields = item.get("bulletFields", [])
                description = info.get("jobDescription") or f"Job at {self.config.name}: {title}."

                jobs.append(Job(
                    id=f"{self.config.name.lower()}_{job_id}",
                    company=self.config.name,
                    title=title,
                    url=info.get("externalUrl") or job_url,
                    location=locations,
                    department=bullet_fields[0] if bullet_fields else "Engineering",
                    description=description,
                    posted_at=info.get("startDate") or item.get("postedOn", "")
                ))
            logger.info(f"[{self.config.name}] Successfully fetched {len(jobs)} jobs from Workday (search={search!r}).")
            return jobs
        except Exception as e:
            logger.error(f"[{self.config.name}] Error crawling Workday: {e}")
            raise
