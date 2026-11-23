import logging
from typing import List, Optional, Dict, Any
from models import Job
from crawlers.base import BaseCrawler, to_iso_utc

logger = logging.getLogger(__name__)

MAX_POSTINGS = 2000


class SmartRecruitersCrawler(BaseCrawler):
    def _fetch_posting_detail(self, company_slug: str, job_id: str) -> Optional[Dict[str, Any]]:
        r = self.request("GET", f"https://api.smartrecruiters.com/v1/companies/{company_slug}/postings/{job_id}")
        return r.json() if r.status_code == 200 else None

    def crawl(self) -> List[Job]:
        company_slug = self.config.endpoint_or_slug
        url = f"https://api.smartrecruiters.com/v1/companies/{company_slug}/postings"

        def page(offset):
            data = self.get_json(url, params={"limit": 100, "offset": offset}, expect=dict)
            return data.get("content", []), data.get("totalFound", 0)

        postings, _total = self.paginate(page, cap=MAX_POSTINGS, step=100)
        logger.info(f"[{self.config.name}] Fetching full descriptions for {len(postings)} SmartRecruiters postings...")

        def want(item):
            loc = item.get("location") or {}
            return bool(item.get("id")) and self.worth_details(
                item.get("name", ""), " ".join(filter(None, [loc.get("city"), loc.get("country")])))

        details = self.fetch_details(
            postings, lambda it: self._fetch_posting_detail(company_slug, it["id"]) if want(it) else None, workers=10)

        jobs: List[Job] = []
        for item, detail in zip(postings, details):
            job_id = item.get("id")
            name = item.get("name", "").strip()
            ref_number = item.get("refNumber", "")

            loc_obj = item.get("location") or {}
            loc_parts = [p for p in [loc_obj.get("city", ""), loc_obj.get("country", "")] if p]
            location = ", ".join(loc_parts) or "Unknown"
            is_remote = loc_obj.get("remote", False)
            if is_remote:
                location += " (Remote)"

            dept_obj = item.get("department", {})
            department = dept_obj.get("label", "Engineering") if isinstance(dept_obj, dict) else "Engineering"

            sections = ((detail or {}).get("jobAd") or {}).get("sections", {})
            full_desc_parts = [p for p in (
                (sections.get("jobDescription") or {}).get("text", ""),
                (sections.get("qualifications") or {}).get("text", ""),
                (sections.get("additionalInformation") or {}).get("text", "")) if p]

            jobs.append(Job(
                id=self.make_id(job_id),
                company=self.config.name,
                title=name,
                url=f"https://jobs.smartrecruiters.com/{company_slug}/{job_id}",
                location=location,
                department=department,
                description="\n\n".join(full_desc_parts) or None,
                fallback_description=f"{name} at {self.config.name}. Department: {department}. Reference: {ref_number}",
                posted_at=to_iso_utc(item.get("releasedDate")),
                is_remote=is_remote
            ))
        logger.info(f"[{self.config.name}] Successfully fetched {len(jobs)} jobs from SmartRecruiters.")
        return jobs
