import time
import random
import logging
import threading
from typing import List
from bs4 import BeautifulSoup
from models import Job
from crawlers.base import BaseCrawler

logger = logging.getLogger(__name__)

SEARCH = "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"
POSTING = "https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{}"
MAX_PAGES = 10
# LinkedIn rate-limits the guest API hard (429 after ~2 quick calls). One lock serializes
# all LinkedIn-backed companies in a run, with a polite gap between calls.
_lock = threading.Lock()
GAP = 3.0


class LinkedInGuestCrawler(BaseCrawler):
    """LinkedIn public jobs API, filtered to one company (endpoint_or_slug = LinkedIn organization id)
    and India. Used for companies whose own career sites have no usable API (Meta, Flipkart, Zoho)."""

    def _get(self, url, **kw):
        time.sleep(GAP + random.random())
        return self.request("GET", url, retries=4, backoff=8.0, **kw)

    def crawl(self) -> List[Job]:
        org = self.config.endpoint_or_slug
        keywords = self.config.additional_params.get("keywords", "engineer")
        with _lock:
            cards = []
            for page in range(MAX_PAGES):
                resp = self._get(SEARCH, params={"keywords": keywords, "location": "India", "f_C": org, "start": page * 10})
                if resp.status_code != 200:
                    raise RuntimeError(f"[{self.config.name}] LinkedIn returned HTTP {resp.status_code}")
                found = BeautifulSoup(resp.text, "html.parser").select("div.base-search-card")
                cards.extend(found)
                if len(found) < 10:
                    break

            jobs, seen = [], set()
            for card in cards:
                jid = card.get("data-entity-urn", "").split(":")[-1]
                title_el = card.select_one(".base-search-card__title")
                link = card.select_one("a.base-card__full-link")
                if not jid or jid in seen or not title_el:
                    continue
                seen.add(jid)
                title = title_el.get_text(strip=True)
                loc_el = card.select_one(".job-search-card__location")
                location = loc_el.get_text(strip=True) if loc_el else "India"
                time_el = card.select_one("time")
                description = ""
                if self.worth_details(title, location):
                    try:
                        r = self._get(POSTING.format(jid))
                        body = BeautifulSoup(r.text, "html.parser").select_one(".show-more-less-html__markup")
                        description = str(body) if body else ""
                    except Exception as e:
                        logger.debug(f"[{self.config.name}] detail {jid} failed: {e}")
                jobs.append(Job(
                    id=f"{self.config.name.lower()}_li_{jid}",
                    company=self.config.name,
                    title=title,
                    url=(link["href"].split("?")[0] if link else f"https://www.linkedin.com/jobs/view/{jid}"),
                    location=location,
                    department="Engineering",
                    description=description or f"{title} at {self.config.name}. Location: {location}",
                    posted_at=time_el.get("datetime") if time_el else None,
                    is_remote="remote" in location.lower(),
                ))
        logger.info(f"[{self.config.name}] Successfully fetched {len(jobs)} jobs from LinkedIn (org {org}).")
        return jobs
