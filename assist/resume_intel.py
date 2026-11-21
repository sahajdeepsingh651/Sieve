"""
Reads the resume and *suggests* preferences. It never changes them on its own: a wrong guess about
years of experience would silently flood the inbox with roles that reject you.
"""
import os
import re
from datetime import date
from typing import Dict, List, Optional

from assist import prefs as P
from assist.profile import resume_text, resume_path, get_profile

MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
_MON = r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?"
RANGE = re.compile(_MON + r"\s+(\d{4})\s*[–—-]+\s*(?:" + _MON + r"\s+(\d{4})|(Present|Current|Now|Till date))", re.I)
SECTION_HEAD = re.compile(r"^\s*(work\s+experience|experience|technical skills|skills|projects|education|certifications?|achievements)\s*$", re.I | re.M)


def _experience_section(text: str) -> str:
    """Only the Experience block: Education also has date ranges and must not count as work."""
    heads = list(SECTION_HEAD.finditer(text))
    for i, h in enumerate(heads):
        if h.group(1).lower() in ("experience", "work experience"):
            end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
            return text[h.end():end]
    edu = next((h for h in heads if h.group(1).lower() == "education"), None)
    return text[:edu.start()] if edu else text


def experience_years(text: str, today: Optional[date] = None) -> Dict:
    today = today or date.today()
    full, intern = set(), set()
    ranges = []
    section = _experience_section(text)
    for m in RANGE.finditer(section):
        m1, y1 = MONTHS[m.group(1)[:3].lower()], int(m.group(2))
        if m.group(5):
            m2, y2 = today.month, today.year
        else:
            m2, y2 = MONTHS[m.group(3)[:3].lower()], int(m.group(4))
        start, end = y1 * 12 + m1, y2 * 12 + m2
        if end < start or end - start > 12 * 40:
            continue
        window = section[m.start():m.end() + 140]
        is_intern = bool(re.search(r"\bintern(ship)?\b", window, re.I))
        # Month-inclusive: "Jun 2025 - Present" counts the current month, like a CV reader would.
        (intern if is_intern else full).update(range(start, end + 1))
        ranges.append({"text": m.group(0), "internship": is_intern})
    total = full | intern
    return {"full_time": round(len(full) / 12, 1), "with_internships": round(len(total) / 12, 1), "ranges": ranges}


def contact_details(text: str) -> Dict[str, str]:
    out = {}
    m = re.search(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", text)
    if m:
        out["email"] = m.group(0)
    m = re.search(r"\(?\+\d{1,3}\)?[\s-]?\d[\d\s-]{8,13}\d", text)
    if m:
        digits = re.sub(r"[^\d+]", "", m.group(0))
        out["phone"] = f"{digits[:3]} {digits[3:]}" if digits.startswith("+91") and len(digits) == 13 else digits
    m = re.search(r"linkedin\.com/in/[\w%-]+", text, re.I)
    if m:
        out["linkedin"] = "https://www." + m.group(0)
    m = re.search(r"github\.com/[\w-]+", text, re.I)
    if m:
        out["github"] = "https://" + m.group(0)
    return out


def skills_found(text: str) -> List[str]:
    import re as _re
    return [label for label, pat in P.SKILL_LIBRARY.items() if _re.search(pat, text, _re.I)]


def signature() -> Optional[str]:
    path = resume_path()
    if not path:
        return None
    st = os.stat(path)
    return f"{int(st.st_mtime)}:{st.st_size}"


def status() -> Dict:
    """What the resume says, how it differs from current preferences/profile, and whether it changed
    since the user last reviewed it."""
    path = resume_path()
    if not path:
        return {"found": False}
    text = resume_text()
    sig = signature()
    seen = P.get_state("resume_seen")
    if seen is None:                 # first run: today's resume is the baseline, not "a change"
        P.set_state("resume_seen", sig)
        seen = sig
    prefs = P.get_prefs()
    yrs = experience_years(text)
    found = skills_found(text)
    profile = get_profile()
    norm = lambda v: re.sub(r"[\s()-]", "", (v or "").lower())
    contact_diff = {k: {"current": profile.get(k, ""), "detected": v}
                    for k, v in contact_details(text).items() if norm(profile.get(k)) != norm(v)}
    return {
        "found": True,
        "file": os.path.basename(path),
        "modified": int(os.stat(path).st_mtime),
        "changed": sig != seen,
        "years": yrs,
        "years_differs": abs(yrs["full_time"] - prefs["years"]) >= 0.3,
        "skills_found": found,
        "skills_to_add": [s for s in found if s not in prefs["skills"]],
        "contact_diff": contact_diff,
    }


def mark_reviewed():
    sig = signature()
    if sig:
        P.set_state("resume_seen", sig)
