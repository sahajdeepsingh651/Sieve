import re
import logging
from typing import List
from models import Job
from crawlers.base import BaseCrawler

logger = logging.getLogger(__name__)
GUID = re.compile(r"/ats/documents/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})/")


class KekaCrawler(BaseCrawler):
    """Keka Hire career portals (<slug>.keka.com/careers). endpoint_or_slug = the subdomain.
    The portal's job feed is keyed by an organisation GUID that appears in the portal page itself."""

    def crawl(self) -> List[Job]:
        slug = self.config.endpoint_or_slug
        base = f"https://{slug}.keka.com/careers"
        m = GUID.search(self.request("GET", base + "/").text)
        if not m:
            info = self.request("GET", base + "/api/organization/default/careerportalinfo")
            m = GUID.search(info.text) if info.status_code == 200 else None
        if not m:
            raise RuntimeError(f"[{self.config.name}] Keka portal id not found on {base}/")
        resp = self.request("GET", f"{base}/api/embedjobs/default/active/{m.group(1)}")
        if resp.status_code != 200:
            raise RuntimeError(f"[{self.config.name}] Keka returned HTTP {resp.status_code}")
        jobs = []
        for item in resp.json() or []:
            locs = []
            for l in item.get("jobLocations") or []:
                parts = [l.get("city") or l.get("name"), l.get("state"), l.get("countryName")]
                locs.append(", ".join(p for p in parts if p))
            location = "; ".join(x for x in locs if x) or "Unknown"
            remote = bool(re.search(r"remote", location + " " + str(item.get("jobType", "")), re.I))
            exp = (item.get("experience") or "").strip()
            desc = (f"<p>Experience: {exp}</p>" if exp else "") + (item.get("description") or "")
            jobs.append(Job(
                id=f"{self.config.name.lower()}_{item['id']}",
                company=self.config.name,
                title=(item.get("title") or "").strip(),
                url=f"{base}/jobdetails/{item['id']}",
                location=location,
                department=item.get("departmentName") or "Engineering",
                description=desc,
                posted_at=item.get("publishedOn"),
                is_remote=remote,
            ))
        logger.info(f"[{self.config.name}] Successfully fetched {len(jobs)} jobs from Keka.")
        return jobs
