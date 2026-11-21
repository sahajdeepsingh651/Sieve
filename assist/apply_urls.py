"""Where an application form lives for a posting, and how well Autopilot / the autofill handle that site."""
import re

from config import COMPANIES

GREENHOUSE_SLUGS = {c.name: c.endpoint_or_slug for c in COMPANIES if c.crawler_type == "greenhouse"}


def apply_url(company: str, url: str) -> str:
    """The page where the application form lives, so the autofill lands straight on it."""
    u = url or ""
    gh = re.search(r"gh_jid=(\d+)", u) or re.search(r"greenhouse\.io/[^/]+/jobs/(\d+)", u)
    if gh and company in GREENHOUSE_SLUGS:
        # The embeddable form: renders the application directly, even for companies whose hosted
        # board redirects to their own careers site (Rubrik, Databricks, ...).
        return f"https://job-boards.greenhouse.io/embed/job_app?for={GREENHOUSE_SLUGS[company]}&token={gh.group(1)}"
    if re.search(r"jobs\.lever\.co/[^/]+/[0-9a-f-]{36}/?$", u):
        return u.rstrip("/") + "/apply"
    if re.search(r"jobs\.ashbyhq\.com/[^/]+/[0-9a-f-]{36}/?$", u):
        return u.rstrip("/") + "/application"
    return u


def support_level(url: str) -> str:
    """full = one-page form, no account (safe to prepare unattended); basic = sign-in site; none = unsupported."""
    u = (url or "").lower()
    if re.search(r"greenhouse\.io|jobs\.lever\.co|jobs\.ashbyhq\.com", u):
        return "full"
    if re.search(r"myworkdayjobs|smartrecruiters|amazon\.jobs|oraclecloud|careers\.ibm\.com|careers\.microsoft|google\.com/about/careers|wellfound\.com|ycombinator\.com|workatastartup", u):
        return "basic"
    return "none"
