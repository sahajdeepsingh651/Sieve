import re
import html
import logging
from typing import List
from bs4 import BeautifulSoup
from models import Job
from crawlers.base import BaseCrawler, CrawlError

logger = logging.getLogger(__name__)

AJAX = "https://www.vehant.com/wp-admin/admin-ajax.php"
PAGE = 9   # the site loads jobs nine at a time


class VehantCrawler(BaseCrawler):
    """Vehant Technologies (Noida): WordPress site; the careers page's 'Load more' button posts action=load_more."""
    LEGACY_PREFIX = "vehant"

    def _detail(self, url: str) -> str:
        soup = BeautifulSoup(self.request("GET", url, retries=1).text, "html.parser")
        for tag in soup(["script", "style", "nav", "header", "footer"]):
            tag.decompose()
        text = " ".join(soup.get_text(" ").split())
        start = text.find("Years of Experience")
        if start < 0:
            h1 = soup.find("h1")
            start = text.find(h1.get_text(" ", strip=True)) if h1 else 0
        end = text.find("Share this job", max(start, 0))
        return text[max(start, 0): end if end > 0 else max(start, 0) + 3000]

    def crawl(self) -> List[Job]:
        cards = {}
        for page in range(1, 40):
            resp = self.request("POST", AJAX, data={"action": "load_more", "page": page, "cat_id": "", "search_term": ""},
                                headers={"X-Requested-With": "XMLHttpRequest"})
            payload = self.parse_json(resp, expect=dict)
            if not payload.get("success"):
                if page == 1:    # cannot tell "no openings" from "ajax endpoint changed"
                    raise CrawlError(f"[{self.config.name}] Vehant load_more returned success=false on page 1")
                break
            boxes = BeautifulSoup(payload.get("data", ""), "html.parser").select(".job-box")
            for b in boxes:
                a, h4, h6 = b.select_one("a[href]"), b.select_one("h4"), b.select_one("h6")
                if not (a and h4):
                    continue
                cards[a["href"]] = (html.unescape(h4.get_text(" ", strip=True)),
                                    re.sub(r"^\s*Location:\s*", "", h6.get_text(" ", strip=True)) if h6 else "Noida")
            if len(boxes) < PAGE:
                break
        else:
            self.mark_incomplete("stopped at 39 pages")

        urls = list(cards)
        details = self.fetch_details(urls, lambda u: (self._detail(u) or None) if self.worth_details(*cards[u]) else None, workers=4)
        jobs = []
        for url, desc in zip(urls, details):
            title, loc = cards[url]
            slug = url.rstrip("/").split("/")[-1]
            jobs.append(Job(
                id=self.make_id(slug), company=self.config.name, title=title, url=url,
                location=f"{loc}, India", department="Engineering",
                description=desc, fallback_description=f"{title} at Vehant Technologies. Location: {loc}.",
            ))
        logger.info(f"[{self.config.name}] Successfully fetched {len(jobs)} jobs from Vehant.")
        return jobs
