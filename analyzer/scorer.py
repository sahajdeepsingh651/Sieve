import re
import logging
from datetime import datetime
from typing import List, Dict, Any, Optional
from models import Job
from analyzer.resume_parser import ResumeParser

logger = logging.getLogger(__name__)

class JobScorer:
    def __init__(self, profile: Optional[Dict[str, Any]] = None):
        # Dynamically load candidate profile from Sahaj's resume
        self.resume_parser = ResumeParser()
        self.profile = profile or self.resume_parser.get_candidate_profile()
        
        self.target_roles = [r.lower() for r in self.profile.get("target_roles", [])]
        self.blocked_senior_titles = [s.lower() for s in self.profile.get("blocked_senior_titles", [])]
        self.skills = [s.lower() for s in self.profile.get("skills", [])]
        self.preferred_locations = [l.lower() for l in self.profile.get("preferred_locations", [])]
        self.excluded_locations = [l.lower() for l in self.profile.get("excluded_locations", ["chennai"])]
        self.negative_keywords = [n.lower() for n in self.profile.get("negative_keywords", [])]
        self.min_threshold = self.profile.get("min_score_threshold", 55.0)
        self.top_tier_threshold = self.profile.get("top_tier_score_threshold", 75.0)

    def reload_profile(self):
        """Forces reload of the profile from the resume PDF."""
        self.profile = self.resume_parser.get_candidate_profile()
        self.target_roles = [r.lower() for r in self.profile.get("target_roles", [])]
        self.blocked_senior_titles = [s.lower() for s in self.profile.get("blocked_senior_titles", [])]
        self.skills = [s.lower() for s in self.profile.get("skills", [])]
        self.preferred_locations = [l.lower() for l in self.profile.get("preferred_locations", [])]
        self.excluded_locations = [l.lower() for l in self.profile.get("excluded_locations", ["chennai"])]
        self.negative_keywords = [n.lower() for n in self.profile.get("negative_keywords", [])]
        self.min_threshold = self.profile.get("min_score_threshold", 55.0)
        self.top_tier_threshold = self.profile.get("top_tier_score_threshold", 75.0)

    def analyze_and_rank(self, job: Job, company_multiplier: float = 1.0) -> Job:
        """
        Tailored ranking algorithm for Sahaj Deep Singh (1.5 years experience, Go/Python/Distributed Systems).
        - Excludes all Senior, Staff, Principal, Lead, Architect, and Manager roles.
        - Neutral on remote vs offline (no preference for remote, offline/hybrid is fully welcome).
        - Highly rewards roles matching Sahaj's resume skills (Go, gRPC, Kubernetes, Redis, PostgreSQL, Distributed Systems).
        """
        title_lower = job.title.lower()
        desc_lower = (job.description or "").lower()
        dept_lower = (job.department or "").lower()
        loc_lower = (job.location or "").lower()
        combined_text = f"{title_lower} {desc_lower} {dept_lower} {loc_lower}"
        
        reasons = []
        breakdown = {}

        # -------------------------------------------------------------
        # 1. Senior Role Blocker (Strict filter for 1.5 yrs experience)
        # -------------------------------------------------------------
        # Check explicit senior terms (senior, staff, lead, principal, etc.)
        for senior_term in self.blocked_senior_titles:
            pattern = r'\b' + re.escape(senior_term) + r'\b'
            if re.search(pattern, title_lower):
                job.score = 15.0
                job.tier = "LOW_MATCH"
                job.seniority = "Senior / Ineligible"
                job.summary_reasons = [f"Excluded: Requires Senior/Lead experience '{senior_term}' (User has 1.5 yrs experience)"]
                return job

        # Check higher-level numerals (II, III, IV, V, 2, 3, etc.)
        level_pattern = re.compile(
            r"\b(sde|engineer|developer|scientist|specialist|tse|mts|analyst)\s*[-_,]?\s*(ii|iii|iv|v|2|3|4|5)\b"
            r"|\b(ii|iii|iv|v)\b",
            re.IGNORECASE
        )
        level_match = level_pattern.search(title_lower)
        if level_match:
            job.score = 15.0
            job.tier = "LOW_MATCH"
            job.seniority = "Senior / Ineligible"
            job.summary_reasons = [f"Excluded: Higher-level role '{level_match.group()}' (User has 1.5 yrs experience, targeting SDE-1)"]
            return job

        # -------------------------------------------------------------
        # 2. Non-Technical / Spam Filter Check
        # -------------------------------------------------------------
        negative_hits = [n for n in self.negative_keywords if n in title_lower]
        if negative_hits:
            job.score = 10.0
            job.tier = "LOW_MATCH"
            job.summary_reasons = [f"Penalized for non-engineering keywords: {', '.join(negative_hits)}"]
            return job

        # -------------------------------------------------------------
        # 3. Role & Experience Fit Score (0 - 35 points)
        # -------------------------------------------------------------
        role_score = 0.0
        # Highly targeted for early/mid software engineer (1-3 yrs)
        if any(k in title_lower for k in ["software engineer 1", "software engineer i", "sde 1", "sde i", "associate software engineer", "mts 1", "mts i"]):
            role_score = 35.0
            reasons.append("Exact Level Fit: SDE-1 / Software Engineer I (Ideal for 1.5 yrs exp)")
        elif any(k in title_lower for k in ["distributed", "infra", "kernel", "platform", "sre", "reliability", "storage", "cloud", "network"]):
            role_score = 33.0
            reasons.append("High-impact Systems & Infrastructure role matching Sahaj's background")
        elif any(k in title_lower for k in ["backend", "core software", "systems engineer", "data engineer", "software engineer", "sde", "firmware"]):
            role_score = 30.0
            reasons.append("Core Backend / Software Engineering role")
        elif any(k in title_lower for k in ["ai engineer", "machine learning", "ml engineer"]):
            role_score = 28.0
            reasons.append("AI / Machine Learning Engineering role")
        else:
            role_score = 15.0
        breakdown["role_fit"] = role_score

        # -------------------------------------------------------------
        # 4. Resume Skill Matching Score (0 - 30 points)
        # -------------------------------------------------------------
        matched_skills = []
        for skill in self.skills:
            if len(skill) <= 3:
                pattern = r'\b' + re.escape(skill) + r'\b'
                if re.search(pattern, combined_text):
                    matched_skills.append(skill)
            else:
                if skill in combined_text:
                    matched_skills.append(skill)

        matched_skills = sorted(list(set(matched_skills)))
        # Up to 30 points based on direct match with Sahaj's resume stack
        skill_score = min(30.0, len(matched_skills) * 5.0)
        if matched_skills:
            reasons.append(f"Resume stack matched: {', '.join(matched_skills[:6])}")
        breakdown["resume_skill_match"] = skill_score
        job.key_technologies = matched_skills

        # -------------------------------------------------------------
        # 5. Seniority Level Appropriateness (0 - 15 points)
        # -------------------------------------------------------------
        seniority_score = 12.0
        seniority_label = "SDE (1-3 yrs)"
        if any(s in title_lower for s in ["1", "i", "associate", "junior", "entry", "early career"]):
            seniority_score = 15.0
            seniority_label = "Early Career / SDE-1"
            reasons.append("Ideal seniority fit for 1 year 5 months experience")
        elif "software engineer" in title_lower or "sde" in title_lower or "developer" in title_lower:
            seniority_score = 13.0
            seniority_label = "Software Engineer (Open Level)"
        breakdown["seniority_fit"] = seniority_score
        job.seniority = seniority_label

        # -------------------------------------------------------------
        # 6. Recency / Freshness Advantage (0 - 10 points)
        # -------------------------------------------------------------
        recency_score = self._calculate_recency_score(job.posted_at)
        breakdown["recency"] = recency_score
        if recency_score >= 8.0:
            reasons.append("Freshly posted opening (high response likelihood)")

        # -------------------------------------------------------------
        # 7. Location Relevance (0 - 10 points) - NO REMOTE BIAS
        # -------------------------------------------------------------
        # User specified:
        # - "remove the remote option, i am fine if it is offline, i dont want u to prefer that"
        # - "remove chennai from the prefeerred location"
        # Offline/in-office and hybrid are treated with equal high merit as remote.
        # Excluded locations (Chennai) do not receive target location bonus and are deprioritized.
        is_excluded = any(ex in loc_lower for ex in self.excluded_locations)
        has_preferred_hub = any(
            p in loc_lower for p in self.preferred_locations if p not in ["india", "remote", "hybrid"]
        )
        is_remote_or_hybrid = any(r in loc_lower for r in ["remote", "hybrid"])

        if is_excluded and not (has_preferred_hub or is_remote_or_hybrid):
            # Location is exclusively in an excluded city (e.g. Chennai)
            loc_score = 3.0
            reasons.append(f"Non-preferred location ({job.location})")
        elif any(p in loc_lower for p in self.preferred_locations):
            loc_score = 10.0
            reasons.append(f"Target location ({job.location})")
        else:
            loc_score = 7.0
        breakdown["location_relevance"] = loc_score

        # Total score calculation
        raw_score = role_score + skill_score + seniority_score + recency_score + loc_score
        final_score = round(min(100.0, raw_score * company_multiplier), 1)

        # Tier assignment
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

    def _calculate_recency_score(self, posted_at: Optional[str]) -> float:
        if not posted_at:
            return 5.0

        posted_lower = posted_at.lower()
        if any(k in posted_lower for k in ["hour", "today", "just now", "1 day", "2 day"]):
            return 10.0
        if any(k in posted_lower for k in ["3 day", "4 day", "5 day", "6 day", "7 day", "1 week"]):
            return 8.0
        if any(k in posted_lower for k in ["2 week", "3 week", "14 day"]):
            return 5.0

        try:
            dt = datetime.fromisoformat(posted_at.replace("Z", "+00:00"))
            delta = datetime.now(dt.tzinfo) - dt
            days = delta.days
            if days <= 2:
                return 10.0
            elif days <= 7:
                return 8.0
            elif days <= 14:
                return 5.0
            else:
                return 2.0
        except Exception:
            return 5.0
