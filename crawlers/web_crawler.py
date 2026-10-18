import os
import re
import time
import logging
import threading
import requests
from typing import List, Optional
from models import Job
from crawlers.base import BaseCrawler

logger = logging.getLogger(__name__)

# Rate limiter lock for Firecrawl API calls
_firecrawl_lock = threading.Lock()

class WebScraperCrawler(BaseCrawler):
    def __init__(self, config):
        super().__init__(config)
        self.firecrawl_key = os.getenv("FIRECRAWL_API_KEY", "REMOVED-FIRECRAWL-KEY")
        self.firecrawl_url = "https://api.firecrawl.dev/v1/scrape"

    def crawl(self) -> List[Job]:
        target_url = self.config.endpoint_or_slug
        markdown = self._fetch_content(target_url)
        if not markdown:
            logger.warning(f"[{self.config.name}] No markdown content fetched from {target_url}")
            return []
            
        jobs = self._extract_jobs(markdown)
        logger.info(f"[{self.config.name}] Successfully extracted {len(jobs)} jobs via WebScraper.")
        return jobs

    def _fetch_content(self, url: str) -> Optional[str]:
        # 1. Try Firecrawl first with rate limit protection
        if self.firecrawl_key:
            with _firecrawl_lock:
                try:
                    time.sleep(1.0)  # Gentle spacing between calls
                    resp = requests.post(
                        self.firecrawl_url,
                        headers={
                            "Authorization": f"Bearer {self.firecrawl_key}",
                            "Content-Type": "application/json"
                        },
                        json={"url": url, "formats": ["markdown"]},
                        timeout=35
                    )
                    if resp.status_code == 200:
                        data = resp.json()
                        md = data.get("data", {}).get("markdown")
                        if md:
                            return md
                except Exception as e:
                    logger.debug(f"[{self.config.name}] Firecrawl scrape failed: {e}, trying direct HTTP")

        # 2. Fallback to direct HTTP
        try:
            resp = self.session.get(url, timeout=self.timeout)
            if resp.status_code == 200:
                return resp.text
        except Exception as e:
            logger.error(f"[{self.config.name}] Direct HTTP fetch failed: {e}")
            
        return None

    def _extract_jobs(self, content: str) -> List[Job]:
        company = self.config.name
        jobs: List[Job] = []
        seen_urls = set()

        # Specific pattern matchers per company
        if company == "Confluent":
            matches = re.findall(r'\[([^\]]+)\]\((https?://careers\.confluent\.io/jobs/job/([a-zA-Z0-9_\-]+))\)', content)
            for raw_title, url, job_id in matches:
                title = self._clean_title(raw_title)
                if url not in seen_urls:
                    seen_urls.add(url)
                    jobs.append(self._create_job(job_id, title, url, "Multiple / Remote", "Engineering"))

        elif company == "Google":
            matches = re.findall(r'\[Learn more about ([^\]]+)\]\((https?://www\.google\.com/about/careers/applications/jobs/results/([0-9]+[^\?\)]*)[^\)]*)\)', content)
            for title, url, job_id in matches:
                clean_url = url.split("?")[0]
                if clean_url not in seen_urls:
                    seen_urls.add(clean_url)
                    jobs.append(self._create_job(job_id, self._clean_title(title), clean_url, "Global", "Engineering"))

        elif company == "Microsoft":
            matches = re.findall(r'\[([^\]]+)\]\((https?://apply\.careers\.microsoft\.com/careers/job/([0-9]+)[^\)]*)\)', content)
            for raw_title, url, job_id in matches:
                title = self._clean_title(raw_title)
                if url not in seen_urls and not any(k in title.lower() for k in ["cart", "privacy", "cookie", "login"]):
                    seen_urls.add(url)
                    jobs.append(self._create_job(job_id, title, url, "Global / Hybrid", "Software Engineering"))

        elif company == "Meta":
            matches = re.findall(r'\[([^\]]+)\]\((https?://www\.metacareers\.com/profile/job_details/([0-9]+)[^\)]*)\)', content)
            for raw_title, url, job_id in matches:
                title = self._clean_title(raw_title)
                if url not in seen_urls:
                    seen_urls.add(url)
                    jobs.append(self._create_job(job_id, title, url, "Global", "Software Engineering"))

        elif company == "Uber":
            matches = re.findall(r'\[([^\]]+)\]\((https?://jobs\.uber\.com/en/jobs/([0-9]+)/?)\)', content)
            for raw_title, url, job_id in matches:
                title = self._clean_title(raw_title)
                if url not in seen_urls:
                    seen_urls.add(url)
                    jobs.append(self._create_job(job_id, title, url, "Global", "Engineering"))

        elif company == "Zoho":
            matches = re.findall(r'\[([^\]]+)\]\((https?://careers\.zohocorp\.com/jobs/Careers/([0-9]+)/[^\?\)]+)[^\)]*\)', content)
            for raw_title, url, job_id in matches:
                title = self._clean_title(raw_title)
                if url not in seen_urls:
                    seen_urls.add(url)
                    jobs.append(self._create_job(job_id, title, url, "India / Global", "Engineering"))

        elif company == "Akamai":
            # Extract headings with titles and job numbers
            blocks = re.findall(r'-\s+([A-Z][a-zA-Z0-9\s\-\,\.\(\)\/]+)\n\s+-\s+Locations\n\s+([^\n]+)', content)
            for idx, (title, loc) in enumerate(blocks):
                clean_t = self._clean_title(title)
                if any(k in clean_t.lower() for k in ["engineer", "developer", "architect", "lead", "manager"]):
                    url = f"https://www.akamai.com/careers"
                    job_id = f"akamai_{idx}_{re.sub(r'[^a-zA-Z0-9]', '_', clean_t)[:30]}"
                    if job_id not in seen_urls:
                        seen_urls.add(job_id)
                        jobs.append(self._create_job(job_id, clean_t, url, loc.strip(), "Engineering"))

        elif company == "Flipkart":
            # Matches in TurboHire dashboard
            matches = re.findall(r'([A-Za-z0-9\s\-\,\/\.\(\)]+)\n\s*!\[\]\([^\)]+\)\s*\n\s*(FIPL-[0-9]+)\s*\n\s*([^\n]+)', content)
            for title, job_code, loc in matches:
                clean_t = self._clean_title(title)
                url = f"https://flipkart.turbohire.co/dashboardv2?orgId=4d757ba0-3d57-448a-b82c-238ed87ac90f&type=0"
                if job_code not in seen_urls:
                    seen_urls.add(job_code)
                    jobs.append(self._create_job(job_code, clean_t, url, loc.strip(), "Engineering"))

        elif company == "Walmart Global Tech":
            # Match software engineer roles
            matches = re.findall(r'([A-Za-z0-9\s\-\,\/\.\(\)]+)\n\s*([A-Za-z\s]+,\s*[A-Z]{2}[0-9\-]*)', content)
            for idx, (title, loc) in enumerate(matches):
                clean_t = self._clean_title(title)
                if any(k in clean_t.lower() for k in ["engineer", "developer", "architect", "data", "manager"]):
                    url = "https://careers.walmart.com/technology"
                    job_id = f"walmart_{idx}_{re.sub(r'[^a-zA-Z0-9]', '_', clean_t)[:20]}"
                    if job_id not in seen_urls:
                        seen_urls.add(job_id)
                        jobs.append(self._create_job(job_id, clean_t, url, loc.strip(), "Technology"))

        elif company == "HashiCorp":
            # IBM careers search results for hashicorp
            matches = re.findall(r'\[([^\]]+)\]\((https?://www\.ibm\.com/careers/[^\)]+)\)', content)
            for raw_title, url in matches:
                title = self._clean_title(raw_title)
                if "hashicorp" in title.lower() or "engineer" in title.lower():
                    if url not in seen_urls:
                        seen_urls.add(url)
                        jobs.append(self._create_job(url.split("/")[-1], title, url, "Global / Remote", "HashiCorp Business Unit"))

        # Fallback generic markdown link matcher if no specific matches found
        if not jobs:
            generic_matches = re.findall(r'\[([^\]]+)\]\((https?://[^\s\)]+(?:job|career|posting|position)[^\s\)]*)\)', content, re.I)
            for raw_title, url in generic_matches:
                title = self._clean_title(raw_title)
                if len(title) > 5 and not any(k in title.lower() for k in ["privacy", "cookie", "login", "terms"]):
                    if url not in seen_urls:
                        seen_urls.add(url)
                        job_id = re.sub(r'[^a-zA-Z0-9]', '_', url.split('/')[-1])[:40] or "job"
                        jobs.append(self._create_job(job_id, title, url, "Unknown", "Engineering"))

        return jobs

    def _clean_title(self, text: str) -> str:
        # Strip markdown bold/italics, newlines, escaped slashes
        clean = re.sub(r'[\*\#\_\[\]]', '', text)
        clean = clean.replace('\\n', ' ').replace('\\\\', ' ')
        lines = [l.strip() for l in clean.splitlines() if l.strip()]
        return lines[0] if lines else clean.strip()

    def _create_job(self, job_id: str, title: str, url: str, location: str, department: str) -> Job:
        is_remote = "remote" in location.lower() or "remote" in title.lower()
        return Job(
            id=f"{self.config.name.lower()}_{job_id}",
            company=self.config.name,
            title=title,
            url=url,
            location=location,
            department=department,
            description=f"{title} at {self.config.name}. Location: {location}. Department: {department}",
            is_remote=is_remote
        )
