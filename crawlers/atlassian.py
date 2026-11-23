import logging
from typing import List
from bs4 import BeautifulSoup
from models import Job
from crawlers.base import BaseCrawler, CrawlError, CrawlHTTPError

logger = logging.getLogger(__name__)


class AtlassianCrawler(BaseCrawler):
    def _fetch_description(self, url: str) -> str:
        resp = self.request("GET", url)
        if resp.status_code == 200:
            main = BeautifulSoup(resp.text, "html.parser").find("main")
            if main:
                return main.get_text(separator="\n", strip=True)
        return ""

    def crawl(self) -> List[Job]:
        url = self.config.endpoint_or_slug or "https://www.atlassian.com/company/careers/all-jobs"
        resp = self.request("GET", url)
        if resp.status_code != 200:
            raise CrawlHTTPError(resp.status_code, url, self.config.name)

        soup = BeautifulSoup(resp.text, "html.parser")
        job_links = soup.find_all("a", href=lambda h: h and "/company/careers/details/" in h)
        if not job_links:
            raise CrawlError(f"[{self.config.name}] no job links on {url} (layout changed?)")

        raw_jobs = {}
        for a in job_links:
            href = a["href"]
            job_id = href.strip("/").split("/")[-1]
            title = a.get_text().strip()

            location = "Unknown"
            tr = a.find_parent("tr")
            if tr:
                tds = tr.find_all("td")
                if len(tds) >= 2:
                    location = tds[1].get_text().strip()

            department = "Engineering"
            section = a.find_parent("section") or a.find_parent("div")
            if section:
                h_tag = section.find_previous(["h2", "h3", "h4"])
                if h_tag:
                    department = h_tag.get_text().strip()

            raw_jobs[job_id] = {
                "id": self.make_id(job_id), "title": title,
                "url": f"https://www.atlassian.com{href}" if href.startswith("/") else href,
                "location": location, "department": department, "is_remote": "remote" in location.lower(),
            }
        raw_jobs = list(raw_jobs.values())

        # Fetch detailed descriptions for India / relevant remote roles
        wanted = [it for it in raw_jobs if any(k in it["location"].lower() for k in ["india", "bengaluru", "bangalore", "remote"])]
        logger.info(f"[{self.config.name}] Fetching detailed descriptions for {len(wanted)} India/Remote postings...")
        fetched = self.fetch_details(wanted, lambda it: self._fetch_description(it["url"]) or None, workers=8)
        descriptions = {it["id"]: d for it, d in zip(wanted, fetched) if d}

        jobs = [Job(
            id=item["id"], company=self.config.name, title=item["title"], url=item["url"],
            location=item["location"], department=item["department"],
            description=descriptions.get(item["id"]),
            fallback_description=f"{item['title']} at {self.config.name}. Department: {item['department']}. Location: {item['location']}",
            is_remote=item["is_remote"],
        ) for item in raw_jobs]
        logger.info(f"[{self.config.name}] Successfully fetched {len(jobs)} jobs from Atlassian ({len(descriptions)} full descriptions).")
        return jobs
