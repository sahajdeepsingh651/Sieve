import re
import time
import hashlib
import logging
import math
import threading
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from functools import lru_cache
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, List, Optional, Sequence, Tuple

import requests
from abc import ABC, abstractmethod
from models import Job, CompanyConfig

logger = logging.getLogger(__name__)

INDIA_RE = re.compile(r"\bindia\b|\bind\b|bengaluru|bangalore|hyderabad|pune|mumbai|gurugram|gurgaon|noida|delhi|nashik|chennai|\bin\s*$", re.I)

MAX_RETRY_WAIT = 60.0   # never sleep longer than this between retries, whatever Retry-After says


# ------------------------------------------------------------------ errors
class CrawlError(RuntimeError):
    """A crawl failed (HTTP error, bot challenge, unparsable response). The engine logs it once."""


class CrawlHTTPError(CrawlError):
    def __init__(self, status_code: int, url: str, name: str = ""):
        self.status_code = status_code
        super().__init__(f"{'[' + name + '] ' if name else ''}HTTP {status_code} from {url.split('?')[0]}")


class CrawlTimeout(CrawlError):
    """The company's wall-clock budget ran out. Never swallowed by detail fetchers."""


# ------------------------------------------------------------------ helpers
def parse_retry_after(value: Optional[str], default: float, cap: float = MAX_RETRY_WAIT) -> float:
    """Retry-After is delta-seconds OR an HTTP-date. Anything unusable falls back to `default`; always capped."""
    if value:
        v = str(value).strip()
        secs: Optional[float]
        try:
            secs = float(v)
        except ValueError:
            try:
                when = parsedate_to_datetime(v)
                if when.tzinfo is None:
                    when = when.replace(tzinfo=timezone.utc)
                secs = (when - datetime.now(timezone.utc)).total_seconds()
            except (TypeError, ValueError, IndexError):
                secs = None
        if secs is not None and not math.isnan(secs) and secs > 0:
            return min(secs, cap)
    return min(default, cap)


_TEXT_FORMATS = ("%B %d, %Y", "%b %d, %Y", "%d %B %Y", "%d %b %Y", "%Y/%m/%d", "%B %d %Y")
_REL_RE = re.compile(r"posted\s+(\d+)\s*(\+)?\s*days?\s+ago", re.I)


def to_iso_utc(value: Any, now: Optional[datetime] = None) -> Optional[str]:
    """Normalise whatever a job board gives as a date to ISO-8601 UTC ('2026-10-16T00:00:00+00:00'), or None
    when it is unknown/unparsable. Handles epoch seconds/milliseconds, ISO strings (naive = UTC), RFC 2822,
    'October 16, 2026', and Workday's 'Posted Today/Yesterday/N Days Ago'. 'Posted 30+ Days Ago' is None:
    it is a bound, not a date. Never returns display text."""
    if value is None or isinstance(value, bool):
        return None
    dt: Optional[datetime] = None
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, (int, float)):
        dt = _from_epoch(float(value))
    elif isinstance(value, str):
        s = " ".join(value.split())
        if not s:
            return None
        if re.fullmatch(r"\d{9,13}(\.\d+)?", s):
            dt = _from_epoch(float(s))
        else:
            dt = _parse_text_date(s, now or datetime.now(timezone.utc))
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat()


