import logging
from typing import List
from models import Job
from crawlers.base import BaseCrawler

logger = logging.getLogger(__name__)

class GreenhouseCrawler(BaseCrawler):
    def crawl(self) -> List[Job]:
        slug = self.config.endpoint_or_slug
        url = f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true"
        jobs: List[Job] = []
        try:
            resp = self.session.get(url, timeout=self.timeout)
            if resp.status_code != 200:
                raise RuntimeError(f"[{self.config.name}] Greenhouse returned HTTP {resp.status_code}")
            
            data = resp.json()
            raw_jobs = data.get("jobs", [])
            for item in raw_jobs:
                job_id = str(item.get("id"))
                title = item.get("title", "").strip()
                job_url = item.get("absolute_url") or f"https://boards.greenhouse.io/{slug}/jobs/{job_id}"
                
                loc = item.get("location", {})
                location_name = loc.get("name", "Unknown") if isinstance(loc, dict) else str(loc)
                
                # Check for explicit offices or metadata locations (e.g. Cloudflare, Datadog)
                offices = [o.get("name") for o in item.get("offices", []) if isinstance(o, dict) and o.get("name")]
                meta_locs = []
                for m in item.get("metadata", []) or []:
                    if isinstance(m, dict) and "location" in m.get("name", "").lower():
                        val = m.get("value")
                        if isinstance(val, list):
                            meta_locs.extend([str(v) for v in val if v])
                        elif val:
                            meta_locs.append(str(val))
                
                all_loc_parts = []
                if offices:
                    all_loc_parts.extend(offices)
                if meta_locs:
                    for ml in meta_locs:
                        if ml not in all_loc_parts:
                            all_loc_parts.append(ml)
                
                if all_loc_parts:
                    combined_loc = ", ".join(all_loc_parts)
                    if location_name and location_name.lower() in ["hybrid", "in-office", "remote", "distributed"]:
                        location_name = f"{combined_loc} ({location_name})"
                    elif location_name and location_name not in combined_loc:
                        location_name = f"{combined_loc}, {location_name}"
                    else:
                        location_name = combined_loc
                
                dept_names = [d.get("name") for d in item.get("departments", []) if d.get("name")]
                department = ", ".join(dept_names) if dept_names else "Engineering"
                
                content = item.get("content", "") or ""
                posted_at = item.get("updated_at")
                
                jobs.append(Job(
                    id=f"{self.config.name.lower()}_{job_id}",
                    company=self.config.name,
                    title=title,
                    url=job_url,
                    location=location_name,
                    department=department,
                    description=content,
                    posted_at=posted_at
                ))
            logger.info(f"[{self.config.name}] Successfully fetched {len(jobs)} jobs from Greenhouse.")
        except Exception as e:
            logger.error(f"[{self.config.name}] Error crawling Greenhouse: {e}")
            raise
        return jobs
