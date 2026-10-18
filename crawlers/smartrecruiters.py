import logging
from typing import List
from models import Job
from crawlers.base import BaseCrawler

logger = logging.getLogger(__name__)

class SmartRecruitersCrawler(BaseCrawler):
    def crawl(self) -> List[Job]:
        company_slug = self.config.endpoint_or_slug
        url = f"https://api.smartrecruiters.com/v1/companies/{company_slug}/postings?limit=100"
        jobs: List[Job] = []
        
        try:
            resp = self.session.get(url, timeout=self.timeout)
            if resp.status_code != 200:
                logger.warning(f"[{self.config.name}] SmartRecruiters returned HTTP {resp.status_code}")
                return jobs
            
            data = resp.json()
            postings = data.get("content", [])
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
                
                jobs.append(Job(
                    id=f"{self.config.name.lower()}_{job_id}",
                    company=self.config.name,
                    title=name,
                    url=job_url,
                    location=location,
                    department=department,
                    description=f"{name} at {self.config.name}. Department: {department}. Reference: {ref_number}",
                    posted_at=released_date,
                    is_remote=is_remote
                ))
            logger.info(f"[{self.config.name}] Successfully fetched {len(jobs)} jobs from SmartRecruiters.")
        except Exception as e:
            logger.error(f"[{self.config.name}] Error crawling SmartRecruiters: {e}")
            
        return jobs
