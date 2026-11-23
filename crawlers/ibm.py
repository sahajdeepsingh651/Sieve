import re
import logging
from typing import List
from models import Job
from crawlers.base import BaseCrawler, to_iso_utc

logger = logging.getLogger(__name__)

SEARCH = "https://www-api.ibm.com/search/api/v2"
FIELDS = ["url", "title", "body", "dcdate", "field_keyword_08", "field_keyword_17", "field_keyword_19"]
PAGE = 100
MAX_HITS = 9900     # Elasticsearch refuses from+size > 10000
# Stable total order: without a sort, deep paging over score ties repeats and skips hits.
SORT = [{"dcdate": "desc"}, {"_id": "asc"}]


class IBMCrawler(BaseCrawler):
    """IBM careers search API (also serves Confluent and HashiCorp, both IBM companies now).
    additional_params.query narrows to a business unit; `exclude` drops titles owned by another entry."""

    def crawl(self) -> List[Job]:
        query = self.config.additional_params.get("query")
        exclude = self.config.additional_params.get("exclude")
        must = [{"simple_query_string": {"query": query, "fields": ["title^3", "description^2", "body"]}}] if query else []

        def page(offset):
            payload = {"appId": "careers", "scopes": ["careers2"], "size": PAGE, "from": offset, "_source": FIELDS,
                       "sort": SORT,
                       "query": {"bool": {"must": must, "filter": [{"term": {"field_keyword_05": "India"}}]}}}
            hits = self.get_json(SEARCH, method="POST", json=payload, expect=dict, expect_key="hits")["hits"]
            if (hits["total"].get("relation") or "eq") != "eq":
                self.mark_incomplete("IBM total hit count is only a lower bound")
            return hits["hits"], hits["total"]["value"]

        hits, total = self.paginate(page, cap=MAX_HITS, step=PAGE)
        jobs = {}
        for h in hits:
            src = h.get("_source") or {}
            title = src.get("title", "").strip()
            m = re.search(r"jobId=(\d+)", src.get("url", ""))
            if not m or (exclude and re.search(exclude, title, re.I)):
                continue
            jid = m.group(1)
            mode = src.get("field_keyword_17") or ""
            loc = src.get("field_keyword_19") or "India"
            if jid in jobs:        # same requisition listed once per location
                if loc not in jobs[jid].location:
                    jobs[jid].location += f"; {loc}"
                continue
            jobs[jid] = Job(
                id=self.make_id(jid),
                company=self.config.name,
                title=title,
                url=f"https://careers.ibm.com/en_US/careers/JobDetail?jobId={jid}",
                location=loc + (f" ({mode})" if mode else ""),
                department=src.get("field_keyword_08") or "Engineering",
                description=src.get("body") or "",
                posted_at=to_iso_utc(src.get("dcdate")),
                is_remote=mode.lower() == "remote",
            )
        logger.info(f"[{self.config.name}] Successfully fetched {len(jobs)} India jobs from IBM search ({len(hits)} hits, total {total}).")
        return list(jobs.values())
