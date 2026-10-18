import logging
from typing import List
from models import Job
from crawlers.base import BaseCrawler

logger = logging.getLogger(__name__)

class GreenhouseCrawler(BaseCrawler):
    def crawl(self) -> List[Job]:
        slug = self.config.endpoint_or_slug
        url = f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true"
        jobs: List[Job] = []
        try:
            resp = self.session.get(url, timeout=self.timeout)
            if resp.status_code != 200:
                logger.warning(f"[{self.config.name}] Greenhouse returned HTTP {resp.status_code}")
                return jobs
            
            data = resp.json()
            raw_jobs = data.get("jobs", [])
            for item in raw_jobs:
                job_id = str(item.get("id"))
                title = item.get("title", "").strip()
                job_url = item.get("absolute_url") or f"https://boards.greenhouse.io/{slug}/jobs/{job_id}"
                
                loc = item.get("location", {})
                location_name = loc.get("name", "Unknown") if isinstance(loc, dict) else str(loc)
                
                dept_names = [d.get("name") for d in item.get("departments", []) if d.get("name")]
                department = ", ".join(dept_names) if dept_names else "Engineering"
                
                content = item.get("content", "") or ""
                posted_at = item.get("updated_at")
                
                jobs.append(Job(
                    id=f"{self.config.name.lower()}_{job_id}",
                    company=self.config.name,
                    title=title,
                    url=job_url,
                    location=location_name,
                    department=department,
                    description=content,
                    posted_at=posted_at
                ))
            logger.info(f"[{self.config.name}] Successfully fetched {len(jobs)} jobs from Greenhouse.")
        except Exception as e:
            logger.error(f"[{self.config.name}] Error crawling Greenhouse: {e}")
        return jobs
