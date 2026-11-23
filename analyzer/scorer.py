"""
Eligibility-first job matcher.

Every job gets a verdict before it gets a score:
  rejected  - fails a hard gate (seniority, location, role family). Never shown in the inbox.
  stretch   - passes, but asks for ~3 yrs or is a mid-level title. Shown in its own view.
  eligible  - passes every gate. Ranked by fit.

Only non-rejected jobs are scored. The score answers "how well does this fit my stack and
domain", not "can I apply" - that question is settled by the verdict.
"""
import re
import html
import logging
from typing import Dict, Any, List, Optional, Tuple
from models import Job

logger = logging.getLogger(__name__)

from assist import prefs as P
from config import TOP_TIER_SCORE, HIGH_MATCH_SCORE

# What the user prefers (experience, cities, skills, title keywords) lives in assist/prefs.py and is
# edited on the board's Preferences page. This module only holds the matching rules themselves.
STACK_MAX = 40.0
STACK_SCALE = 1.3          # raw skill points -> stack points, so a strong match (3 key skills + extras) reaches the cap
STACK_OTHER_CAP = 10.0      # most that good / nice-to-have skills add together
STACK_TITLE_POINTS = 3.0     # extra per skill named in the job title
STACK_TITLE_CAP = 6.0

# ---------------------------------------------------------------------------
# Title gates
# ---------------------------------------------------------------------------
SENIOR_WORDS = re.compile(r"\b(senior|sr\.?|avp|associate vice president)\b", re.I)                       # allowed from ~5 yrs
STAFF_WORDS = re.compile(r"\b(staff|principal|lead|leader|architect|distinguished|fellow|chief)\b", re.I)  # ~8 yrs
MGMT_WORDS = re.compile(r"\b(manager|mgr|director|head|vp|svp|evp|vice president)\b", re.I)  # IC roles only: always out
# Union of all three, for callers that only need "does this title look senior-or-above at all".
SENIOR_TITLE = re.compile(
    r"\b(senior|sr\.?|avp|associate vice president|staff|principal|lead|leader|architect|distinguished|fellow|chief|"
    r"manager|mgr|director|head|vp|svp|evp|vice president)\b", re.I)
# A level marker is not a year count ("Engineer 2-4 years") nor a protocol layer ("L2/L3 protocols").
_NOT_LEVEL = r"(?!\s*(?:[-–]\s*\d{1,2}\s*)?\+?\s*(?:years?|yrs?)\b)(?!\s*/\s*(?:l\s*)?\d)"
LEVEL_RE = re.compile(
    r"\b(?:sde|swe|mts|engineers?|developers?|level|grade|l|ic)\s*[-_,]?\s*(ii|iii|iv|v|2|3|4|5|6)\b" + _NOT_LEVEL +
    r"|\b(ii|iii|iv)\b" + _NOT_LEVEL, re.I)
MID_TITLE = re.compile(r"\b(intermediate|mid[- ]?level|mid[- ]senior)\b", re.I)
ENTRY_TITLE = re.compile(
    r"\b(sde|swe|mts|software (?:development )?engineer|developer|engineer)\s*[-_,]?\s*(?:1|i)\b"
    r"|\b(associate|junior|jr\.?|entry[- ]level|early career|graduate|new grad|fresher)\b", re.I)
INTERN_TITLE = re.compile(r"\b(intern|internship|co-?op|apprentice|working student|trainee)\b", re.I)

ENGINEERING_TITLE = re.compile(
    r"\b(engineers?|engineering|developers?|sdes?|swes?|programmers?|devops|sre|mts|member of technical staff)\b", re.I)
# The role is the part of a title before the first ", - | (" ("Software Engineer, Finance Technology" is a software
# role on a finance team). A title whose role part names no software word ("Engineer, ASIC Verification") is still
# tested whole.
ROLE_PART_SPLIT = re.compile(r"\s*[,–—|(]\s*|\s+-\s+")
SOFTWARE_WORD = re.compile(
    r"\b(software|developers?|sdes?|swes?|programmers?|back-?end|front-?end|full[- ]?stack|ai|ml|machine learning|"
    r"data (?:engineer\w*|platform|infrastructure)|cloud|platform|mts|member of technical staff|devops|sre)\b", re.I)
