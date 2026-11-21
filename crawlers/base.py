import re
import time
from functools import lru_cache
import logging
import requests
from abc import ABC, abstractmethod
from typing import List, Optional
from models import Job, CompanyConfig

logger = logging.getLogger(__name__)

INDIA_RE = re.compile(r"\bindia\b|\bind\b|bengaluru|bangalore|hyderabad|pune|mumbai|gurugram|gurgaon|noida|delhi|nashik|chennai|\bin\s*$", re.I)


@lru_cache(maxsize=1)
def _fetch_senior_details() -> bool:
    """Descriptions of senior-titled jobs are only worth fetching if the user's level could accept them."""
    from assist import prefs
    return prefs.derive(prefs.get_prefs()["years"])["allow_senior"]


class BaseCrawler(ABC):
    def __init__(self, config: CompanyConfig):
        self.config = config
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
            "Accept": "application/json, text/html, */*",
            "Accept-Language": "en-US,en;q=0.9"
        })
        self.timeout = 20

    @abstractmethod
    def crawl(self) -> List[Job]:
        """Fetch and return a list of standard Job objects."""
        pass

    def request(self, method: str, url: str, retries: int = 3, backoff: float = 2.0, **kwargs) -> requests.Response:
        """HTTP with retry on 429/5xx and connection errors. Raises on final failure."""
        kwargs.setdefault("timeout", self.timeout)
        last = None
        for attempt in range(retries + 1):
            try:
                resp = self.session.request(method, url, **kwargs)
                if resp.status_code != 429 and resp.status_code < 500:
                    return resp
                last = RuntimeError(f"HTTP {resp.status_code} from {url.split('?')[0]}")
                wait = float(resp.headers.get("Retry-After") or backoff * (2 ** attempt))
            except requests.RequestException as e:
                last, wait = e, backoff * (2 ** attempt)
            if attempt < retries:
                time.sleep(min(wait, 30))
        raise last

    @staticmethod
    def worth_details(title: str, location: str = "") -> bool:
        """Cheap pre-filter so crawlers only fetch full descriptions for jobs that could pass the matcher."""
        from analyzer.scorer import SENIOR_TITLE, INTERN_TITLE, ENGINEERING_TITLE
        if location and not INDIA_RE.search(location) and not re.search(r"remote|worldwide|apac|anywhere", location, re.I):
            return False
        if not _fetch_senior_details() and SENIOR_TITLE.search(title):
            return False
        return bool(ENGINEERING_TITLE.search(title)) and not INTERN_TITLE.search(title)

    def clean_text(self, text: Optional[str]) -> str:
        if not text:
            return ""
        return " ".join(text.split())
