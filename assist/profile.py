"""
Applicant profile + learned answers, both stored in jobs.db.

profile  - key/value facts the autofill uses (name, phone, notice period, CTC...).
answers  - question -> answer pairs captured when you submit an application yourself,
           reused the next time the same question shows up anywhere.
"""
import os
import re
import logging
import sqlite3
from datetime import datetime
from functools import lru_cache
from typing import Dict, List, Optional

from config import DB_PATH, RESUME_PATH

# (key, label, hint) - order is the order of the Profile form.
PROFILE_FIELDS = [
    ("first_name", "First name", ""),
    ("last_name", "Last name", ""),
    ("preferred_name", "Preferred name", ""),
    ("email", "Email", ""),
    ("phone", "Phone", "with country code"),
    ("location", "Current location", "City, State, Country"),
    ("nationality", "Nationality", "e.g. Indian"),
    ("citizenship_country", "Country of citizenship / passport", "e.g. India"),
    ("linkedin", "LinkedIn URL", ""),
    ("github", "GitHub URL", ""),
    ("website", "Portfolio / website", "optional"),
    ("current_company", "Current company", ""),
    ("current_title", "Current title", ""),
    ("years_experience", "Years of experience", "e.g. 1.5"),
    ("notice_period", "Notice period", "e.g. 30 days / 2 months"),
    ("current_ctc", "Current CTC", "e.g. 12 LPA — left blank on forms if empty"),
    ("expected_ctc", "Expected CTC", "e.g. 20 LPA"),
    ("earliest_start", "Earliest start date", "e.g. 30 days from offer"),
    ("university", "University", ""),
    ("degree", "Degree", ""),
    ("major", "Major / discipline", ""),
    ("grad_year", "Graduation year", ""),
    ("cgpa", "CGPA", ""),
    ("work_auth_india", "Authorized to work in India?", "Yes / No"),
    ("needs_sponsorship", "Need visa sponsorship?", "Yes / No"),
    ("willing_to_relocate", "Willing to relocate?", "Yes / No"),
    ("heard_from", "How did you hear about us (default)", ""),
    ("daily_goal", "Daily application goal", "number"),
]

# Your details live in the local database (Profile page), never in the code: jobs.db is git-ignored.
# Only neutral defaults here.
RESUME_DEFAULTS = {
    "heard_from": "Company careers page",
    "daily_goal": "5",
}


def _conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE IF NOT EXISTS profile (key TEXT PRIMARY KEY, value TEXT)")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS answers (
            qnorm TEXT PRIMARY KEY, question TEXT, answer TEXT, uses INTEGER DEFAULT 1, updated_at TEXT
        )
    """)
    return conn


def get_profile() -> Dict[str, str]:
    with _conn() as conn:
        stored = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM profile")}
    out = dict(RESUME_DEFAULTS)
    out.update({k: v for k, v in stored.items() if v is not None})
    return out


def save_profile(values: Dict[str, str]) -> Dict[str, str]:
    allowed = {k for k, _, _ in PROFILE_FIELDS}
    with _conn() as conn:
        for k, v in values.items():
            if k in allowed:
                conn.execute("INSERT INTO profile (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                             (k, (v or "").strip()))
        conn.commit()
    return get_profile()


def normalize_question(q: str) -> str:
    q = re.sub(r"\*|\(required\)|\(optional\)", " ", (q or "").lower())
    return " ".join(re.sub(r"[^a-z0-9 ]+", " ", q).split())[:200]


# Never learn these: they're per-application, sensitive, or already in the profile.
_DONT_LEARN = re.compile(r"\b(resume|cv|cover letter|first name|last name|full name|email|phone|mobile|linkedin|github|"
                         r"password|captcha|gender|race|ethnic|veteran|disab|pronoun|sexual|religion|caste|date of birth|dob|aadhaar|pan)\b")


def learn_answers(fields: List[Dict[str, str]]) -> int:
    n = 0
    now = datetime.now().isoformat(timespec="seconds")
    with _conn() as conn:
        for f in fields:
            q, a = (f.get("label") or "").strip(), (f.get("value") or "").strip()
            qn = normalize_question(q)
            # Short factual answers only; free text is company-specific and gets drafted fresh.
            if not qn or not a or len(qn) < 4 or len(a) > 100 or _DONT_LEARN.search(qn):
                continue
            conn.execute("""
                INSERT INTO answers (qnorm, question, answer, uses, updated_at) VALUES (?, ?, ?, 1, ?)
                ON CONFLICT(qnorm) DO UPDATE SET answer = excluded.answer, question = excluded.question,
                    uses = answers.uses + 1, updated_at = excluded.updated_at
            """, (qn, q[:300], a, now))
            n += 1
        conn.commit()
    return n


def get_answers() -> Dict[str, str]:
    with _conn() as conn:
        return {r["qnorm"]: r["answer"] for r in conn.execute("SELECT qnorm, answer FROM answers")}


def list_answers() -> List[Dict]:
    with _conn() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM answers ORDER BY uses DESC, updated_at DESC")]


def delete_answer(qnorm: str):
    with _conn() as conn:
        conn.execute("DELETE FROM answers WHERE qnorm = ?", (qnorm,))
        conn.commit()


_warned_fallback = set()


def resume_path() -> Optional[str]:
    """RESUME_PATH if it exists. Otherwise the newest PDF in its folder: `resumes/latest/` holds whichever
    resume is current, whatever it is called, so renaming or re-exporting the file must not break the app."""
    if os.path.exists(RESUME_PATH):
        return RESUME_PATH
    folder = os.path.dirname(RESUME_PATH)
    try:
        pdfs = [os.path.join(folder, f) for f in os.listdir(folder) if f.lower().endswith(".pdf")]
    except OSError:
        return None
    if not pdfs:
        return None
    newest = max(pdfs, key=os.path.getmtime)
    if newest not in _warned_fallback:
        _warned_fallback.add(newest)
        logging.getLogger(__name__).warning("RESUME_PATH %s not found; using newest PDF in that folder: %s", RESUME_PATH, newest)
    return newest


@lru_cache(maxsize=2)
def _resume_text(path: str, mtime: float) -> str:
    from pypdf import PdfReader
    text = "\n".join(p.extract_text() or "" for p in PdfReader(path).pages)
    # pypdf splits some ligatures ("F astAPI", "T echnology"); stitch them back.
    return re.sub(r"\b([FT]) ([a-z]{2,})", r"\1\2", text)


def resume_text() -> str:
    path = resume_path()
    return _resume_text(path, os.path.getmtime(path)) if path else ""