NON_SWE_FAMILY = re.compile(
    r"\b(sales|pre-?sales|solutions?|support|customer|success|field|account|consultant|consulting|"
    r"people systems|it systems|business systems|enterprise applications?|salesforce|workday|"
    r"recruit\w*|marketing|legal|finance|accounting|payroll|technical writer|designer|"
    r"analyst|scientist|researcher|deployment strategist|forward deployed|professional services|"
    r"hardware|asic|rtl|verification|physical design|analog|silicon|mechanical|electrical|"
    r"manufacturing|facilities|installation|commissioning|service engineer)\b", re.I)

CLIENT_DOMAIN = re.compile(r"\b(front[- ]?end|ui|ux|web developer|ios|android|mobile|react|angular|flutter)\b", re.I)
# Client-delivery / services work: eligible, but ranked under product and infra teams.
CONSULTING = re.compile(
    r"\bIBM Consulting\b|\bclient (?:engagements?|delivery|projects?)\b|\bconsulting (?:services|practice)\b|"
    r"\bClient Innovation Cent(?:er|re)\b", re.I)
SERVICES_TITLE = re.compile(r"^(application developer|package specialist|infrastructure specialist)\b|\bdata engineer-data platforms\b", re.I)
WEAK_DOMAIN = re.compile(
    r"\b(qa|quality|test|testing|sdet|automation engineer|salesforce|sap|embedded|firmware|game)\b", re.I)

# ---------------------------------------------------------------------------
# YOE extraction
# ---------------------------------------------------------------------------
_N = r"(\d{1,2})(?:\.\d)?"
YOE_PATTERNS = [
    re.compile(r"years? of experience\W{0,4}" + _N, re.I),
    re.compile(r"\b(?:exp|experience)\s*[:\-]\s*" + _N + r"\s*(?:\+|-|to)", re.I),
    re.compile(r"\b" + _N + r"\s*(?:\+|plus)?\s*(?:-|to|–)?\s*(?:\d{1,2}\s*)?\+?\s*(?:years?|yrs?)"
               r"(?:'s?)?(?:\s+of)?(?:\s+[\w/&,\-]+){0,6}?\s+(?:experience|exp)\b", re.I),
    re.compile(r"\b(?:minimum|min\.?|at least|over)\s*(?:of\s+)?" + _N + r"\s*\+?\s*(?:years?|yrs?)", re.I),
    re.compile(r"\b" + _N + r"\s*\+\s*(?:years?|yrs?)\b", re.I),
    re.compile(r"\b" + _N + r"\s*(?:-|to)\s*\d{1,2}\s*(?:years?|yrs?)\b", re.I),
    re.compile(r"\(\s*" + _N + r"\s*(?:-|to)\s*\d{1,2}\s*(?:years?|yrs?)?\s*\)", re.I),
]

_EXPERIENCE_DASH = YOE_PATTERNS[1]


def clean_text(raw: Optional[str]) -> str:
    t = html.unescape(raw or "")
    t = html.unescape(t)  # Greenhouse double-escapes
    t = re.sub(r"<[^>]+>", " ", t)
    t = re.sub(r"[\u2010-\u2015\u2212]", "-", t).replace("\xa0", " ").replace("\u2019", "'")
    return " ".join(t.split())


# "Masters + 0 years", "PhD + 2 years", "MS + 0-2 years": alternative-degree paths, not the bar for a B.Tech.
ADVANCED_DEGREE_PATH = re.compile(
    r"(?:master'?s?|\bms\b|\bm\.?\s?tech|ph\.?\s?d|doctorate)(?:'s)?(?:\s+degree)?\s*(?:\+|plus|with|and|\()\s*$", re.I)


def _yoe_hits(source: str, spans: bool = False) -> list:
    hits = []
    for pat in YOE_PATTERNS:
        for m in pat.finditer(source):
            try:
                n = float(m.group(1))
            except (TypeError, ValueError):
                continue
            if not 0 <= n <= 15:
                continue
            if ADVANCED_DEGREE_PATH.search(source[max(0, m.start() - 30):m.start()]):
                continue
            if pat is _EXPERIENCE_DASH and ":" not in m.group(0):
                # "... development experience - 2+ years of design" is a bullet dash, not an "Experience - 3+" heading
                if re.search(r"[A-Za-z]\s*$", source[max(0, m.start() - 20):m.start()]) and not re.search(
                        r"(?:minimum|required|total|overall|relevant|work)\s*$", source[max(0, m.start() - 20):m.start()], re.I):
                    continue
            hits.append((n, m.group(0).strip(), m.start(), m.end()) if spans else (n, m.group(0).strip()))
    return hits


