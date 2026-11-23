import logging
from typing import List
from models import Job
from crawlers.base import BaseCrawler, to_iso_utc

logger = logging.getLogger(__name__)

MAX_POSITIONS = 1500


class EightfoldCrawler(BaseCrawler):
    """Eightfold PCSX API (Microsoft careers). endpoint_or_slug = site base, e.g. https://apply.careers.microsoft.com"""

    def crawl(self) -> List[Job]:
        base = self.config.endpoint_or_slug.rstrip("/")
        domain = self.config.additional_params.get("domain", "microsoft.com")

        def page(start):
            data = self.get_json(f"{base}/api/pcsx/search", expect=dict,
                                 params={"domain": domain, "query": "", "location": "India", "start": start})
            data = data.get("data") or {}
            return data.get("positions") or [], data.get("count", 0)

        positions, total = self.paginate(page, cap=MAX_POSITIONS)   # advances by page length

        def detail(p):
            if not self.worth_details(p.get("name", ""), "; ".join(p.get("locations") or [])):
                return None
            data = self.get_json(f"{base}/api/pcsx/position_details", retries=1,
                                 params={"position_id": p["id"], "domain": domain, "hl": "en"})
            return (data.get("data") or {}).get("jobDescription") or None

        descriptions = self.fetch_details(positions, detail, workers=6)

        jobs, seen = [], set()
        for p, desc in zip(positions, descriptions):
            if p["id"] in seen:
                continue
            seen.add(p["id"])
            jobs.append(Job(
                id=self.make_id(p["id"]),
                company=self.config.name,
                title=p.get("name", "").strip(),
                url=f"{base}{p.get('positionUrl') or '/careers/job/' + str(p['id'])}",
                location="; ".join(p.get("locations") or []) or "India",
                department=p.get("department") or "Engineering",
                description=desc,
                fallback_description=f"{p.get('name')} at {self.config.name}.",
                posted_at=to_iso_utc(p.get("postedTs")),
                is_remote=(p.get("workLocationOption") == "remote"),
            ))
        logger.info(f"[{self.config.name}] Successfully fetched {len(jobs)} jobs from Eightfold (total {total}).")
        return jobs
