from datetime import datetime
from typing import Optional, List, Dict, Any
from pydantic import BaseModel, Field

class Job(BaseModel):
    id: str
    company: str
    title: str
    url: str
    location: str = "Unknown"
    department: Optional[str] = "Engineering"
    description: Optional[str] = ""
    posted_at: Optional[str] = None   # ISO-8601 UTC (crawlers.base.to_iso_utc) or None when unknown
    discovered_at: str = Field(default_factory=lambda: datetime.now().isoformat())

    # The configured CompanyConfig.name whose crawl produced this job (set by the engine). `company` is the
    # display name, which for the YC / Wellfound boards is the startup's own name; liveness joins on `source`.
    source: Optional[str] = None
    # Crawler-supplied text used ONLY when `description` is empty (detail fetch missing/failed) and the job is
    # brand new; never stored over a real description. Not persisted.
    fallback_description: Optional[str] = Field(default=None, exclude=True)
    
    # Intelligence & Analysis fields
    score: float = 0.0
    tier: str = "NORMAL"  # "TOP_TIER", "HIGH_MATCH", "GOOD_MATCH", "NORMAL", "LOW_MATCH"
    score_breakdown: Dict[str, Any] = Field(default_factory=dict)
    summary_reasons: List[str] = Field(default_factory=list)
    key_technologies: List[str] = Field(default_factory=list)
    seniority: Optional[str] = None
    min_experience: Optional[float] = None      # None = the posting states no requirement
    is_remote: bool = False
    
    # Status tracking
    is_new: bool = True
    status: str = "new"  # "new", "pending", "applied", "archived"
    applied_at: Optional[str] = None
    notes: Optional[str] = None

class CompanyConfig(BaseModel):
    name: str
    crawler_type: str  # see crawlers/registry.py CRAWLER_MAP
    endpoint_or_slug: str
    additional_params: Dict[str, Any] = Field(default_factory=dict)
    enabled: bool = True
    weight_multiplier: float = 1.0  # multiplier for company reputation / interest

class CrawlSummary(BaseModel):
    run_id: str
    started_at: str
    completed_at: Optional[str] = None
    total_companies: int = 0
    successful_companies: int = 0
    failed_companies: int = 0
    total_jobs_scanned: int = 0
    new_jobs_found: int = 0
    top_ranked_jobs: int = 0
    errors: Dict[str, str] = Field(default_factory=dict)
