import logging
from typing import List
from concurrent.futures import ThreadPoolExecutor, as_completed
from bs4 import BeautifulSoup
from models import Job
from crawlers.base import BaseCrawler

logger = logging.getLogger(__name__)

class AtlassianCrawler(BaseCrawler):
    def _fetch_description(self, url: str) -> str:
        try:
            resp = self.session.get(url, timeout=self.timeout)
            if resp.status_code == 200:
                soup = BeautifulSoup(resp.text, "html.parser")
                main = soup.find("main")
                if main:
                    return main.get_text(separator="\n", strip=True)
        except Exception as e:
            logger.debug(f"Failed to fetch Atlassian job details from {url}: {e}")
        return ""

    def crawl(self) -> List[Job]:
        url = self.config.endpoint_or_slug or "https://www.atlassian.com/company/careers/all-jobs"
        jobs: List[Job] = []
        
        try:
            resp = self.session.get(url, timeout=self.timeout)
            if resp.status_code != 200:
                raise RuntimeError(f"[{self.config.name}] Atlassian returned HTTP {resp.status_code}")
            
            soup = BeautifulSoup(resp.text, "html.parser")
            job_links = soup.find_all("a", href=lambda h: h and "/company/careers/details/" in h)
            
            raw_jobs = []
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
                
                raw_jobs.append({
                    "id": f"{self.config.name.lower()}_{job_id}",
                    "title": title,
                    "url": full_url,
                    "location": location,
                    "department": department,
                    "is_remote": is_remote
                })

            # Fetch detailed descriptions for India / relevant remote roles
            urls_to_fetch = {}
            for item in raw_jobs:
                loc_lower = item["location"].lower()
                if any(k in loc_lower for k in ["india", "bengaluru", "bangalore", "remote"]):
                    urls_to_fetch[item["id"]] = item["url"]

            logger.info(f"[{self.config.name}] Fetching detailed descriptions for {len(urls_to_fetch)} India/Remote postings...")
            descriptions = {}
            with ThreadPoolExecutor(max_workers=8) as executor:
                future_to_id = {executor.submit(self._fetch_description, url): jid for jid, url in urls_to_fetch.items()}
                for future in as_completed(future_to_id):
                    jid = future_to_id[future]
                    try:
                        desc = future.result()
                        if desc:
                            descriptions[jid] = desc
                    except Exception as e:
                        logger.debug(f"Error fetching description for {jid}: {e}")

            for item in raw_jobs:
                desc = descriptions.get(item["id"]) or f"{item['title']} at {self.config.name}. Department: {item['department']}. Location: {item['location']}"
                jobs.append(Job(
                    id=item["id"],
                    company=self.config.name,
                    title=item["title"],
                    url=item["url"],
                    location=item["location"],
                    department=item["department"],
                    description=desc,
                    is_remote=item["is_remote"]
                ))
                
            logger.info(f"[{self.config.name}] Successfully fetched {len(jobs)} jobs from Atlassian ({len(descriptions)} full descriptions).")
        except Exception as e:
            logger.error(f"[{self.config.name}] Error crawling Atlassian: {e}")
            raise
            
        return jobs
