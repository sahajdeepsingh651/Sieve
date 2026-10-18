import logging
from datetime import datetime
from typing import List
from models import Job
from crawlers.base import BaseCrawler

logger = logging.getLogger(__name__)

class LeverCrawler(BaseCrawler):
    def crawl(self) -> List[Job]:
        slug = self.config.endpoint_or_slug
        url = f"https://api.lever.co/v0/postings/{slug}?mode=json"
        jobs: List[Job] = []
        
        try:
            resp = self.session.get(url, timeout=self.timeout)
            if resp.status_code != 200:
                logger.warning(f"[{self.config.name}] Lever returned HTTP {resp.status_code}")
                return jobs
            
            postings = resp.json()
            if not isinstance(postings, list):
                return jobs
                
            for item in postings:
                job_id = item.get("id")
                title = item.get("text", "").strip()
                hosted_url = item.get("hostedUrl", "")
                
                cats = item.get("categories", {})
                location = cats.get("location", "Unknown")
                department = cats.get("team") or cats.get("department") or "Engineering"
                
                workplace_type = item.get("workplaceType", "").lower()
                is_remote = workplace_type == "remote" or "remote" in location.lower()
                
                created_at_ms = item.get("createdAt")
                posted_at = None
                if created_at_ms:
                    try:
                        posted_at = datetime.fromtimestamp(created_at_ms / 1000.0).isoformat()
                    except Exception:
                        pass
                
                description = item.get("descriptionPlain") or item.get("description") or ""
                
                jobs.append(Job(
                    id=f"{self.config.name.lower()}_{job_id}",
                    company=self.config.name,
                    title=title,
                    url=hosted_url,
                    location=location,
                    department=department,
                    description=description,
                    posted_at=posted_at,
                    is_remote=is_remote
                ))
            logger.info(f"[{self.config.name}] Successfully fetched {len(jobs)} jobs from Lever.")
        except Exception as e:
            logger.error(f"[{self.config.name}] Error crawling Lever: {e}")
            
        return jobs
