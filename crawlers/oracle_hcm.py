import logging
from typing import List
from concurrent.futures import ThreadPoolExecutor
from models import Job
from crawlers.base import BaseCrawler, INDIA_RE

logger = logging.getLogger(__name__)

PAGE = 25


class OracleHCMCrawler(BaseCrawler):
    """Oracle Recruiting Cloud (Uber, Akamai). endpoint_or_slug = https://<host>.fa.ocs.oraclecloud.com,
    additional_params.site = site number. Lists everything, keeps India postings, then fetches details."""

    def crawl(self) -> List[Job]:
        host = self.config.endpoint_or_slug.rstrip("/")
        site = self.config.additional_params["site"]
        api = f"{host}/hcmRestApi/resources/latest"
        reqs, offset, total = [], 0, None
        while offset < 3000:
            resp = self.request("GET", f"{api}/recruitingCEJobRequisitions", params={
                "onlyData": "true", "expand": "requisitionList.secondaryLocations",
                "finder": f"findReqs;siteNumber={site},limit={PAGE},offset={offset},sortBy=POSTING_DATES_DESC"})
            if resp.status_code != 200:
                raise RuntimeError(f"[{self.config.name}] Oracle HCM returned HTTP {resp.status_code}")
            item = (resp.json().get("items") or [{}])[0]
            page = item.get("requisitionList") or []
            total = item.get("TotalJobsCount", 0) if total is None else total
            reqs.extend(page)
            offset += PAGE
            if not page or offset >= total:
                break

        def locations(r):
            locs = [r.get("PrimaryLocation") or ""] + [l.get("Name", "") for l in r.get("secondaryLocations") or []]
            return "; ".join(l for l in locs if l)

        india = [r for r in reqs if INDIA_RE.search(locations(r))]

        def detail(r):
            if not self.worth_details(r.get("Title", "")):
                return ""
            try:
                d = self.request("GET", f"{api}/recruitingCEJobRequisitionDetails", retries=1, params={
                    "expand": "all", "onlyData": "true",
                    "finder": f'ById;Id="{r["Id"]}",siteNumber={site}'}).json()["items"][0]
                return "\n".join(filter(None, [d.get("ExternalDescriptionStr"), d.get("ExternalResponsibilitiesStr"),
                                               d.get("ExternalQualificationsStr")]))
            except Exception:
                return ""

        with ThreadPoolExecutor(max_workers=6) as ex:
            descriptions = list(ex.map(detail, india))

        jobs = [Job(
            id=f"{self.config.name.lower()}_{r['Id']}",
            company=self.config.name,
            title=r.get("Title", "").strip(),
            url=f"{host}/hcmUI/CandidateExperience/en/sites/{site}/job/{r['Id']}",
            location=locations(r),
            department=r.get("JobFamily") or "Engineering",
            description=desc or f"{r.get('Title')} at {self.config.name}.",
            posted_at=r.get("PostedDate"),
            is_remote="remote" in (r.get("WorkplaceType") or "").lower(),
        ) for r, desc in zip(india, descriptions)]
        logger.info(f"[{self.config.name}] Successfully fetched {len(jobs)} India jobs from Oracle HCM ({total} total).")
        return jobs
