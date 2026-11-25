import re
import json
import codecs
import logging
from typing import List
from bs4 import BeautifulSoup
from models import Job
from crawlers.base import BaseCrawler

logger = logging.getLogger(__name__)
_DESC = re.compile(r'Job_Description\\x22:\\x22(.*?)\\x22,\\x22', re.S)


class ZohoRecruitCrawler(BaseCrawler):
    """Zoho Recruit career sites (<slug>.zohorecruit.com/jobs/Careers). endpoint_or_slug = the subdomain.
    The page embeds its openings as JSON in <input id="jobs">; a detail page embeds the description as an escaped string.
    additional_params.domain overrides the host suffix (default zohorecruit.com; some orgs live on zohorecruit.in)."""

    def _base(self) -> str:
        return f"https://{self.config.endpoint_or_slug}.{self.config.additional_params.get('domain', 'zohorecruit.com')}/jobs/Careers"

    def _description(self, base: str, job_id: str) -> str:
        html = self.request("GET", f"{base}/{job_id}").text
        m = _DESC.search(html)
        if not m:
            return ""
        s = codecs.decode(m.group(1).replace("\\\\", "\x00"), "unicode_escape", errors="ignore")
        s = s.replace("\x00", "\\").replace('\\"', '"').replace("\\/", "/").replace("\\", "")
        return str(BeautifulSoup(s, "html.parser"))

    def crawl(self) -> List[Job]:
        base = self._base()
        soup = BeautifulSoup(self.request("GET", base).text, "html.parser")
        node = soup.find("input", id="jobs")
        if node is None or not node.get("value"):
            raise RuntimeError(f"[{self.config.name}] Zoho Recruit job list not found on {base}")
        try:
            items = json.loads(node["value"])
        except ValueError as e:
            raise RuntimeError(f"[{self.config.name}] Zoho Recruit job list is not JSON: {e}")
        items = [i for i in items if str(i.get("Publish", "true")).lower() != "false"]

        def loc(i):
            return ", ".join(x for x in (i.get("City"), i.get("State"), i.get("Country")) if x) or "Unknown"

        wanted = [i for i in items if self.worth_details(i.get("Posting_Title") or "", loc(i))]
        details = dict(zip((i["id"] for i in wanted),
                           self.fetch_details(wanted, lambda i: self._description(base, i["id"]), workers=3, delay=0.2)))
        jobs = []
        for i in items:
            exp = (i.get("Work_Experience") or "").strip()
            head = (f"<p>Experience: {exp}</p>" if exp else "") + (f"<p>Type: {i['Job_Type']}</p>" if i.get("Job_Type") else "")
            location = loc(i)
            jobs.append(Job(
                id=self.make_id(i["id"]),
                company=self.config.name,
                title=(i.get("Posting_Title") or i.get("Job_Opening_Name") or "").strip(),
                url=f"{base}/{i['id']}",
                location=location,
                department=i.get("Industry") or "Engineering",
                description=(head + (details.get(i["id"]) or "")) if details.get(i["id"]) else "",
                fallback_description=head or None,
                is_remote=bool(re.search(r"remote", location, re.I)),
            ))
        logger.info(f"[{self.config.name}] Successfully fetched {len(jobs)} jobs from Zoho Recruit.")
        return jobs