def _from_epoch(x: float) -> Optional[datetime]:
    if x > 1e11:     # milliseconds
        x /= 1000.0
    try:
        dt = datetime.fromtimestamp(x, tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None
    return dt if 2000 <= dt.year <= 2100 else None


def _parse_text_date(s: str, now: datetime) -> Optional[datetime]:
    low = s.lower()
    if low.startswith("posted"):
        today = now.astimezone(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        if "today" in low:
            return today
        if "yesterday" in low:
            return today - timedelta(days=1)
        m = _REL_RE.search(s)
        if m and not m.group(2):
            return today - timedelta(days=int(m.group(1)))
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        pass
    for fmt in _TEXT_FORMATS:
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    try:
        return parsedate_to_datetime(s)
    except (TypeError, ValueError, IndexError):
        return None


@lru_cache(maxsize=1)
def _fetch_senior_details() -> bool:
    """Descriptions of senior-titled jobs are only worth fetching if the user's level could accept them."""
    from assist import prefs
    return prefs.derive(prefs.get_prefs()["years"])["allow_senior"]


# Legacy id prefixes. Job ids are f"{prefix}_{raw}" and carry user state (status, notes, applications), so the ids
# of every company configured before make_id() existed MUST NOT change. Those companies (by name) keep the old
# display-name-derived prefix; companies added later get a prefix derived from crawler_type + endpoint (+ query),
# which survives renaming the company. To rename a legacy company without re-inserting its jobs, pin its old
# prefix in config: additional_params={"id_prefix": "<old name lowercased>"}.
_LEGACY_NAME_IDS = frozenset(n.lower() for n in """
Cloudflare|Confluent|Datadog|Google|Microsoft|Amazon / AWS|Meta|Atlassian|NVIDIA|Grafana Labs|MongoDB|Cockroach Labs|
Elastic|Red Hat|Canonical|GitLab|Uber|LinkedIn|Cisco|Arista Networks|Akamai|PhonePe|Razorpay|Meesho|Flipkart|BrowserStack|
Postman|Zoho|Walmart Global Tech|IBM|HashiCorp|Databricks|Stripe|Rubrik|Pure Storage|Zscaler|Okta|Netskope|Fivetran|Harness|
Twilio|New Relic|Coinbase|Sumo Logic|Samsara|Chainguard|Snowflake|Sarvam AI|Atlan|Supabase|PostHog|CRED|Paytm|YC Startups|
Wellfound|Infosys|Deloitte India (US offices)|HashedIn by Deloitte|Vehant Technologies|NatWest Group|Hevo Data|Zeta|Sigmoid|
BitGo|Anyscale|Together AI|ClickHouse|Cerebras|Turing|Yugabyte|Starburst|SingleStore|StarTree|Druva|Nebius|Sardine|SigNoz|
Writer|Render|Replit|Baseten|ElevenLabs|Linear|Alchemy|Coder|Dremio|Hightouch|Slice|Pinecone|Temporal|Cresta|Observe.AI|
Tailscale|Fireworks AI|Cohere|PlanetScale|Lightning AI|Railway|Prefect|HighRadius|Emergent|Instawork|InMobi|Glance|CloudSEK|
Zenoti|Commvault|TrueFoundry|Groww|Agoda|Sourcegraph|Ema|Plane|Kong|Smallest.ai|Composio|Navi|Giga|Sentry|MindTickle|FamPay|
Fi Money|Pocket FM|Porter|Zomato (Eternal)|Freshworks|Swiggy|Zepto|Fynd|Zluri|GoKwik|SurveySparrow|Jupiter|Signzy|Kuku FM|
LambdaTest|Zuddl|Skit.ai|WebEngage|CARS24|Shopflo|Open Financial|Writesonic
""".replace("\n", "").split("|") if n.strip())


class BaseCrawler(ABC):
    # Crawlers whose ids never used the display name set this (e.g. Google -> "google_<id>").
    LEGACY_PREFIX: Optional[str] = None

    def __init__(self, config: CompanyConfig):
        self.config = config
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
            "Accept": "application/json, text/html, */*",
            "Accept-Language": "en-US,en;q=0.9"
        })
        self.timeout = 20
        # complete=False means the listing may not cover everything the board has (cap hit, page failed).
        # Detail-fetch failures do NOT affect it. The engine then saves what it saw but does not close unseen jobs.
        self.complete = True
        self.incomplete_reasons: List[str] = []
        # Wall-clock budget (seconds) set by the engine; the clock starts at the first request.
        self.budget: Optional[float] = None
        self._deadline: Optional[float] = None
        self._lock = threading.Lock()

    @abstractmethod
    def crawl(self) -> List[Job]:
        """Fetch and return a list of standard Job objects. Raise on failure; an empty list means the board
        was read fine and is genuinely empty."""
        pass

    # ---- state
    def mark_incomplete(self, reason: str):
        with self._lock:
            self.complete = False
            if reason not in self.incomplete_reasons:
                self.incomplete_reasons.append(reason)
        logger.warning(f"[{self.config.name}] incomplete listing: {reason}")

    @property
    def incomplete_note(self) -> str:
        return "; ".join(self.incomplete_reasons)

    def time_left(self) -> float:
        if not self.budget or self._deadline is None:
            return float("inf")
        return self._deadline - time.monotonic()

    def _check_deadline(self):
        if not self.budget:
            return
        with self._lock:
            now = time.monotonic()
            if self._deadline is None:
                self._deadline = now + self.budget
        if now > self._deadline:
            raise CrawlTimeout(f"[{self.config.name}] exceeded the {self.budget:.0f}s crawl budget")

    # ---- ids
    def legacy_id_prefix(self) -> str:
        return self.LEGACY_PREFIX or self.config.name.lower()

    def id_prefix(self) -> str:
        p = self.config.additional_params
        if p.get("id_prefix"):
            return str(p["id_prefix"])
        if self.LEGACY_PREFIX or self.config.name.lower() in _LEGACY_NAME_IDS:
            return self.legacy_id_prefix()
        slug = re.sub(r"[^a-z0-9]+", "-", re.sub(r"^https?://", "", self.config.endpoint_or_slug.lower())).strip("-")[:40]
        extra = "|".join(str(p[k]) for k in ("query", "exclude", "site", "domain") if p.get(k))
        tag = "-" + hashlib.sha1(extra.encode()).hexdigest()[:6] if extra else ""
        return f"{self.config.crawler_type}-{slug}{tag}"

    def make_id(self, raw: Any) -> str:
        """The single place job ids are built. See _LEGACY_NAME_IDS for why existing ids keep the old format."""
        return f"{self.id_prefix()}_{raw}"

    # ---- HTTP
    def request(self, method: str, url: str, retries: int = 3, backoff: float = 2.0, **kwargs) -> requests.Response:
        """HTTP with retry on 429/5xx and connection errors. Raises on final failure.
        Honours Retry-After (seconds or HTTP-date, capped) and the per-company deadline."""
        kwargs.setdefault("timeout", self.timeout)
        last: Optional[Exception] = None
        for attempt in range(retries + 1):
            self._check_deadline()
            try:
                resp = self.session.request(method, url, **kwargs)
                if resp.status_code != 429 and resp.status_code < 500:
                    return resp
                last = CrawlHTTPError(resp.status_code, url)
                wait = parse_retry_after(resp.headers.get("Retry-After"), backoff * (2 ** attempt))
            except requests.RequestException as e:
                last, wait = e, min(backoff * (2 ** attempt), MAX_RETRY_WAIT)
            if attempt < retries:
                wait = min(wait, max(self.time_left(), 0.0))
                time.sleep(wait)
        raise last

    def parse_json(self, resp: requests.Response, expect: Any = None, expect_key: Optional[str] = None) -> Any:
        """Status check + JSON-or-clear-error (maintenance redirects and HTML bot challenges are named as such)."""
        name, where = self.config.name, resp.url.split("?")[0]
        if resp.history and any(k in resp.url.lower() for k in ("maintenance", "outage")):
            raise CrawlError(f"[{name}] {where} is down for maintenance (redirected to {resp.url})")
        if resp.status_code != 200:
            raise CrawlHTTPError(resp.status_code, where, name)
        try:
            data = resp.json()
        except ValueError:
            ctype = resp.headers.get("content-type", "")
            html = "html" in ctype.lower() or resp.content[:200].lstrip().startswith(b"<")
            raise CrawlError(f"[{name}] {where} returned {'HTML' if html else (ctype or 'non-JSON')} instead of JSON "
                             f"(bot challenge or maintenance?): {resp.content[:80]!r}")
        if expect is not None and not isinstance(data, expect):
            raise CrawlError(f"[{name}] {where} returned {type(data).__name__}, expected {expect}")
        if expect_key and (not isinstance(data, dict) or expect_key not in data):
            raise CrawlError(f"[{name}] {where} response has no '{expect_key}' (API changed or error payload)")
        return data

    def get_json(self, url: str, method: str = "GET", expect: Any = None, expect_key: Optional[str] = None, **kwargs) -> Any:
        retries = kwargs.pop("retries", 3)
        return self.parse_json(self.request(method, url, retries=retries, **kwargs), expect, expect_key)

    def paginate(self, fetch_page: Callable[[int], Tuple[Sequence, Optional[int]]], cap: int,
                 step: Optional[int] = None) -> Tuple[list, Optional[int]]:
        """Walk offsets 0, step, 2*step... (step=None: advance by the page length). fetch_page(offset) returns
        (items, total) where total is only trusted from the first page that reports one. Stops on an empty page,
        offset >= total, or `cap`. Marks the crawl incomplete if the cap cut off remaining items or the board ended
        before its reported total. Returns (items, total)."""
        items: list = []
        offset, total = 0, None
        while True:
            if offset >= cap:
                if total is None or offset < total:
                    self.mark_incomplete(f"stopped at the {cap}-item cap" + (f" ({total} listed)" if total else ""))
                break
            page, page_total = fetch_page(offset)
            if total is None and page_total is not None:
                total = page_total
            items.extend(page)
            offset += step or len(page)
            if not page:
                if total is not None and offset < total:
                    self.mark_incomplete(f"listing ended at {offset} of {total}")
                break
            if total is not None and offset >= total:
                break
        return items, total

    def fetch_details(self, items: Sequence, fn: Callable[[Any], Any], workers: int = 6, delay: float = 0.0) -> list:
        """Run fn(item) over items in a thread pool, results aligned with items. A failing item gives None (the
        job keeps its stored description); a CrawlTimeout propagates so the company fails instead of looping."""
        def safe(item):
            try:
                return fn(item)
            except CrawlTimeout:
                raise
            except Exception as e:
                logger.debug(f"[{self.config.name}] detail fetch failed: {e}")
                return None
            finally:
                if delay:
                    time.sleep(delay)
        with ThreadPoolExecutor(max_workers=workers) as ex:
            return list(ex.map(safe, items))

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
