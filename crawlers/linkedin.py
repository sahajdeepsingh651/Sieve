import time
import random
import logging
import threading
from typing import List
from bs4 import BeautifulSoup
from models import Job
from crawlers.base import BaseCrawler, CrawlError, CrawlHTTPError, CrawlTimeout, to_iso_utc

logger = logging.getLogger(__name__)

SEARCH = "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"
POSTING = "https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{}"
MAX_PAGES = 10
# LinkedIn rate-limits the guest API hard (429 after ~2 quick calls). One lock serializes
# all LinkedIn-backed companies in a run, with a polite gap between calls.
_lock = threading.Lock()
GAP = 3.0
DETAIL_MARGIN = 30.0       # stop fetching details when less than this is left of the company budget
_details_blocked_at = 0.0  # monotonic time of the first detail 429; details are skipped for the rest of the run
BLOCK_TTL = 1800.0


def _details_blocked() -> bool:
    return _details_blocked_at and time.monotonic() - _details_blocked_at < BLOCK_TTL


class LinkedInGuestCrawler(BaseCrawler):
    """LinkedIn public jobs API, filtered to one company (endpoint_or_slug = LinkedIn organization id)
    and India. Used for companies whose own career sites have no usable API (Meta, Flipkart, Zoho)."""

    def _get(self, url, retries=2, **kw):
        time.sleep(GAP + random.random())
        return self.request("GET", url, retries=retries, backoff=8.0, **kw)

    def _description(self, jid: str, title: str, location: str) -> str:
        """Detail text, or '' (engine keeps the stored one / uses the fallback). The first 429 stops all further
        detail calls in this run instead of sleeping through retries under the global lock."""
        global _details_blocked_at
        if _details_blocked() or self.time_left() < DETAIL_MARGIN or not self.worth_details(title, location):
            return ""
        try:
            r = self._get(POSTING.format(jid), retries=0)
            body = BeautifulSoup(r.text, "html.parser").select_one(".show-more-less-html__markup")
            return str(body) if body else ""
        except CrawlTimeout:
            raise
        except CrawlHTTPError as e:
            if e.status_code == 429:
                _details_blocked_at = time.monotonic()
                logger.warning(f"[{self.config.name}] LinkedIn rate-limited detail calls; skipping details for the rest of the run")
            return ""
        except Exception as e:
            logger.debug(f"[{self.config.name}] detail {jid} failed: {e}")
            return ""

    def crawl(self) -> List[Job]:
        org = self.config.endpoint_or_slug
        keywords = self.config.additional_params.get("keywords", "engineer")
        with _lock:     # the budget clock starts at the first request, i.e. after the lock is ours
            cards = []
            for page in range(MAX_PAGES):
                resp = self._get(SEARCH, params={"keywords": keywords, "location": "India", "f_C": org, "start": page * 10})
                if resp.status_code != 200:
                    raise CrawlHTTPError(resp.status_code, SEARCH, self.config.name)
                found = BeautifulSoup(resp.text, "html.parser").select("div.base-search-card")
                if page == 0 and not found:
                    raise CrawlError(f"[{self.config.name}] LinkedIn returned no job cards (blocked, or no results)")
                cards.extend(found)
                if len(found) < 10:
                    break
            else:
                self.mark_incomplete(f"stopped at {MAX_PAGES} pages ({len(cards)} cards)")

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
                description = self._description(jid, title, location)
                jobs.append(Job(
                    id=self.make_id(f"li_{jid}"),
                    company=self.config.name,
                    title=title,
                    url=(link["href"].split("?")[0] if link else f"https://www.linkedin.com/jobs/view/{jid}"),
                    location=location,
                    department="Engineering",
                    description=description or None,
                    fallback_description=f"{title} at {self.config.name}. Location: {location}",
                    posted_at=to_iso_utc(time_el.get("datetime") if time_el else None),
                    is_remote="remote" in location.lower(),
                ))
        logger.info(f"[{self.config.name}] Successfully fetched {len(jobs)} jobs from LinkedIn (org {org}).")
        return jobs
