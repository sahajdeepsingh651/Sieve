"""Re-run the matcher over every stored job. Never touches status, applied_at or notes."""
from typing import Dict, Optional
from config import COMPANIES
from analyzer.scorer import JobScorer
from db.storage import JobStorage
from models import Job

# Startup boards store each job under the startup's own name; their company-bar multiplier belongs to the board.
_BOARD_PREFIX = {"yc_": "YC Startups", "wellfound_": "Wellfound"}
_MULT: Dict[str, float] = {c.name: c.weight_multiplier for c in COMPANIES}


def multiplier_for(job: Job) -> float:
    for prefix, board in _BOARD_PREFIX.items():
        if job.id.startswith(prefix):
            return _MULT.get(board, 1.0)
    return _MULT.get(job.company, 1.0)


def rescore_all(storage: Optional[JobStorage] = None, scorer: Optional[JobScorer] = None) -> int:
    storage = storage or JobStorage()
    scorer = scorer or JobScorer()
    jobs = storage.iter_all_jobs()
    for job in jobs:
        scorer.analyze_and_rank(job, multiplier_for(job))
    storage.save_jobs(jobs, seen_at=None)
    return len(jobs)
