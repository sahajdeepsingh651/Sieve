import re
from datetime import datetime
from typing import List, Dict, Any, Tuple
from models import Job
from config import DEFAULT_TARGET_PROFILE

class JobScorer:
    def __init__(self, profile: Dict[str, Any] = None):
        self.profile = profile or DEFAULT_TARGET_PROFILE
        self.target_roles = [r.lower() for r in self.profile.get("target_roles", [])]
        self.high_value_skills = [s.lower() for s in self.profile.get("high_value_skills", [])]
        self.preferred_locations = [l.lower() for l in self.profile.get("preferred_locations", [])]
        self.negative_keywords = [n.lower() for n in self.profile.get("negative_keywords", [])]
        self.target_seniority = [s.lower() for s in self.profile.get("target_seniority", [])]
        self.min_threshold = self.profile.get("min_score_threshold", 55.0)
        self.top_tier_threshold = self.profile.get("top_tier_score_threshold", 75.0)

    def analyze_and_rank(self, job: Job, company_multiplier: float = 1.0) -> Job:
        """Evaluates a job and enriches it with scores, key technologies, and rationale."""
        title_lower = job.title.lower()
        desc_lower = (job.description or "").lower()
        combined_text = f"{title_lower} {desc_lower} {job.location.lower()} {job.department.lower()}"
        
        reasons = []
        breakdown = {}
        
        # 1. Negative Filter Check
        negative_hits = [n for n in self.negative_keywords if n in title_lower]
        if negative_hits:
            job.score = 10.0
            job.tier = "LOW_MATCH"
            job.summary_reasons = [f"Penalized for non-technical keywords: {', '.join(negative_hits)}"]
            return job

        # 2. Domain & Role Fit Score (0 - 35 points)
        role_score = 0.0
        # High impact systems & infrastructure roles get highest reward
        if any(k in title_lower for k in ["distributed", "infra", "kernel", "platform", "sre", "reliability", "storage", "cloud", "network", "mesh"]):
            role_score = 35.0
            reasons.append("Top-tier Systems & Infrastructure domain fit")
        elif any(k in title_lower for k in ["backend", "core", "systems", "data engineer", "software engineer", "sde", "firmware"]):
            role_score = 30.0
            reasons.append("Core Software / Backend Engineering role")
        elif any(k in title_lower for k in ["ai", "machine learning", "ml platform"]):
            role_score = 28.0
            reasons.append("High-demand AI/ML engineering domain")
        elif any(k in title_lower for k in ["architect", "tech lead"]):
            role_score = 32.0
            reasons.append("High-leverage Architecture & Leadership role")
        elif any(k in title_lower for k in self.target_roles):
            role_score = 22.0
            reasons.append("Matches target engineering profile")
        else:
            role_score = 12.0
        breakdown["role_fit"] = role_score

        # 3. Modern Tech Stack Score (0 - 25 points)
        matched_skills = []
        for skill in self.high_value_skills:
            # Word boundary search to avoid false positives (e.g., 'go' vs 'good')
            if len(skill) <= 3:
                pattern = r'\b' + re.escape(skill) + r'\b'
                if re.search(pattern, combined_text):
                    matched_skills.append(skill)
            else:
                if skill in combined_text:
                    matched_skills.append(skill)
                    
        matched_skills = sorted(list(set(matched_skills)))
        # Up to 25 points based on skill density
        skill_score = min(25.0, len(matched_skills) * 4.5)
        if matched_skills:
            reasons.append(f"Modern tech stack: {', '.join(matched_skills[:6])}")
        breakdown["tech_stack"] = skill_score
        job.key_technologies = matched_skills

        # 4. Seniority & Career Scope Score (0 - 15 points)
        seniority_score = 8.0  # standard baseline
        seniority_label = "Mid-Level"
        if any(s in title_lower for s in ["staff", "principal", "distinguished", "fellow"]):
            seniority_score = 15.0
            seniority_label = "Staff / Principal"
            reasons.append("High-level Staff/Principal strategic scope")
        elif any(s in title_lower for s in ["senior", "sr", "lead", "manager", "sde iii", "sde 3"]):
            seniority_score = 13.0
            seniority_label = "Senior / Lead"
            reasons.append("Senior engineering ownership")
        elif any(s in title_lower for s in ["engineer ii", "sde ii", "sde 2", "software engineer 2"]):
            seniority_score = 11.0
            seniority_label = "Mid-Level (SDE II)"
        elif any(s in title_lower for s in ["junior", "entry", "associate", "early career", "graduate"]):
            seniority_score = 7.0
            seniority_label = "Early Career"
        breakdown["seniority"] = seniority_score
        job.seniority = seniority_label

        # 5. Recency / Freshness Score (0 - 15 points)
        recency_score = self._calculate_recency_score(job.posted_at)
        breakdown["recency"] = recency_score
        if recency_score >= 12.0:
            reasons.append("Freshly posted opening (high response rate)")

        # 6. Location & Remote Flexibility Score (0 - 10 points)
        loc_score = 4.0
        loc_lower = job.location.lower()
        if job.is_remote or "remote" in loc_lower:
            loc_score = 10.0
            reasons.append("Full Remote flexibility")
        elif any(p in loc_lower for p in self.preferred_locations):
            loc_score = 8.0
            reasons.append(f"Located in top tech hub ({job.location})")
        breakdown["location_flexibility"] = loc_score

        # Calculate total weighted score
        raw_score = role_score + skill_score + seniority_score + recency_score + loc_score
        final_score = round(min(100.0, raw_score * company_multiplier), 1)
        
        # Determine Tier
        if final_score >= self.top_tier_threshold:
            tier = "TOP_TIER"
        elif final_score >= 65.0:
            tier = "HIGH_MATCH"
        elif final_score >= self.min_threshold:
            tier = "GOOD_MATCH"
        else:
            tier = "NORMAL"

        job.score = final_score
        job.tier = tier
        job.score_breakdown = breakdown
        job.summary_reasons = reasons
        
        return job

    def _calculate_recency_score(self, posted_at: str) -> float:
        if not posted_at:
            return 5.0
            
        posted_lower = posted_at.lower()
        if any(k in posted_lower for k in ["hour", "today", "just now", "1 day", "2 day"]):
            return 15.0
        if any(k in posted_lower for k in ["3 day", "4 day", "5 day", "6 day", "7 day", "1 week"]):
            return 11.0
        if any(k in posted_lower for k in ["2 week", "3 week", "14 day"]):
            return 7.0
            
        # Try parsing ISO timestamp
        try:
            dt = datetime.fromisoformat(posted_at.replace("Z", "+00:00"))
            delta = datetime.now(dt.tzinfo) - dt
            days = delta.days
            if days <= 1:
                return 15.0
            elif days <= 3:
                return 13.0
            elif days <= 7:
                return 10.0
            elif days <= 14:
                return 7.0
            elif days <= 30:
                return 4.0
            else:
                return 2.0
        except Exception:
            return 5.0
