import logging
from typing import List
from models import Job
from crawlers.base import BaseCrawler

logger = logging.getLogger(__name__)

class WorkdayCrawler(BaseCrawler):
    def crawl(self) -> List[Job]:
        api_url = self.config.endpoint_or_slug
        base_url = self.config.additional_params.get("base_url", api_url.split("/wday/cxs/")[0])
        jobs: List[Job] = []
        
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json"
        }
        payload = {
            "appliedFacets": {},
            "limit": 20,
            "offset": 0,
            "searchText": ""
        }
        
        try:
            resp = self.session.post(api_url, json=payload, headers=headers, timeout=self.timeout)
            if resp.status_code != 200:
                logger.warning(f"[{self.config.name}] Workday returned HTTP {resp.status_code}")
                return jobs
            
            data = resp.json()
            postings = data.get("jobPostings", [])
            for item in postings:
                title = item.get("title", "").strip()
                external_path = item.get("externalPath", "")
                job_url = f"{base_url}{external_path}" if external_path.startswith("/") else f"{base_url}/{external_path}"
                
                # generate id from external path or title
                job_id = external_path.strip("/").split("/")[-1] if external_path else title
                locations = item.get("locationsText", "Unknown")
                bullet_fields = item.get("bulletFields", [])
                department = bullet_fields[0] if bullet_fields else "Engineering"
                posted_on = item.get("postedOn", "")
                
                jobs.append(Job(
                    id=f"{self.config.name.lower()}_{job_id}",
                    company=self.config.name,
                    title=title,
                    url=job_url,
                    location=locations,
                    department=department,
                    description=f"Job at {self.config.name}: {title}. Location: {locations}. Posted: {posted_on}",
                    posted_at=posted_on
                ))
            logger.info(f"[{self.config.name}] Successfully fetched {len(jobs)} jobs from Workday.")
        except Exception as e:
            logger.error(f"[{self.config.name}] Error crawling Workday: {e}")
            
        return jobs
