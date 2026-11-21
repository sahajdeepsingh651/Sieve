import re
import json
import logging
from typing import List
from models import Job
from crawlers.base import BaseCrawler

logger = logging.getLogger(__name__)

RESULTS_URL = "https://www.google.com/about/careers/applications/jobs/results/"
DATA_RE = re.compile(r"AF_initDataCallback\(\{key: 'ds:1'.*?data:(.*?), sideChannel: \{\}\}\);", re.S)


def _slug(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")


class GoogleCrawler(BaseCrawler):
    """Google careers renders results server-side; the job list (with full descriptions)
    is embedded as JSON in the ds:1 AF_initDataCallback block. 20 jobs per page."""

    def crawl(self) -> List[Job]:
        query = self.config.additional_params.get("query", "software engineer")
        jobs: List[Job] = []
        page, total = 1, None
        while page <= 30:
            resp = self.request("GET", RESULTS_URL, params={"location": "India", "q": query, "page": page})
            if resp.status_code != 200:
                raise RuntimeError(f"[{self.config.name}] Google careers returned HTTP {resp.status_code}")
            m = DATA_RE.search(resp.text)
            if not m:
                raise RuntimeError(f"[{self.config.name}] job data block not found (page layout changed?)")
            data = json.loads(m.group(1))
            rows = data[0] or []
            total = data[2] if total is None else total
            for r in rows:
                jid, title = str(r[0]), r[1]
                locs = "; ".join(l[0] for l in (r[9] or []) if l and l[0])
                parts = [r[10][1] if r[10] else "", r[3][1] if r[3] else "", r[4][1] if r[4] else "", r[19][1] if r[19] else ""]
                jobs.append(Job(
                    id=f"google_{jid}",
                    company=self.config.name,
                    title=title,
                    url=f"{RESULTS_URL}{jid}-{_slug(title)}",
                    location=locs or "India",
                    department="Engineering",
                    description="\n".join(p for p in parts if p),
                    posted_at=None,
                ))
            if not rows or len(jobs) >= (total or 0):
                break
            page += 1
        logger.info(f"[{self.config.name}] Successfully fetched {len(jobs)} jobs from Google careers (total {total}).")
        return jobs