# --- which of several years-of-experience statements is the OVERALL requirement? -----------------------------------
# JDs say "5+ years of software engineering experience, with at least 2 years building X" or list "4+ years writing Go"
# next to "2+ years on authentication". Requirements are conjunctive, so a skill-specific number never lowers the bar.
_PREF_LOCAL = re.compile(r"\(preferred\)|\bis (?:a )?plus\b|\ba plus\b|nice[- ]to[- ]have|\bbonus\b|\bdesirable\b|stronger candidates|"
                         r"may also be considered|\bideally\b|\bpreferably\b", re.I)
_PREF_HEAD = re.compile(r"preferred (?:qualifications?|requirements?|skills?|experience)|nice[- ]to[- ]haves?|bonus points|good to have|"
                        r"great to have|desired (?:skills|qualifications)|what would make you stand out|extra credit", re.I)
_REQ_HEAD = re.compile(r"basic qualifications?|minimum qualifications?|required qualifications?|requirements?|must[- ]have|"
                       r"what you(?:'ll| will) (?:bring|need)|what we(?:'re| are) looking for|qualifications|you (?:have|bring)|"
                       r"about you|who you are|responsibilities|what you(?:'ll| will) do", re.I)
_OVERALL = re.compile(r"professional|software (?:development|engineering|developer)|industry|engineering experience|"
                      r"development experience|\boverall\b|\btotal\b|work experience|programming experience", re.I)
# the words right after "experience" that narrow it to one skill: "experience writing Go", "experience with Kafka"
_SPECIFIC_TAIL = re.compile(
    r"^\s+(?:of\s+)?(?:(?:in|with|using|on|of|as)\s+(?!software|backend|back-end|full[- ]?stack|engineering|development|the industry|"
    r"a related|related|relevant|computer|product|building (?:software|production|large))|"
    r"(?:writing|shipping|working|building|developing|designing|managing|operating|implementing|leading|deploying|creating|"
    r"running|delivering|supporting|architecting|maintaining|programming|configuring|administering)\b)", re.I)
_EXP_WORD = re.compile(r"\bexperience\b|\bexp\b", re.I)


def _is_preferred(text: str, start: int, end: int) -> bool:
    if _PREF_LOCAL.search(text[max(0, start - 50):start]) or _PREF_LOCAL.search(text[end:end + 30]):
        return True
    before = text[max(0, start - 1500):start]
    last_pref = max((m.start() for m in _PREF_HEAD.finditer(before)), default=-1)
    last_req = max((m.start() for m in _REQ_HEAD.finditer(before)), default=-1)
    return last_pref > last_req


def _classify(text: str, start: int, end: int) -> str:
    """'overall' (names general experience), 'specific' (one skill / sub-domain) or 'bare' (no experience noun)."""
    window = text[start:end + 60]
    m = _EXP_WORD.search(window)
    if not m:
        return "bare"
    phrase, tail = window[:m.start()], window[m.end():]
    if _SPECIFIC_TAIL.match(tail):
        return "specific"
    generic = len(phrase.strip()) <= 20          # just "3+ years of" / "Experience:" with nothing narrowing it
    return "overall" if generic or _OVERALL.search(phrase) else "specific"


def _pick_description_yoe(text: str) -> Tuple[Optional[float], str]:
    hits = _yoe_hits(text, spans=True)
    if not hits:
        return None, ""
    required = [h for h in hits if not _is_preferred(text, h[2], h[3])] or hits
    kinds = [(h, _classify(text, h[2], h[3])) for h in required]
    overall = [h for h, k in kinds if k == "overall"]
    if overall:
        h = min(overall, key=lambda h: h[0])           # several overall statements: the lowest is the bar
    else:
        noun = [h for h, k in kinds if k == "specific"]
        h = max(noun, key=lambda h: h[0]) if noun else min(required, key=lambda h: h[0])   # all skill-specific: every one is required
    return h[0], h[1][:80]


