"""Where an application form lives for a posting, and how well Autopilot / the autofill handle that site."""
import re
from urllib.parse import urlparse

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


def _host_is(host: str, *names: str) -> bool:
    return any(host == n or host.endswith("." + n) for n in names)


def support_level(url: str) -> str:
    """full = one-page form, no account (safe to prepare unattended); basic = sign-in site; none = unsupported.
    Judged on the real hostname: https://evil.example/?x=greenhouse.io must not count."""
    u = urlparse((url or "").lower())
    host = u.hostname or ""
    if u.scheme != "https":
        return "none"
    if _host_is(host, "greenhouse.io") or host in ("jobs.lever.co", "jobs.ashbyhq.com"):
        return "full"
    if (_host_is(host, "myworkdayjobs.com", "oraclecloud.com", "wellfound.com") or host in ("jobs.smartrecruiters.com", "careers.ibm.com", "careers.microsoft.com", "apply.careers.microsoft.com", "www.workatastartup.com")
            or host.endswith("amazon.jobs") or _host_is(host, "ycombinator.com")
            or (host in ("www.google.com", "google.com") and u.path.startswith("/about/careers"))):
        return "basic"
    return "none"
