import logging
from typing import List
from bs4 import BeautifulSoup
from models import Job
from crawlers.base import BaseCrawler

logger = logging.getLogger(__name__)

class AtlassianCrawler(BaseCrawler):
    def crawl(self) -> List[Job]:
        url = self.config.endpoint_or_slug or "https://www.atlassian.com/company/careers/all-jobs"
        jobs: List[Job] = []
        
        try:
            resp = self.session.get(url, timeout=self.timeout)
            if resp.status_code != 200:
                logger.warning(f"[{self.config.name}] Atlassian returned HTTP {resp.status_code}")
                return jobs
            
            soup = BeautifulSoup(resp.text, "html.parser")
            job_links = soup.find_all("a", href=lambda h: h and "/company/careers/details/" in h)
            
            for a in job_links:
                href = a["href"]
                job_id = href.strip("/").split("/")[-1]
                title = a.get_text().strip()
                
                # Check table row for location
                location = "Unknown"
                tr = a.find_parent("tr")
                if tr:
                    tds = tr.find_all("td")
                    if len(tds) >= 2:
                        location = tds[1].get_text().strip()
                
                # Find department from nearest preceding heading or section
                department = "Engineering"
                section = a.find_parent("section") or a.find_parent("div")
                if section:
                    h_tag = section.find_previous(["h2", "h3", "h4"])
                    if h_tag:
                        department = h_tag.get_text().strip()
                
                full_url = f"https://www.atlassian.com{href}" if href.startswith("/") else href
                is_remote = "remote" in location.lower()
                
                jobs.append(Job(
                    id=f"{self.config.name.lower()}_{job_id}",
                    company=self.config.name,
                    title=title,
                    url=full_url,
                    location=location,
                    department=department,
                    description=f"{title} at {self.config.name}. Department: {department}. Location: {location}",
                    is_remote=is_remote
                ))
                
            logger.info(f"[{self.config.name}] Successfully fetched {len(jobs)} jobs from Atlassian.")
        except Exception as e:
            logger.error(f"[{self.config.name}] Error crawling Atlassian: {e}")
            
        return jobs