def _pick_yoe(hits: List[Tuple[float, str]]) -> Tuple[Optional[float], str]:
    n, snippet = min(hits, key=lambda h: h[0])
    return n, snippet[:80]


def extract_min_yoe(title: str, text: str) -> Tuple[Optional[float], str]:
    """Years-of-experience requirement. A number in the title ("(4-8 Yrs)") is authoritative; otherwise the overall
    requirement named in the description (see _pick_description_yoe)."""
    hits = _yoe_hits(title)
    if hits:
        return _pick_yoe(hits)
    return _pick_description_yoe(text)


class JobScorer:
    def __init__(self, profile: Optional[Dict[str, Any]] = None, prefs: Optional[Dict[str, Any]] = None):
        self.profile = profile or {}
        self.min_threshold = self.profile.get("min_score_threshold", 50.0)
        self.top_tier_threshold = TOP_TIER_SCORE      # one cut-off for the crawl, rescore, Preferences save and digest
        self.load_prefs(prefs)

    def load_prefs(self, prefs: Optional[Dict[str, Any]] = None):
        if prefs:
            prefs, self.prefs_version = P.validate(prefs, base=P.DEFAULTS), None   # explicit prefs: nothing to compare
        else:
            prefs, self.prefs_version = P.get_prefs_versioned()                     # saved prefs + the version they carry
        self.prefs = prefs
        self.d = P.derive(prefs["years"], prefs["staff"])
        self.skills = [(label, re.compile(P.skill_pattern(label), re.I), P.IMPORTANCE_WEIGHT[imp], imp)
                       for label, imp in prefs["skills"].items()]
        self.pref_words = P.city_words(prefs["cities"])
        self.excl_words = P.city_words(prefs["excluded_cities"])
        self.india_words = P.all_india_words()
        self.only_pref = prefs["only_preferred_cities"]
        self.remote_global = prefs["remote_global"]
        self.roles = prefs["roles"]
        self.avoid = prefs["avoid_title"]
        self.boost = prefs["boost_title"]
        words = sorted(set(self.india_words) | {"india"})
        self.india_loc_rx = re.compile(r"\b(" + "|".join(re.escape(w) for w in sorted(set(words) | set(P.INDIA_STATES))) + r")\b", re.I)
        self.india_text_rx = re.compile(r"\b(" + "|".join(re.escape(w) for w in words) + r")\b", re.I)
        self.pref_text_rx = re.compile(r"\b(" + "|".join(re.escape(w) for w in self.pref_words) + r")\b", re.I) if self.pref_words else None

    # -----------------------------------------------------------------------
    def analyze_and_rank(self, job: Job, company_multiplier: float = 1.0) -> Job:
        title = " ".join((job.title or "").replace("_", " ").split())
        loc = (job.location or "").lower()
        raw_desc = job.description
        cache: Dict[str, str] = {}

        def text() -> str:   # cleaning a description is the expensive part, so only jobs that survive the cheap gates pay for it
            if "t" not in cache:
                cache["t"] = clean_text(raw_desc)
            return cache["t"]

        # Cheap gates first (title + location). Years named in the TITLE are authoritative and cheap to read.
        title_hits = _yoe_hits(title)
        min_yoe, yoe_snippet = _pick_yoe(title_hits) if title_hits else (None, "")
        gate = (self._title_gate(title, min_yoe, yoe_snippet)
                or self._role_gate(title)
                or self._location_gate(loc, text))
        parsed = bool(title_hits)
        if not gate:
            if not title_hits:
                min_yoe, yoe_snippet = extract_min_yoe(title, text())
            parsed = True
            gate = self._yoe_gate(min_yoe, yoe_snippet)
        job.min_experience = min_yoe            # None = the posting does not say
        breakdown: Dict[str, Any] = {"min_experience": min_yoe, "experience_source": yoe_snippet,
                                     "experience_parsed": parsed}
        if gate:
            kind, reason = gate
            job.score = 0.0
            job.tier = "REJECTED"
            job.seniority = None
            job.key_technologies = []
            breakdown.update({"verdict": "rejected", "gate": kind, "reason": reason})
            job.score_breakdown = breakdown
            job.summary_reasons = [reason]
            return job

        stretch_reason = self._stretch_reason(title, min_yoe, yoe_snippet, loc)
        verdict = "stretch" if stretch_reason else "eligible"

        # Stack fit (0-40)
        haystack = f"{title}\n{text()}"
        # Only KEY skills can fill the bar. Good / nice-to-have skills add a capped extra, and a skill named in the TITLE
        # counts extra, so descriptions that merely mention many technologies no longer all max out at 40.
        matched, key_pts, other_pts, title_pts = [], 0.0, 0.0, 0.0
        for label, rx, weight, imp in self.skills:
            if rx.search(haystack):
                matched.append(label)
                if imp >= 3:
                    key_pts += weight
                else:
                    other_pts += weight
                if rx.search(title):
                    title_pts += STACK_TITLE_POINTS
        stack_score = min(STACK_MAX, round(STACK_SCALE * (key_pts + min(STACK_OTHER_CAP, other_pts) + min(STACK_TITLE_CAP, title_pts)), 1))
        core = [l for l, _, _, imp in self.skills if imp >= 2]
        core_hit = [l for l in core if l in matched]
        core_missing = [l for l in core if l not in matched]

        # Domain fit (0-25)
        fam, imp = P.role_of(title, self.roles)
        domain_score, domain_label = P.ROLE_POINTS.get(imp, 12.0), P.ROLE_FAMILIES[fam][0]
        if (CLIENT_DOMAIN.search(title) and fam != "fullstack") or (WEAK_DOMAIN.search(title) and fam not in ("systems", "backend", "ai", "fullstack")):
            domain_score, domain_label = 6.0, "Frontend / mobile / QA"
        if SERVICES_TITLE.search(title) or CONSULTING.search(text()):
            domain_score, domain_label = min(domain_score, 8.0), "Consulting / services"
        boosted = [w for w in self.boost if re.search(r"\b" + re.escape(w) + r"\b", title, re.I)]
        if boosted:
            domain_score = min(25.0, domain_score + 5.0)

        # Level fit (0-20)
        if stretch_reason:
            level_score, level_label = 6.0, "Stretch"
        elif ENTRY_TITLE.search(title) or (min_yoe is not None and min_yoe <= 1):
            level_score, level_label = (20.0, "Entry / SDE-1") if self.d["entry_fit"] else (9.0, "Entry-level (below your level)")
        elif min_yoe is not None and min_yoe <= self.d["eligible_max"]:
            level_score, level_label = 18.0, f"{int(min_yoe)}+ yrs"
        else:
            level_score, level_label = 13.0, "Level unstated"

        # Location (0-5)
        if any(c in loc for c in self.pref_words):
            loc_score, loc_label = 5.0, "India hub"
        else:
            loc_score, loc_label = 4.0, "India-eligible"

        raw = stack_score + domain_score + level_score + loc_score  # max 90
        # Fit scaled to 0-92, plus up to ~8 for company bar (multiplier 1.0-1.3). Additive, so the
        # top of the list doesn't pile up at a 100 cap.
        final = round(min(100.0, raw / 90.0 * 92.0 + (company_multiplier - 1.0) * 25.0), 1)

        if verdict == "stretch":
            tier = "STRETCH"
        elif final >= self.top_tier_threshold:
            tier = "TOP_TIER"
        elif final >= HIGH_MATCH_SCORE:
            tier = "HIGH_MATCH"
        else:
            tier = "GOOD_MATCH"

        reasons = []
        if stretch_reason:
            reasons.append(stretch_reason)
        reasons.append(f"{domain_label} role")
        if boosted:
            reasons.append("Matches your preferred keyword: " + ", ".join(boosted))
        if core_hit:
            reasons.append("Stack: " + ", ".join(core_hit[:6]))
        if min_yoe is not None and not stretch_reason:
            reasons.append(f"Asks {yoe_snippet!r}")

        breakdown.update({
            "verdict": verdict,
            "stack": stack_score, "domain": domain_score, "level": level_score, "location": loc_score,
            "domain_label": domain_label, "level_label": level_label, "location_label": loc_label,
            "core_missing": core_missing,
        })
        job.score = final
        job.tier = tier
        job.seniority = level_label
        job.key_technologies = matched
        job.score_breakdown = breakdown
        job.summary_reasons = reasons
        return job

    # -----------------------------------------------------------------------
    def _role_gate(self, title: str) -> Optional[Tuple[str, str]]:
        for w in self.avoid:
            if re.search(r"\b" + re.escape(w) + r"\b", title, re.I):
                return "role", f"You avoid '{w}' roles"
        fam, imp = P.role_of(title, self.roles)
        if imp == 0:
            return "role", f"You avoid {P.ROLE_FAMILIES[fam][0]} roles (Preferences → Roles)"
        if INTERN_TITLE.search(title):
            return "role", "Internship / trainee role"
        if re.search(r"\bph\.?d\b", title, re.I):
            return "role", "PhD-track role"
        if not ENGINEERING_TITLE.search(title):
            return "role", "Not an engineering title"
        role_part = ROLE_PART_SPLIT.split(title, 1)[0]
        m = NON_SWE_FAMILY.search(role_part if SOFTWARE_WORD.search(role_part) else title)
        if m:
            return "role", f"Non-SWE role family ('{m.group(0)}')"
        return None

    def _title_gate(self, title: str, title_yoe: Optional[float], snippet: str) -> Optional[Tuple[str, str]]:
        """Seniority gate, title half: words, level markers and years named in the title itself."""
        d = self.d
        m = MGMT_WORDS.search(title)
        if m:
            return "seniority", f"Management title ('{m.group(0)}')"
        m = STAFF_WORDS.search(title)
        if m and not d["allow_staff"]:
            return "seniority", f"Senior title ('{m.group(0)}')"
        m = SENIOR_WORDS.search(title)
        if m and not d["allow_senior"]:
            return "seniority", f"Senior title ('{m.group(0)}')"
        m = None if title_yoe is not None else LEVEL_RE.search(title)   # years in the title already say the level
        if m and not ENTRY_TITLE.search(title):
            level = (m.group(1) or m.group(2) or "").lower()
            if not (level in ("ii", "2") and d["allow_level2"]) and not d["allow_senior"]:
                return "seniority", f"Level II+ title ('{m.group(0)}')"
        return self._yoe_gate(title_yoe, snippet)

    def _yoe_gate(self, min_yoe: Optional[float], snippet: str) -> Optional[Tuple[str, str]]:
        if min_yoe is not None and min_yoe > self.d["stretch_max"]:
            return "seniority", f"Requires {int(min_yoe)}+ yrs ('{snippet}')"
        return None

    def _stretch_reason(self, title: str, min_yoe: Optional[float], snippet: str, loc: str = "") -> Optional[str]:
        if "remote (unspecified)" in loc and not any(c in loc for c in self.india_words) and "india" not in loc:
            return "Stretch: remote, but the posting doesn't say it hires from India — check before applying"
        if min_yoe is not None and min_yoe > self.d["eligible_max"]:
            return f"Stretch: asks {int(min_yoe)} yrs ('{snippet}')"
        m = MID_TITLE.search(title)
        if m and not self.d["allow_level2"]:
            return f"Stretch: mid-level title ('{m.group(0)}')"
        return None

    def _location_gate(self, loc: str, get_text) -> Optional[Tuple[str, str]]:
        has_pref = any(w in loc for w in self.pref_words)
        has_city = has_pref or any(w in loc for w in self.india_words)
        has_india = bool(self.india_loc_rx.search(loc))     # an Indian city / state / "India"; a bare ", IN" is Indiana

        if any(w in loc for w in self.excl_words) and not has_pref:
            return "location", "Only in a city you excluded"

        is_remote = any(r in loc for r in ["remote", "home based", "work from home", "anywhere", "distributed"])
        global_scope = any(g in loc for g in ["worldwide", "anywhere", "global", "apac", "asia pacific", "asia"])
        if self.remote_global and is_remote and global_scope:
            return None
        if has_pref:
            return None
        if has_city or has_india:
            if self.only_pref:
                return "location", f"Not in your preferred cities ('{loc[:60]}')"
            return None
        if self.remote_global and "remote (unspecified)" in loc:
            return None   # passes, but lands in Stretch (see _stretch_reason)

        if loc.strip() in ("", "unknown", "global", "multiple locations", "remote", "hybrid"):
            rx = self.pref_text_rx if self.only_pref else self.india_text_rx
            if rx is not None and rx.search(get_text()):
                return None
        return "location", f"Outside India ('{loc[:60] or 'unknown'}')"
