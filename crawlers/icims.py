import re
import json
import logging
from typing import List, Optional
from bs4 import BeautifulSoup
from models import Job
from crawlers.base import BaseCrawler, to_iso_utc

logger = logging.getLogger(__name__)
MAX_PAGES = 40     # 20 jobs a page; beyond this the crawl is flagged incomplete
_ID = re.compile(r"/jobs/(\d+)/")
_CC = {"IN": "India", "US": "United States", "GB": "United Kingdom", "SG": "Singapore", "AE": "UAE"}


def normalize_location(raw: str) -> str:
    """iCIMS shows 'IN-MH-Mumbai' (country-state-city), several separated by ' | '. -> 'Mumbai, MH, India'."""
    out = []
    for part in re.split(r"\s*[|;]\s*", raw or ""):
        bits = part.split("-")
        if len(bits) >= 2 and re.fullmatch(r"[A-Z]{2}", bits[0]):
            cc, rest = bits[0], [b for b in bits[1:] if b]
            city = rest[-1] if len(rest) > 1 else ""
            out.append(", ".join(x for x in (city, rest[0] if len(rest) > 1 else "", _CC.get(cc, cc)) if x) if len(rest) > 1 else ", ".join([rest[0], _CC.get(cc, cc)]))
        elif part.strip():
            out.append(part.strip())
    return "; ".join(out)


class ICIMSCrawler(BaseCrawler):
    """iCIMS career portals. endpoint_or_slug = the portal host, e.g. careers-msci.icims.com (a redirect to a
    regional host such as uscareers-msci.icims.com is followed). Lists /jobs/search?in_iframe=1&pr=<page>, then reads
    each worthwhile job's schema.org JSON-LD for the description."""

    def _host(self) -> str:
        return self.config.endpoint_or_slug.replace("https://", "").rstrip("/")

    def _field(self, row, label: str) -> str:
        for tag in row.select("div.iCIMS_JobHeaderTag"):
            if label.lower() in tag.get_text(" ", strip=True).lower().split(" ")[0:3] or label.lower() in (tag.select_one("dt").get_text(" ", strip=True).lower() if tag.select_one("dt") else ""):
                dd = tag.select_one("dd")
                return dd.get_text(" ", strip=True) if dd else ""
        return ""

    def _detail(self, url: str) -> Optional[dict]:
        html = self.request("GET", url).text
        m = re.search(r'<script type="application/ld\+json">(.*?)</script>', html, re.S)
        if not m:
            return None
        try:
            return json.loads(m.group(1))
        except ValueError:
            return None

    def crawl(self) -> List[Job]:
        host = self._host()
        rows, seen = [], set()
        for page in range(MAX_PAGES):
            self._check_deadline()
            html = self.request("GET", f"https://{host}/jobs/search?ss=1&in_iframe=1&pr={page}").text
            soup = BeautifulSoup(html, "html.parser")
            found = [r for r in soup.select("div.row") if r.select_one("a.iCIMS_Anchor")]
            new = 0
            for r in found:
                href = r.select_one("a.iCIMS_Anchor")["href"]
                m = _ID.search(href)
                if m and m.group(1) not in seen:
                    seen.add(m.group(1)); rows.append(r); new += 1
            if not new:
                break
        else:
            self.mark_incomplete(f"stopped at {MAX_PAGES} pages ({len(rows)} jobs)")
        if not rows and "iCIMS" not in html:
            raise RuntimeError(f"[{self.config.name}] {host} did not return an iCIMS job list")

        items = []
        for r in rows:
            a = r.select_one("a.iCIMS_Anchor")
            h3 = a.select_one("h3")
            title = (h3.get_text(" ", strip=True) if h3 else a.get("title", "")).strip()
            loc = normalize_location(self._field(r, "location")) or "Unknown"
            items.append({"url": a["href"].split("?")[0], "title": title, "loc": loc, "row": r,
                          "id": _ID.search(a["href"]).group(1), "cat": self._field(r, "category")})

        wanted = [i for i in items if self.worth_details(i["title"], i["loc"])]
        details = dict(zip((i["id"] for i in wanted), self.fetch_details(wanted, lambda i: self._detail(i["url"] + "?in_iframe=1"), workers=3, delay=0.2)))
        jobs = []
        for i in items:
            d = details.get(i["id"]) or {}
            loc = i["loc"]
            jl = d.get("jobLocation")
            if isinstance(jl, list) and jl:
                addr = (jl[0] or {}).get("address", {})
                loc = ", ".join(x for x in (addr.get("addressLocality"), addr.get("addressRegion"), addr.get("addressCountry")) if isinstance(x, str) and x) or loc
            jobs.append(Job(
                id=self.make_id(i["id"]),
                company=self.config.name,
                title=i["title"],
                url=i["url"],
                location=loc,
                department=i["cat"] or "Engineering",
                description=d.get("description") or "",
                posted_at=to_iso_utc(d.get("datePosted")),
                is_remote=bool(re.search(r"remote", loc + " " + str(d.get("jobLocationType", "")), re.I)),
            ))
        logger.info(f"[{self.config.name}] Successfully fetched {len(jobs)} jobs from iCIMS.")
        return jobs
