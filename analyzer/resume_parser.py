import os
import re
import logging
from typing import Dict, List, Any, Optional
from pypdf import PdfReader

logger = logging.getLogger(__name__)

DEFAULT_RESUME_PATH = os.path.expanduser("~/Downloads/resumes/latest/resume.pdf")

class ResumeParser:
    def __init__(self, resume_path: Optional[str] = None):
        if resume_path is None:
            from assist.profile import resume_path as resolve   # same lookup the board uses
            resume_path = resolve() or DEFAULT_RESUME_PATH
        self.resume_path = os.path.expanduser(resume_path)
        self._cached_profile = None
        self._last_mtime = None

    def get_candidate_profile(self) -> Dict[str, Any]:
        """Loads and parses the resume, caching until file modification time changes."""
        if not os.path.exists(self.resume_path):
            logger.warning(f"Resume not found at {self.resume_path}. Falling back to default profile.")
            return self._default_fallback_profile()

        current_mtime = os.path.getmtime(self.resume_path)
        if self._cached_profile and self._last_mtime == current_mtime:
            return self._cached_profile

        try:
            reader = PdfReader(self.resume_path)
            raw_text = "\n".join([page.extract_text() or "" for page in reader.pages])
            profile = self._parse_resume_text(raw_text)
            self._cached_profile = profile
            self._last_mtime = current_mtime
            logger.info(f"Successfully loaded and parsed resume from {self.resume_path} (mtime: {current_mtime})")
            return profile
        except Exception as e:
            logger.error(f"Error parsing resume PDF at {self.resume_path}: {e}")
            return self._default_fallback_profile()

    def _parse_resume_text(self, text: str) -> Dict[str, Any]:
        text_lower = text.lower()

        # Core Languages from resume
        languages = []
        for lang in ["go", "golang", "python", "java", "bash", "javascript", "c++", "c", "rust", "sql"]:
            if re.search(r'\b' + re.escape(lang) + r'\b', text_lower):
                languages.append(lang)

        # Core Technologies & Frameworks from resume
        techs = []
        known_techs = [
            "grpc", "fastapi", "flask", "asyncio", "rest", "rest api", "redis",
            "redis pub/sub", "postgresql", "pgvector", "mysql", "sqlite",
            "kubernetes", "docker", "istio", "service mesh", "qemu", "kustomize",
            "gitops", "linux", "distributed systems", "microservices",
            "event-driven", "langgraph", "langchain", "mcp", "llm", "llms",
            "onnx", "onnx runtime", "sentence transformers", "vector search"
        ]
        for t in known_techs:
            if t in text_lower:
                techs.append(t)

        return {
            "name": "Candidate",
            "experience_years": 1.42,  # 1 year 5 months
            "experience_level": "Early Mid-Level (1-2 years)",
            
            # Target roles matching 1.5 yrs experience: strictly non-senior!
            "target_roles": [
                "software engineer", "software engineer 1", "software engineer i",
                "software development engineer", "software development engineer i",
                "sde 1", "sde i", "sde", "backend engineer", "backend developer",
                "systems engineer", "platform engineer", "infrastructure engineer",
                "cloud engineer", "distributed systems engineer", "ai engineer",
                "associate software engineer", "member of technical staff",
                "mts 1", "mts i", "mts", "junior software engineer"
            ],
            
            # Roles that MUST BE BLOCKED (user explicitly cannot apply to senior roles)
            "blocked_senior_titles": [
                "senior", "sr.", "sr ", "sr-", "staff", "principal", "lead",
                "architect", "manager", "director", "head of", "vp", "fellow",
                "distinguished", "sde 3", "sde iii", "software engineer 3",
                "software engineer iii", "level 6", "l6", "l5", "e5", "e6",
                "team lead", "tech lead"
            ],

            # High value skills extracted directly from the resume
            "skills": sorted(list(set(languages + techs))),
            
            # Locations: Bangalore, Pune, Hyderabad, Nashik, Mumbai, Delhi/NCR, India (Chennai removed)
            "preferred_locations": [
                "bengaluru", "bangalore", "pune", "mumbai", "hyderabad",
                "nashik", "noida", "gurgaon", "delhi", "india"
            ],
            "excluded_locations": ["chennai"],
            
            # Negative keywords (sales, hr, non-tech)
            "negative_keywords": [
                "sales executive", "account executive", "marketing manager",
                "recruiter", "talent acquisition", "hr specialist", "business development",
                "telecalling", "customer support", "inside sales", "billing", "unpaid",
                "legal counsel", "claims executive"
            ],
            
            "min_score_threshold": 55.0,
            "top_tier_score_threshold": 75.0,
            "raw_resume_snippet": text[:800]
        }

    def _default_fallback_profile(self) -> Dict[str, Any]:
        return {
            "name": "Candidate",
            "experience_years": 1.42,
            "experience_level": "Early Mid-Level (1-2 years)",
            "target_roles": [
                "software engineer", "software engineer 1", "software engineer i",
                "software development engineer", "sde 1", "sde i", "sde",
                "backend engineer", "systems engineer", "platform engineer",
                "associate software engineer", "member of technical staff"
            ],
            "blocked_senior_titles": [
                "senior", "sr.", "sr ", "staff", "principal", "lead",
                "architect", "manager", "director", "head of", "vp", "fellow",
                "sde 3", "sde iii", "sde 2", "sde ii", "tech lead"
            ],
            "skills": ["go", "python", "grpc", "fastapi", "kubernetes", "docker", "redis", "postgresql", "linux"],
            "preferred_locations": ["bengaluru", "bangalore", "pune", "mumbai", "hyderabad", "india"],
            "excluded_locations": ["chennai"],
            "negative_keywords": ["sales", "recruiter", "marketing", "hr", "unpaid"],
            "min_score_threshold": 55.0,
            "top_tier_score_threshold": 75.0
        }
