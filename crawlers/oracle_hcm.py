import logging
from typing import List
from models import Job
from crawlers.base import BaseCrawler, INDIA_RE, to_iso_utc

logger = logging.getLogger(__name__)

PAGE = 25
MAX_REQS = 3000


class OracleHCMCrawler(BaseCrawler):
    """Oracle Recruiting Cloud (Uber, Akamai). endpoint_or_slug = https://<host>.fa.ocs.oraclecloud.com,
    additional_params.site = site number. Lists everything, keeps India postings, then fetches details.
    (The finder does support a selectedLocationsFacet filter, but it needs per-tenant location ids that the config
    does not carry, so filtering stays client-side.)"""

    def crawl(self) -> List[Job]:
        host = self.config.endpoint_or_slug.rstrip("/")
        site = self.config.additional_params["site"]
        api = f"{host}/hcmRestApi/resources/latest"

        def page(offset):
            data = self.get_json(f"{api}/recruitingCEJobRequisitions", expect=dict, params={
                "onlyData": "true", "expand": "requisitionList.secondaryLocations",
                "finder": f"findReqs;siteNumber={site},limit={PAGE},offset={offset},sortBy=POSTING_DATES_DESC"})
            item = (data.get("items") or [{}])[0]
            return item.get("requisitionList") or [], item.get("TotalJobsCount", 0)

        reqs, total = self.paginate(page, cap=MAX_REQS, step=PAGE)

        def locations(r):
            locs = [r.get("PrimaryLocation") or ""] + [l.get("Name", "") for l in r.get("secondaryLocations") or []]
            return "; ".join(l for l in locs if l)

        seen, india = set(), []
        for r in reqs:
            if r["Id"] not in seen and INDIA_RE.search(locations(r)):
                seen.add(r["Id"])
                india.append(r)

        def detail(r):
            if not self.worth_details(r.get("Title", "")):
                return None
            d = self.get_json(f"{api}/recruitingCEJobRequisitionDetails", retries=1, params={
                "expand": "all", "onlyData": "true",
                "finder": f'ById;Id="{r["Id"]}",siteNumber={site}'})["items"][0]
            return "\n".join(filter(None, [d.get("ExternalDescriptionStr"), d.get("ExternalResponsibilitiesStr"),
                                           d.get("ExternalQualificationsStr")])) or None

        descriptions = self.fetch_details(india, detail, workers=6)

        jobs = [Job(
            id=self.make_id(r['Id']),
            company=self.config.name,
            title=r.get("Title", "").strip(),
            url=f"{host}/hcmUI/CandidateExperience/en/sites/{site}/job/{r['Id']}",
            location=locations(r),
            department=r.get("JobFamily") or "Engineering",
            description=desc,
            fallback_description=f"{r.get('Title')} at {self.config.name}.",
            posted_at=to_iso_utc(r.get("PostedDate")),
            is_remote="remote" in (r.get("WorkplaceType") or "").lower(),
        ) for r, desc in zip(india, descriptions)]
        logger.info(f"[{self.config.name}] Successfully fetched {len(jobs)} India jobs from Oracle HCM ({total} total).")
        return jobs
