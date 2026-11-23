import re
import json
import time
import random
import logging
from typing import List
from models import Job
from crawlers.base import BaseCrawler, CrawlError, CrawlTimeout, to_iso_utc

logger = logging.getLogger(__name__)

BASE = "https://wellfound.com"
ROLES = ["software-engineer", "backend-engineer", "devops-engineer"]
CITIES = ["bangalore", "pune", "hyderabad", "mumbai", "new-delhi", "gurgaon", "noida"]
MAX_PAGES = 4


class WellfoundCrawler(BaseCrawler):
    """Wellfound (AngelList Talent) role/city pages. Listings with full descriptions are server-rendered
    into __NEXT_DATA__ (Apollo cache). Company on each job is the startup. The MAX_PAGES depth per role/city page is
    the intended window of this board, so it does not make the crawl 'incomplete'; failed pages do."""
    LEGACY_PREFIX = "wellfound"

    def _page(self, path: str, page: int):
        time.sleep(1.0 + random.random())
        resp = self.request("GET", BASE + path, params={"page": page} if page > 1 else None)
        if resp.status_code != 200:
            raise CrawlError(f"HTTP {resp.status_code} for {path}")
        m = re.search(r'id="__NEXT_DATA__"[^>]*>(.*?)</script>', resp.text, re.S)
        if not m:
            raise CrawlError(f"no __NEXT_DATA__ on {path} (bot challenge?)")
        return json.loads(m.group(1))["props"]["pageProps"]["apolloState"]["data"]

    def crawl(self) -> List[Job]:
        paths = [f"/role/l/{r}/{c}" for r in ROLES for c in CITIES] + [f"/role/r/{r}" for r in ROLES]
        listings, owner, failures = {}, {}, 0
        for path in paths:
            for page in range(1, MAX_PAGES + 1):
                try:
                    data = self._page(path, page)
                except CrawlTimeout:
                    raise
                except Exception as e:
                    failures += 1
                    logger.debug(f"[Wellfound] {path} p{page}: {e}")
                    break
                found = 0
                for key, v in data.items():
                    if key.startswith("JobListingSearchResult:"):
                        if v["id"] not in listings:
                            found += 1
                        listings[v["id"]] = v
                    elif key.startswith("StartupResult:"):
                        for ref in v.get("highlightedJobListings") or []:
                            owner[ref.get("__ref", "").split(":")[-1]] = v
                if found == 0:
                    break
        if failures:
            self.mark_incomplete(f"{failures} listing page(s) failed")
        if not listings:
            raise CrawlError(f"[{self.config.name}] no listings on any page ({failures} failed); likely a bot challenge")

        jobs = []
        for jid, v in listings.items():
            st = owner.get(jid, {})
            locs = list(v.get("locationNames") or [])
            remote = bool(v.get("remote"))
            if remote:
                accepted = v.get("acceptedRemoteLocationNames") or []
                # An empty accepted-locations list may just mean "not filled in", not "worldwide".
                locs.append("Remote" + (f" ({', '.join(accepted)})" if accepted else " (unspecified)"))
            location = "; ".join(locs) or "Unknown"
            if locs and not re.search(r"remote|india", location, re.I) and any(
                    c in location.lower() for c in ["bengaluru", "bangalore", "pune", "hyderabad", "mumbai", "delhi", "gurgaon", "gurugram", "noida"]):
                location += ", India"
            yoe = v.get("yearsExperienceMin")
            desc = "\n\n".join(x for x in [
                f"Minimum experience: {yoe} years" if yoe is not None else "",
                f"{st.get('name', '')}: {st.get('highConcept') or ''}" if st else "",
                f"Compensation: {v['compensation']}" if v.get("compensation") else "",
                v.get("description") or "",
            ] if x)
            ts = v.get("liveStartAt")
            jobs.append(Job(
                id=self.make_id(jid),
                company=st.get("name") or "Wellfound startup",
                title=(v.get("title") or "").strip(),
                url=f"{BASE}/jobs/{jid}-{v.get('slug') or 'job'}",
                location=location,
                department="Startup (Wellfound)",
                description=desc,
                posted_at=to_iso_utc(int(ts)) if ts else None,
                is_remote=remote,
            ))
        logger.info(f"[{self.config.name}] Successfully fetched {len(jobs)} startup jobs from Wellfound ({failures} pages failed).")
        return jobs
