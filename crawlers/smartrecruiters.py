import logging
from typing import List, Optional, Dict, Any
from concurrent.futures import ThreadPoolExecutor, as_completed
from models import Job
from crawlers.base import BaseCrawler

logger = logging.getLogger(__name__)

class SmartRecruitersCrawler(BaseCrawler):
    def _fetch_posting_detail(self, company_slug: str, job_id: str) -> Optional[Dict[str, Any]]:
        detail_url = f"https://api.smartrecruiters.com/v1/companies/{company_slug}/postings/{job_id}"
        try:
            r = self.session.get(detail_url, timeout=self.timeout)
            if r.status_code == 200:
                return r.json()
        except Exception:
            pass
        return None

    def crawl(self) -> List[Job]:
        company_slug = self.config.endpoint_or_slug
        url = f"https://api.smartrecruiters.com/v1/companies/{company_slug}/postings"
        jobs: List[Job] = []

        try:
            postings, offset, total = [], 0, None
            while offset < 2000:
                resp = self.request("GET", url, params={"limit": 100, "offset": offset})
                if resp.status_code != 200:
                    raise RuntimeError(f"[{self.config.name}] SmartRecruiters returned HTTP {resp.status_code}")
                data = resp.json()
                page = data.get("content", [])
                total = data.get("totalFound", 0) if total is None else total
                postings.extend(page)
                offset += 100
                if not page or offset >= total:
                    break
            logger.info(f"[{self.config.name}] Fetching full descriptions for {len(postings)} SmartRecruiters postings...")

            # Fetch detailed posting information concurrently
            details_map: Dict[str, Any] = {}
            with ThreadPoolExecutor(max_workers=10) as executor:
                future_to_id = {
                    executor.submit(self._fetch_posting_detail, company_slug, item.get("id")): item.get("id")
                    for item in postings if item.get("id") and self.worth_details(
                        item.get("name", ""), " ".join(filter(None, [(item.get("location") or {}).get("city"),
                                                                    (item.get("location") or {}).get("country")])))
                }
                for future in as_completed(future_to_id):
                    jid = future_to_id[future]
                    try:
                        detail = future.result()
                        if detail:
                            details_map[jid] = detail
                    except Exception:
                        pass

            for item in postings:
                job_id = item.get("id")
                name = item.get("name", "").strip()
                ref_number = item.get("refNumber", "")
                
                loc_obj = item.get("location", {})
                city = loc_obj.get("city", "")
                country = loc_obj.get("country", "")
                is_remote = loc_obj.get("remote", False)
                loc_parts = [p for p in [city, country] if p]
                location = ", ".join(loc_parts) or "Unknown"
                if is_remote:
                    location += " (Remote)"
                
                dept_obj = item.get("department", {})
                department = dept_obj.get("label", "Engineering") if isinstance(dept_obj, dict) else "Engineering"
                released_date = item.get("releasedDate")
                
                job_url = f"https://jobs.smartrecruiters.com/{company_slug}/{job_id}"
                
                detail = details_map.get(job_id, {})
                sections = detail.get("jobAd", {}).get("sections", {})
                job_desc = sections.get("jobDescription", {}).get("text", "")
                qual_desc = sections.get("qualifications", {}).get("text", "")
                info_desc = sections.get("additionalInformation", {}).get("text", "")
                
                full_desc_parts = [p for p in [job_desc, qual_desc, info_desc] if p]
                if full_desc_parts:
                    description = "\n\n".join(full_desc_parts)
                else:
                    description = f"{name} at {self.config.name}. Department: {department}. Reference: {ref_number}"

                jobs.append(Job(
                    id=f"{self.config.name.lower()}_{job_id}",
                    company=self.config.name,
                    title=name,
                    url=job_url,
                    location=location,
                    department=department,
                    description=description,
                    posted_at=released_date,
                    is_remote=is_remote
                ))
            logger.info(f"[{self.config.name}] Successfully fetched {len(jobs)} jobs from SmartRecruiters with full descriptions.")
        except Exception as e:
            logger.error(f"[{self.config.name}] Error crawling SmartRecruiters: {e}")
            raise
            
        return jobs
