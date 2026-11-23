import logging
from typing import List, Dict, Tuple
from concurrent.futures import ThreadPoolExecutor
from bs4 import BeautifulSoup
from models import Job
from crawlers.base import BaseCrawler, CrawlHTTPError, CrawlError

logger = logging.getLogger(__name__)

MAX_LISTED = 2000
PER_PAGE = 10   # Avature ignores larger jobRecordsPerPage values on this tenant


class AvatureCrawler(BaseCrawler):
    """Avature career sites (Deloitte's India offices of the US firm). endpoint_or_slug = the tenant base,
    e.g. https://usijobs.deloitte.com/en_US/careersUSI. Server-rendered result pages, paginated by jobOffset."""

    def _list(self, base: str, offset: int):
        resp = self.request("GET", f"{base}/SearchJobs/", params={"jobRecordsPerPage": PER_PAGE, "jobOffset": offset})
        if resp.status_code != 200:
            raise CrawlHTTPError(resp.status_code, base, self.config.name)
        return BeautifulSoup(resp.text, "html.parser").select("article.article--result")

    def _detail(self, url: str) -> str:
        soup = BeautifulSoup(self.request("GET", url, retries=1).text, "html.parser")
        body = soup.select_one("div.article__content") or soup.body
        return " ".join(body.get_text(" ").split()) if body else ""

    def legacy_id_prefix(self) -> str:
        return self.config.name.lower().split()[0]    # ids were built from the first word of the name

    def crawl(self) -> List[Job]:
        base = self.config.endpoint_or_slug.rstrip("/")
        first = self._list(base, 0)
        if not first:
            raise CrawlError(f"[{self.config.name}] no results on the first page (layout changed?)")
        total = int(first[0].get("data-total") or len(first))
        pages = {0: first}
        if total > MAX_LISTED:
            self.mark_incomplete(f"{total} listed, only the first {MAX_LISTED} are read")
        offsets = list(range(PER_PAGE, min(total, MAX_LISTED), PER_PAGE))
        with ThreadPoolExecutor(max_workers=4) as ex:
            for off, arts in zip(offsets, ex.map(lambda o: self._list(base, o), offsets)):
                pages[off] = arts

        cards: Dict[str, Tuple[str, str]] = {}
        for arts in pages.values():
            for a in arts:
                link = a.select_one("h3 a[href]") or a.select_one("a.link[href]")
                if not link:
                    continue
                spans = [s.get_text(" ", strip=True) for s in a.select(".article__header__text__subtitle span")]
                cards[link["href"]] = (" ".join(link.get_text(" ").split()), spans[-1] if spans else "India")

        urls = list(cards)
        details = self.fetch_details(urls, lambda u: (self._detail(u) or None) if self.worth_details(*cards[u]) else None, workers=6)
        jobs = []
        for url, desc in zip(urls, details):
            title, loc = cards[url]
            jobs.append(Job(
                id=self.make_id(url.rstrip('/').split('/')[-1]),
                company=self.config.name, title=title, url=url, location=loc, department="Deloitte US – India Offices",
                description=desc, fallback_description=f"{title} at {self.config.name}. Location: {loc}.",
            ))
        logger.info(f"[{self.config.name}] Successfully fetched {len(jobs)} jobs ({total} listed) from Avature.")
        return jobs
