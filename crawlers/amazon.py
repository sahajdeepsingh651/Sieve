import logging
from typing import List
from models import Job
from crawlers.base import BaseCrawler

logger = logging.getLogger(__name__)

class AmazonCrawler(BaseCrawler):
    def crawl(self) -> List[Job]:
        url = "https://www.amazon.jobs/en/search.json?base_query=software&result_limit=50&sort=recent"
        jobs: List[Job] = []
        
        try:
            resp = self.session.get(url, timeout=self.timeout)
            if resp.status_code != 200:
                logger.warning(f"[{self.config.name}] Amazon returned HTTP {resp.status_code}")
                return jobs
            
            data = resp.json()
            raw_jobs = data.get("jobs", [])
            for item in raw_jobs:
                job_id = str(item.get("id_icims") or item.get("id"))
                title = item.get("title", "").strip()
                job_path = item.get("job_path", "")
                job_url = f"https://www.amazon.jobs{job_path}"
                
                city = item.get("city", "")
                country = item.get("country_code", "")
                loc_parts = [p for p in [city, country] if p]
                location = ", ".join(loc_parts) or "Unknown"
                
                department = item.get("job_category", "Software Development")
                description = (item.get("description") or "") + "\n" + (item.get("basic_qualifications") or "")
                posted_date = item.get("posted_date")
                
                is_remote = "remote" in location.lower() or "virtual" in location.lower() or "remote" in title.lower()
                
                jobs.append(Job(
                    id=f"{self.config.name.lower()}_{job_id}",
                    company=self.config.name,
                    title=title,
                    url=job_url,
                    location=location,
                    department=department,
                    description=description,
                    posted_at=posted_date,
                    is_remote=is_remote
                ))
            logger.info(f"[{self.config.name}] Successfully fetched {len(jobs)} jobs from Amazon.")
        except Exception as e:
            logger.error(f"[{self.config.name}] Error crawling Amazon: {e}")
            
        return jobs
