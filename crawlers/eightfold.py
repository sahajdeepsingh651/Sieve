import logging
from datetime import datetime
from typing import List
from concurrent.futures import ThreadPoolExecutor
from models import Job
from crawlers.base import BaseCrawler

logger = logging.getLogger(__name__)


class EightfoldCrawler(BaseCrawler):
    """Eightfold PCSX API (Microsoft careers). endpoint_or_slug = site base, e.g. https://apply.careers.microsoft.com"""

    def crawl(self) -> List[Job]:
        base = self.config.endpoint_or_slug.rstrip("/")
        domain = self.config.additional_params.get("domain", "microsoft.com")
        positions, start, total = [], 0, None
        while start < 1500:
            resp = self.request("GET", f"{base}/api/pcsx/search",
                                params={"domain": domain, "query": "", "location": "India", "start": start})
            if resp.status_code != 200:
                raise RuntimeError(f"[{self.config.name}] Eightfold returned HTTP {resp.status_code}")
            data = resp.json().get("data") or {}
            page = data.get("positions") or []
            total = data.get("count", 0) if total is None else total
            positions.extend(page)
            start += len(page)
            if not page or start >= total:
                break

        def detail(p):
            if not self.worth_details(p.get("name", ""), "; ".join(p.get("locations") or [])):
                return ""
            try:
                r = self.request("GET", f"{base}/api/pcsx/position_details",
                                 params={"position_id": p["id"], "domain": domain, "hl": "en"}, retries=1)
                return (r.json().get("data") or {}).get("jobDescription") or ""
            except Exception:
                return ""

        with ThreadPoolExecutor(max_workers=6) as ex:
            descriptions = list(ex.map(detail, positions))

        jobs = []
        for p, desc in zip(positions, descriptions):
            ts = p.get("postedTs")
            jobs.append(Job(
                id=f"{self.config.name.lower()}_{p['id']}",
                company=self.config.name,
                title=p.get("name", "").strip(),
                url=f"{base}{p.get('positionUrl') or '/careers/job/' + str(p['id'])}",
                location="; ".join(p.get("locations") or []) or "India",
                department=p.get("department") or "Engineering",
                description=desc or f"{p.get('name')} at {self.config.name}.",
                posted_at=datetime.fromtimestamp(ts).isoformat() if ts else None,
                is_remote=(p.get("workLocationOption") == "remote"),
            ))
        logger.info(f"[{self.config.name}] Successfully fetched {len(jobs)} jobs from Eightfold (total {total}).")
        return jobs
