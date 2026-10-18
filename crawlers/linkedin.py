import logging
from typing import List
from bs4 import BeautifulSoup
from models import Job
from crawlers.base import BaseCrawler

logger = logging.getLogger(__name__)

class LinkedInGuestCrawler(BaseCrawler):
    def crawl(self) -> List[Job]:
        company_id = self.config.endpoint_or_slug or "1337"
        jobs: List[Job] = []
        
        # We can query recent software engineering roles
        url = f"https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search?keywords=Software%20Engineer&f_C={company_id}&start=0"
        
        try:
            resp = self.session.get(url, timeout=self.timeout)
            if resp.status_code != 200:
                logger.warning(f"[{self.config.name}] LinkedIn returned HTTP {resp.status_code}")
                return jobs
                
            soup = BeautifulSoup(resp.text, "html.parser")
            cards = soup.find_all("li")
            
            for card in cards:
                title_elem = card.find(["h3", "h4"], class_=lambda c: c and "title" in c)
                link_elem = card.find("a", class_=lambda c: c and "full-link" in c) or card.find("a", href=True)
                loc_elem = card.find(["span", "div"], class_=lambda c: c and "location" in c)
                time_elem = card.find("time")
                
                if not title_elem or not link_elem:
                    continue
                    
                title = title_elem.get_text().strip()
                raw_url = link_elem["href"].split("?")[0]
                location = loc_elem.get_text().strip() if loc_elem else "Unknown"
                posted_at = time_elem.get("datetime") if time_elem else None
                
                job_id = raw_url.rstrip("/").split("-")[-1]
                is_remote = "remote" in location.lower() or "remote" in title.lower()
                
                jobs.append(Job(
                    id=f"{self.config.name.lower()}_{job_id}",
                    company=self.config.name,
                    title=title,
                    url=raw_url,
                    location=location,
                    department="Engineering",
                    description=f"{title} at {self.config.name}. Location: {location}",
                    posted_at=posted_at,
                    is_remote=is_remote
                ))
                
            logger.info(f"[{self.config.name}] Successfully fetched {len(jobs)} jobs from LinkedIn.")
        except Exception as e:
            logger.error(f"[{self.config.name}] Error crawling LinkedIn: {e}")
            
        return jobs
