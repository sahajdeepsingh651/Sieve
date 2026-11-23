import re
import html
import logging
from typing import List
from models import Job
from crawlers.base import BaseCrawler, to_iso_utc

logger = logging.getLogger(__name__)

API = "https://intapgateway.infosysapps.com/careersci/search/intapjbsrch/getCareerSearchJobs"
JOB_URL = "https://career.infosys.com/jobdesc?jobReferenceCode={}"


def _text(v) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", v or ""))).strip()


class InfosysCrawler(BaseCrawler):
    """Infosys India (career.infosys.com). The site's own unauthenticated JSON API returns every live posting,
    with the structured experience range, in a single call (~1.6k jobs, ~5 MB). career.infosys.com itself
    bot-blocks plain requests, but this gateway host does not."""
    LEGACY_PREFIX = "infosys"

    def crawl(self) -> List[Job]:
        data = self.get_json(API, params={"sourceId": "1,21", "searchText": "ALL"}, timeout=90,
                             headers={"Accept": "application/json"}, expect=list)
        jobs: List[Job] = []
        for item in data:
            code = item.get("referenceCode")
            title = _text(item.get("postingTitle")) or _text(item.get("roleDesignation"))
            if not code or not title:
                continue
            lo, hi = str(item.get("minExperienceLevel") or "").strip(), str(item.get("maxExperienceLevel") or "").strip()
            exp = f"Experience: {lo}-{hi} years" if lo.lstrip("-").isdigit() and int(lo) >= 0 and hi.isdigit() else ""
            parts = [exp, f"Grade: {_text(item.get('roleDesignation'))}" if item.get("roleDesignation") else "",
                     _text(item.get("postingDescription")), _text(item.get("rolesResponsibilities")),
                     _text(item.get("additionalResponsibility")), _text(item.get("technicalRequirement")),
                     "Skills: " + _text(item.get("skills")) if item.get("skills") else "",
                     "Preferred skills: " + _text(item.get("preferredSkills")) if item.get("preferredSkills") else "",
                     _text(item.get("educationalRequirement"))]
            city = (item.get("location") or "").strip().title()
            jobs.append(Job(
                id=self.make_id(code),
                company=self.config.name,
                title=title,
                url=JOB_URL.format(code),
                location=f"{city}, India" if city else "India",
                department=_text(item.get("functionalArea")) or "Engineering",
                description="\n".join(p for p in parts if p),
                posted_at=to_iso_utc(item.get("createdOn")),
            ))
        logger.info(f"[{self.config.name}] Successfully fetched {len(jobs)} jobs from Infosys.")
        return jobs
