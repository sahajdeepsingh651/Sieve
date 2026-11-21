import re
import logging
from typing import List
from models import Job
from crawlers.base import BaseCrawler

logger = logging.getLogger(__name__)

SEARCH = "https://www-api.ibm.com/search/api/v2"
FIELDS = ["url", "title", "body", "dcdate", "field_keyword_08", "field_keyword_17", "field_keyword_19"]


class IBMCrawler(BaseCrawler):
    """IBM careers search API (also serves Confluent and HashiCorp, both IBM companies now).
    additional_params.query narrows to a business unit; `exclude` drops titles owned by another entry."""

    def crawl(self) -> List[Job]:
        query = self.config.additional_params.get("query")
        exclude = self.config.additional_params.get("exclude")
        must = [{"simple_query_string": {"query": query, "fields": ["title^3", "description^2", "body"]}}] if query else []
        jobs, offset, total = [], 0, None
        while offset < 2000:
            payload = {"appId": "careers", "scopes": ["careers2"], "size": 100, "from": offset, "_source": FIELDS,
                       "query": {"bool": {"must": must, "filter": [{"term": {"field_keyword_05": "India"}}]}}}
            resp = self.request("POST", SEARCH, json=payload)
            if resp.status_code != 200:
                raise RuntimeError(f"[{self.config.name}] IBM search returned HTTP {resp.status_code}")
            hits = resp.json()["hits"]
            total = hits["total"]["value"] if total is None else total
            for h in hits["hits"]:
                src = h.get("_source") or {}
                title = src.get("title", "").strip()
                m = re.search(r"jobId=(\d+)", src.get("url", ""))
                if not m or (exclude and re.search(exclude, title, re.I)):
                    continue
                mode = src.get("field_keyword_17") or ""
                jobs.append(Job(
                    id=f"{self.config.name.lower()}_{m.group(1)}",
                    company=self.config.name,
                    title=title,
                    url=f"https://careers.ibm.com/en_US/careers/JobDetail?jobId={m.group(1)}",
                    location=(src.get("field_keyword_19") or "India") + (f" ({mode})" if mode else ""),
                    department=src.get("field_keyword_08") or "Engineering",
                    description=src.get("body") or "",
                    posted_at=src.get("dcdate"),
                    is_remote=mode.lower() == "remote",
                ))
            offset += 100
            if not hits["hits"] or offset >= total:
                break
        logger.info(f"[{self.config.name}] Successfully fetched {len(jobs)} India jobs from IBM search (total {total}).")
        return jobs
