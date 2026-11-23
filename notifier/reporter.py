import os
import re
import html
import json
import logging
from datetime import datetime
from typing import List
from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich.text import Text
from models import Job, CrawlSummary
from rich.markup import escape as rich_escape
from config import REPORTS_DIR, COMPANIES, TOP_TIER_SCORE, HIGH_MATCH_SCORE

logger = logging.getLogger(__name__)
console = Console()

def _h(x) -> str:
    """HTML-escape scraped text (element content and double-quoted attributes)."""
    return html.escape("" if x is None else str(x), quote=True)


def _js(x) -> str:
    """A value passed to JavaScript inside an onclick="..." attribute: JSON string literal, then attribute-escaped."""
    return html.escape(json.dumps("" if x is None else str(x)), quote=True)


def _url(u) -> str:
    """Only http(s) links are clickable; a scraped `javascript:` URL becomes '#'."""
    u = (u or "").strip()
    return _h(u) if u.lower().startswith(("http://", "https://")) else "#"


def _md(x) -> str:
    return re.sub(r"([\[\]|])", r"\\\1", str(x or "")).replace("\n", " ")


def min_years(job: Job):
    """The posting's stated minimum years, or None when it does not say. Read from the score breakdown: the stored
    job.min_experience column cannot tell 'unknown' from a default."""
    v = (job.score_breakdown or {}).get("min_experience")
    return float(v) if isinstance(v, (int, float)) else None


def years_label(job: Job) -> str:
    v = min_years(job)
    return "not stated" if v is None else f"{v:g}+ yrs"


def _target_years() -> str:
    try:
        from assist import prefs
        return f"{prefs.get_prefs()['years']:g}"
    except Exception:
        return "1.5"


def _company_count() -> int:
    return len([c for c in COMPANIES if c.enabled])


class DigestReporter:
    def __init__(self, output_dir: str = REPORTS_DIR):
        self.output_dir = output_dir

    def generate_markdown_report(self, summary: CrawlSummary, top_jobs: List[Job]) -> str:
        date_str = datetime.now().strftime("%Y-%m-%d")
        report_file = os.path.join(self.output_dir, f"daily_digest_{date_str}.md")
        
        top_tier = [j for j in top_jobs if j.tier == "TOP_TIER"]
        high_tier = [j for j in top_jobs if j.tier == "HIGH_MATCH"]
        good_tier = [j for j in top_jobs if j.tier == "GOOD_MATCH"]

        lines = [
            f"# 🎯 Daily Curated Jobs Digest — {date_str}",
            "",
            f"> Automated intelligence crawl across {_company_count()} tech & infrastructure engineering companies.",
            "",
            "## 📊 Executive Crawl Summary",
            f"- **Companies Monitored:** {summary.total_companies} ({summary.successful_companies} active, {summary.failed_companies} failed)",
            f"- **Total Opportunities Scanned:** {summary.total_jobs_scanned}",
            f"- **New Opportunities Discovered Today:** {summary.new_jobs_found}",
            f"- **Curated Matches (live, passed every filter):** {len(top_jobs)}",
            "",
            "---",
            ""
        ]

        # Top Tier Section
        if top_tier:
            lines.append(f"## 🏆 Top Tier Recommendations (Score ≥ {TOP_TIER_SCORE:g})")
            lines.append("Highest priority roles matching core distributed systems, cloud architecture, and modern tech stacks.")
            lines.append("")
            for job in top_tier:
                lines.extend(self._format_job_entry(job))
            lines.append("")

        # High Match Section
        if high_tier:
            lines.append(f"## ⚡ High-Value Engineering Roles (Score {HIGH_MATCH_SCORE:g} - {TOP_TIER_SCORE:g})")
            lines.append("Strong technical alignment and ownership scope.")
            lines.append("")
            for job in high_tier:
                lines.extend(self._format_job_entry(job))
            lines.append("")

        # Good Match Section
        if good_tier:
            lines.append(f"## 🚀 Relevant Engineering Openings (Score below {HIGH_MATCH_SCORE:g})")
            lines.append("")
            lines.append("| Company | Title | Location | Seniority | Score | Link |")
            lines.append("| :--- | :--- | :--- | :--- | :---: | :--- |")
            for job in good_tier:
                loc = job.location.split(",")[0] if job.location else "Global"
                remote_tag = " (Remote)" if job.is_remote and "remote" not in loc.lower() else ""
                lines.append(f"| **{_md(job.company)}** | {_md(job.title)} | {_md(loc)}{remote_tag} | {_md(job.seniority or 'N/A')} | `{job.score}` | [Apply]({job.url}) |")
            lines.append("")

        with open(report_file, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))

        logger.info(f"Daily digest saved to: {report_file}")
        return report_file

    def generate_links_file(self, top_jobs: List[Job]) -> str:
        links_file = os.path.join(self.output_dir, "links_latest.txt")
        date_str = datetime.now().strftime("%Y-%m-%d")
        dated_links_file = os.path.join(self.output_dir, f"links_{date_str}.txt")
        
        urls = [j.url for j in top_jobs if j.url]
        content = "\n".join(urls) + "\n"
        
        with open(links_file, "w", encoding="utf-8") as f:
            f.write(content)
        with open(dated_links_file, "w", encoding="utf-8") as f:
            f.write(content)
            
        logger.info(f"Job links saved to: {links_file} ({len(urls)} URLs)")
        return links_file

    def generate_html_report(self, summary: CrawlSummary, top_jobs: List[Job]) -> str:
        date_str = datetime.now().strftime("%Y-%m-%d")
        report_file = os.path.join(self.output_dir, f"daily_digest_{date_str}.html")
        latest_file = os.path.join(self.output_dir, "daily_digest_latest.html")
        
        from collections import Counter
        cards_html = []
        counts = {"new": 0, "pending": 0, "applied": 0, "archived": 0, "total": len(top_jobs)}
        company_counts = Counter(job.company for job in top_jobs)
        sorted_companies = sorted(company_counts.items(), key=lambda x: (-x[1], x[0]))

        company_options_html = "".join(f'<option value="{_h(c)}">{_h(c)} ({cnt})</option>' for c, cnt in sorted_companies)
        company_pills_html = "".join(f'<button type="button" class="company-pill" data-company="{_h(c)}" onclick="selectCompany({_js(c)})">{_h(c)} <span class="pill-count">{cnt}</span></button>' for c, cnt in sorted_companies)
        
        for job in top_jobs:
            status = job.status or "new"
            if status in counts:
                counts[status] += 1
            else:
                counts["new"] += 1
                
            tier_class = "tier-top" if job.tier == "TOP_TIER" else ("tier-high" if job.tier == "HIGH_MATCH" else "tier-good")
            tech_tags = "".join(f'<span class="tag tag-tech">{_h(t)}</span>' for t in job.key_technologies[:6])
            reasons_html = "".join(f'<li>{_h(r)}</li>' for r in job.summary_reasons)
            loc_str = _h(job.location or "Global")
            remote_tag = '<span class="tag tag-remote">Remote</span>' if job.is_remote else ""
            
            is_applied = (status == "applied")
            is_pending = (status == "pending")
            is_archived = (status == "archived")
            checked_attr = "checked" if is_applied else ""
            status_text = "✅ Applied" if is_applied else "⬜ Mark as Applied"
            card_extra_class = "card-applied" if is_applied else ("card-pending" if is_pending else ("card-archived" if is_archived else ""))
            
            known_exp = min_years(job)
            min_exp = 0 if known_exp is None else known_exp     # unknown never hides a card from the years filter
            exp_display = years_label(job)
            jid, jid_js, jurl, jco = _h(job.id), _js(job.id), _url(job.url), _h(job.company)
            card = f"""
            <div id="job-card-{jid}" class="job-card {tier_class} {card_extra_class}" data-id="{jid}" data-status="{_h(status)}" data-company="{jco}" data-min-exp="{min_exp}">
                <div class="card-header">
                    <div class="badge-group">
                        <span class="badge {tier_class}-badge">{_h(job.tier.replace('_', ' '))}</span>
                        <span class="score-badge">{job.score} / 100</span>
                        <span class="badge badge-exp">⏳ {exp_display}</span>
                        <span id="badge-status-{jid}" class="badge badge-state state-{status}">{status.upper()}</span>
                    </div>
                    <span class="company-name">{jco}</span>
                </div>
                <h3 class="job-title"><a href="{jurl}" target="_blank" rel="noopener noreferrer" class="apply-link">{_h(job.title)}</a></h3>
                <div class="meta-row">
                    <span>📍 {loc_str}</span>
                    {remote_tag}
                    <span>💼 {_h(job.seniority or 'Level unstated')}</span>
                    <span>⏳ Asks: {exp_display}</span>
                </div>
                <div class="tags-row">
                    {tech_tags}
                </div>
                <ul class="reasons-list">
                    {reasons_html}
                </ul>
                <div class="status-action-row">
                    <label class="status-checkbox-label">
                        <input type="checkbox" class="apply-checkbox" onchange="toggleApplied({jid_js}, this)" {checked_attr}>
                        <span class="custom-check"></span>
                        <span class="status-text" id="status-text-{jid}">{status_text}</span>
                    </label>
                    <div class="quick-status-actions">
                        <button type="button" class="btn-pill btn-pill-pending {'active' if is_pending else ''}" onclick="setJobStatus({jid_js}, 'pending', this)">⏳ Pending</button>
                        <button type="button" class="btn-pill btn-pill-archive {'active' if is_archived else ''}" onclick="setJobStatus({jid_js}, 'archived', this)">📁 Archive</button>
                        <button type="button" class="btn-pill btn-pill-delete" onclick="deleteJob({jid_js}, this)" title="Permanently delete job from database">🗑️ Delete</button>
                    </div>
                </div>
                <div class="card-footer">
                    <a href="{jurl}" target="_blank" rel="noopener noreferrer" class="btn btn-apply" onclick="trackClick({jid_js})">Apply on {jco} ↗</a>
                </div>
            </div>
            """
            cards_html.append(card)

        template = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>🎯 Curated Jobs Radar — __DATE_STR__</title>
<style>
    :root {
        --bg-primary: #0f172a;
        --bg-secondary: #1e293b;
        --bg-card: #1e293b;
        --border-color: #334155;
        --text-primary: #f8fafc;
        --text-secondary: #94a3b8;
        --accent-blue: #38bdf8;
        --accent-emerald: #10b981;
        --accent-gold: #f59e0b;
        --accent-rose: #f43f5e;
        --accent-purple: #a855f7;
    }
    * { box-sizing: border-box; margin: 0; padding: 0; }
    body {
        font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
        background-color: var(--bg-primary);
        color: var(--text-primary);
        line-height: 1.5;
        padding-bottom: 60px;
    }
    .sticky-header {
        position: sticky;
        top: 0;
        z-index: 100;
        background: rgba(15, 23, 42, 0.94);
        backdrop-filter: blur(14px);
        border-bottom: 1px solid var(--border-color);
        padding: 14px 28px;
    }
    .header-top {
        display: flex;
        justify-content: space-between;
        align-items: center;
        flex-wrap: wrap;
        gap: 16px;
        margin-bottom: 12px;
    }
    .header-info h1 {
        font-size: 1.35rem;
        font-weight: 700;
        display: flex;
        align-items: center;
        gap: 10px;
    }
    .header-info p {
        font-size: 0.85rem;
        color: var(--text-secondary);
    }
    .action-group {
        display: flex;
        align-items: center;
        gap: 10px;
        flex-wrap: wrap;
    }
    .btn {
        background: #2563eb;
        color: #ffffff;
        border: none;
        padding: 8px 15px;
        border-radius: 8px;
        font-size: 0.85rem;
        font-weight: 600;
        cursor: pointer;
        transition: all 0.2s ease;
        text-decoration: none;
        display: inline-flex;
        align-items: center;
        gap: 6px;
    }
    .btn:hover { background: #1d4ed8; transform: translateY(-1px); }
    .btn-emerald { background: #059669; }
    .btn-emerald:hover { background: #047857; }
    .btn-gold { background: #d97706; }
    .btn-gold:hover { background: #b45309; }
    .btn-ghost { background: #334155; color: #f8fafc; }
    .btn-ghost:hover { background: #475569; }
    
    /* Pipeline Filter Tabs */
    .filter-bar {
        display: flex;
        gap: 8px;
        border-top: 1px solid rgba(255, 255, 255, 0.08);
        padding-top: 10px;
        overflow-x: auto;
    }
    .tab-btn {
        background: transparent;
        border: 1px solid var(--border-color);
        color: var(--text-secondary);
        padding: 6px 14px;
        border-radius: 20px;
        font-size: 0.82rem;
        font-weight: 600;
        cursor: pointer;
        transition: all 0.2s;
        display: flex;
        align-items: center;
        gap: 6px;
        white-space: nowrap;
    }
    .tab-btn:hover {
        background: rgba(255, 255, 255, 0.05);
        color: var(--text-primary);
    }
    .tab-btn.active {
        background: #38bdf8;
        color: #0f172a;
        border-color: #38bdf8;
    }
    .tab-count {
        background: rgba(0, 0, 0, 0.25);
        padding: 1px 7px;
        border-radius: 10px;
        font-size: 0.75rem;
    }
    .tab-btn.active .tab-count {
        background: #0f172a;
        color: #38bdf8;
    }

    /* Company Filter & Search Bar */
    .filter-company-row {
        display: flex;
        align-items: center;
        gap: 12px;
        margin-top: 10px;
        padding-top: 10px;
        border-top: 1px solid rgba(255, 255, 255, 0.08);
        flex-wrap: wrap;
    }
    .company-select-wrap {
        display: flex;
        align-items: center;
        gap: 6px;
    }
    .company-select {
        background: #0f172a;
        color: var(--text-primary);
        border: 1px solid var(--border-color);
        padding: 5px 12px;
        border-radius: 8px;
        font-size: 0.82rem;
        font-weight: 600;
        cursor: pointer;
        outline: none;
        transition: border-color 0.2s;
    }
    .company-select:focus {
        border-color: var(--accent-blue);
    }
    .company-pills-container {
        display: flex;
        gap: 6px;
        overflow-x: auto;
        max-width: 58vw;
        padding-bottom: 2px;
        scrollbar-width: thin;
    }
    .company-pill {
        background: transparent;
        border: 1px solid var(--border-color);
        color: var(--text-secondary);
        padding: 4px 10px;
        border-radius: 14px;
        font-size: 0.76rem;
        font-weight: 600;
        cursor: pointer;
        white-space: nowrap;
        transition: all 0.2s;
        display: inline-flex;
        align-items: center;
        gap: 5px;
    }
    .company-pill:hover {
        background: rgba(255, 255, 255, 0.08);
        color: var(--text-primary);
    }
    .company-pill.active {
        background: rgba(56, 189, 248, 0.16);
        color: #38bdf8;
        border-color: #38bdf8;
    }
    .pill-count {
        background: rgba(255, 255, 255, 0.1);
        padding: 0 5px;
        border-radius: 8px;
        font-size: 0.7rem;
    }
    .company-pill.active .pill-count {
        background: rgba(56, 189, 248, 0.3);
        color: #f8fafc;
    }
    .company-pill.pill-zero {
        opacity: 0.38;
        border-color: rgba(255, 255, 255, 0.05);
    }
    .company-pill.pill-zero:hover {
        opacity: 0.85;
    }
    .company-pill.pill-zero .pill-count {
        background: rgba(255, 255, 255, 0.05);
        color: var(--text-muted);
    }
    .search-box-wrap {
        margin-left: auto;
        position: relative;
        display: flex;
        align-items: center;
    }
    .search-icon {
        position: absolute;
        left: 9px;
        font-size: 0.78rem;
        color: var(--text-secondary);
        pointer-events: none;
    }
    .search-box {
        background: #0f172a;
        border: 1px solid var(--border-color);
        color: var(--text-primary);
        padding: 5px 26px 5px 28px;
        border-radius: 8px;
        font-size: 0.8rem;
        width: 190px;
        outline: none;
        transition: all 0.2s ease;
    }
    .search-box:focus {
        border-color: var(--accent-blue);
        width: 250px;
    }
    .clear-search-btn {
        position: absolute;
        right: 8px;
        background: transparent;
        border: none;
        color: var(--text-secondary);
        cursor: pointer;
        font-size: 0.8rem;
        padding: 0 4px;
    }
    .clear-search-btn:hover {
        color: var(--text-primary);
    }
    .filter-results-badge {
        font-size: 0.78rem;
        color: var(--text-secondary);
        margin-left: 6px;
        white-space: nowrap;
    }

    /* Experience Filter Bar & Slider */
    .filter-exp-row {
        display: flex;
        align-items: center;
        gap: 16px;
        margin-top: 10px;
        padding-top: 10px;
        border-top: 1px solid rgba(255, 255, 255, 0.08);
        flex-wrap: wrap;
    }
    .exp-title-wrap {
        display: flex;
        align-items: center;
        gap: 8px;
    }
    .exp-title {
        font-size: 0.82rem;
        font-weight: 700;
        color: #fbbf24;
        text-transform: uppercase;
        letter-spacing: 0.5px;
    }
    .exp-badge {
        background: rgba(245, 158, 11, 0.15);
        color: #fbbf24;
        border: 1px solid rgba(245, 158, 11, 0.35);
        padding: 2px 10px;
        border-radius: 12px;
        font-size: 0.78rem;
        font-weight: 600;
    }
    .exp-slider-container {
        display: flex;
        flex-direction: column;
        gap: 2px;
        min-width: 240px;
    }
    .exp-slider {
        -webkit-appearance: none;
        appearance: none;
        width: 100%;
        height: 6px;
        border-radius: 3px;
        background: #334155;
        outline: none;
        cursor: pointer;
    }
    .exp-slider::-webkit-slider-thumb {
        -webkit-appearance: none;
        appearance: none;
        width: 16px;
        height: 16px;
        border-radius: 50%;
        background: #f59e0b;
        cursor: pointer;
        box-shadow: 0 0 8px rgba(245, 158, 11, 0.6);
        transition: transform 0.1s;
    }
    .exp-slider::-webkit-slider-thumb:hover {
        transform: scale(1.2);
    }
    .exp-slider-ticks {
        display: flex;
        justify-content: space-between;
        font-size: 0.68rem;
        color: var(--text-secondary);
        padding: 0 2px;
        user-select: none;
    }
    .exp-slider-ticks span {
        cursor: pointer;
    }
    .exp-slider-ticks span:hover {
        color: var(--text-primary);
    }
    .exp-pills-wrap {
        display: flex;
        gap: 6px;
        flex-wrap: wrap;
    }
    .exp-pill {
        background: transparent;
        border: 1px solid var(--border-color);
        color: var(--text-secondary);
        padding: 3px 10px;
        border-radius: 14px;
        font-size: 0.76rem;
        font-weight: 600;
        cursor: pointer;
        transition: all 0.2s;
    }
    .exp-pill:hover {
        background: rgba(255, 255, 255, 0.08);
        color: var(--text-primary);
    }
    .exp-pill.active {
        background: rgba(245, 158, 11, 0.2);
        color: #fbbf24;
        border-color: #f59e0b;
    }
    .badge-exp {
        background: rgba(168, 85, 247, 0.15);
        color: #c084fc;
        border: 1px solid rgba(168, 85, 247, 0.3);
    }

    .tip-box {
        background: rgba(56, 189, 248, 0.08);
        border: 1px solid rgba(56, 189, 248, 0.25);
        color: #7dd3fc;
        padding: 10px 18px;
        margin: 18px 28px;
        border-radius: 8px;
        font-size: 0.85rem;
        display: flex;
        align-items: center;
        justify-content: space-between;
    }
    .container {
        max-width: 1400px;
        margin: 0 auto;
        padding: 0 28px;
    }
    .grid {
        display: grid;
        grid-template-columns: repeat(auto-fill, minmax(420px, 1fr));
        gap: 20px;
        margin-top: 15px;
    }
    .job-card {
        background: var(--bg-card);
        border: 1px solid var(--border-color);
        border-radius: 12px;
        padding: 20px;
        display: flex;
        flex-direction: column;
        justify-content: space-between;
        transition: transform 0.2s, border-color 0.2s, opacity 0.2s;
    }
    .job-card:hover {
        transform: translateY(-2px);
        border-color: #64748b;
    }
    .tier-top { border-top: 4px solid var(--accent-gold); }
    .tier-high { border-top: 4px solid var(--accent-blue); }
    .tier-good { border-top: 4px solid var(--accent-emerald); }
    
    /* Status visuals on cards */
    .job-card.card-applied {
        border-color: var(--accent-emerald);
        background: rgba(16, 185, 129, 0.05);
    }
    .job-card.card-pending {
        border-color: var(--accent-gold);
        background: rgba(245, 158, 11, 0.05);
    }
    .job-card.card-archived {
        opacity: 0.45;
    }

    .card-header {
        display: flex;
        justify-content: space-between;
        align-items: center;
        margin-bottom: 12px;
    }
    .badge-group { display: flex; gap: 8px; align-items: center; }
    .badge {
        font-size: 0.72rem;
        font-weight: 700;
        text-transform: uppercase;
        padding: 3px 8px;
        border-radius: 6px;
        letter-spacing: 0.5px;
    }
    .tier-top-badge { background: rgba(245, 158, 11, 0.2); color: #fbbf24; border: 1px solid #f59e0b; }
    .tier-high-badge { background: rgba(56, 189, 248, 0.2); color: #38bdf8; border: 1px solid #0284c7; }
    .tier-good-badge { background: rgba(16, 185, 129, 0.2); color: #34d399; border: 1px solid #059669; }
    .score-badge {
        font-size: 0.8rem;
        font-weight: 800;
        color: #f1f5f9;
        background: #0f172a;
        padding: 3px 9px;
        border-radius: 6px;
        border: 1px solid #475569;
    }
    .badge-state {
        background: #334155;
        color: #94a3b8;
    }
    .state-applied { background: rgba(16, 185, 129, 0.2); color: #34d399; border: 1px solid #10b981; }
    .state-pending { background: rgba(245, 158, 11, 0.2); color: #fbbf24; border: 1px solid #f59e0b; }
    .state-new { background: rgba(56, 189, 248, 0.15); color: #7dd3fc; }

    .company-name {
        font-weight: 700;
        font-size: 1rem;
        color: #e2e8f0;
    }
    .job-title {
        font-size: 1.15rem;
        font-weight: 600;
        margin-bottom: 8px;
    }
    .job-title a {
        color: var(--text-primary);
        text-decoration: none;
    }
    .job-title a:hover {
        color: var(--accent-blue);
        text-decoration: underline;
    }
    .meta-row {
        display: flex;
        gap: 12px;
        color: var(--text-secondary);
        font-size: 0.85rem;
        margin-bottom: 12px;
        flex-wrap: wrap;
    }
    .tags-row {
        display: flex;
        flex-wrap: wrap;
        gap: 6px;
        margin-bottom: 14px;
    }
    .tag {
        font-size: 0.72rem;
        padding: 3px 8px;
        border-radius: 6px;
        font-weight: 600;
    }
    .tag-tech { background: #334155; color: #cbd5e1; }
    .tag-remote { background: rgba(168, 85, 247, 0.2); color: #c084fc; border: 1px solid #9333ea; }
    .reasons-list {
        font-size: 0.83rem;
        color: #94a3b8;
        padding-left: 18px;
        margin-bottom: 16px;
        line-height: 1.5;
    }
    .reasons-list li { margin-bottom: 4px; }
    
    /* Interactive Checkbox & Status Row */
    .status-action-row {
        background: rgba(15, 23, 42, 0.6);
        border: 1px solid var(--border-color);
        border-radius: 8px;
        padding: 10px 12px;
        display: flex;
        justify-content: space-between;
        align-items: center;
        margin-bottom: 14px;
        gap: 10px;
    }
    .status-checkbox-label {
        display: flex;
        align-items: center;
        gap: 8px;
        cursor: pointer;
        user-select: none;
        font-size: 0.88rem;
        font-weight: 600;
        color: #f1f5f9;
    }
    .status-checkbox-label input[type="checkbox"] {
        width: 18px;
        height: 18px;
        accent-color: var(--accent-emerald);
        cursor: pointer;
    }
    .quick-status-actions {
        display: flex;
        gap: 6px;
    }
    .btn-pill {
        background: transparent;
        border: 1px solid var(--border-color);
        color: var(--text-secondary);
        padding: 4px 10px;
        border-radius: 6px;
        font-size: 0.76rem;
        font-weight: 600;
        cursor: pointer;
        transition: all 0.2s;
    }
    .btn-pill:hover {
        background: rgba(255, 255, 255, 0.08);
        color: var(--text-primary);
    }
    .btn-pill-pending.active {
        background: rgba(245, 158, 11, 0.2);
        color: #fbbf24;
        border-color: #f59e0b;
    }
    .btn-pill-archive.active {
        background: rgba(148, 163, 184, 0.2);
        color: #cbd5e1;
        border-color: #94a3b8;
    }
    .btn-pill-delete {
        border-color: rgba(244, 63, 94, 0.35);
        color: #fca5a5;
    }
    .btn-pill-delete:hover {
        background: rgba(244, 63, 94, 0.2);
        color: #f43f5e;
        border-color: #f43f5e;
    }

    .card-footer {
        border-top: 1px solid var(--border-color);
        padding-top: 14px;
        margin-top: auto;
    }
    .btn-apply {
        width: 100%;
        justify-content: center;
        background: #1e40af;
    }
    .btn-apply:hover { background: #2563eb; }

    /* Toast Notification */
    #toast {
        position: fixed;
        bottom: 24px;
        right: 28px;
        background: #059669;
        color: #ffffff;
        padding: 12px 20px;
        border-radius: 8px;
        font-weight: 600;
        font-size: 0.9rem;
        box-shadow: 0 10px 25px rgba(0,0,0,0.5);
        opacity: 0;
        transform: translateY(20px);
        transition: all 0.3s cubic-bezier(0.16, 1, 0.3, 1);
        z-index: 1000;
        display: flex;
        align-items: center;
        gap: 8px;
    }
    #toast.show {
        opacity: 1;
        transform: translateY(0);
    }
</style>
<script>
    const API_BASE = "http://127.0.0.1:5050";
    let currentFilter = "new";
    let currentCompany = "all";
    let currentSearch = "";
    let currentMaxExp = 2; // Default to 2 years

    function handleExpSlider(val) {
        setExp(parseInt(val));
    }

    function setExp(val) {
        currentMaxExp = parseInt(val);
        const slider = document.getElementById("exp-slider");
        if (slider) slider.value = currentMaxExp;

        const badge = document.getElementById("exp-badge");
        if (badge) {
            if (currentMaxExp === 1) badge.textContent = "≤ 1 Year (Early Career / Intern)";
            else if (currentMaxExp === 2) badge.textContent = "≤ 2 Years (Target Fit: __YEARS__ yrs)";
            else if (currentMaxExp === 3) badge.textContent = "≤ 3 Years (Includes Mid-Level & IBM)";
            else if (currentMaxExp === 4) badge.textContent = "≤ 4 Years (Mid-Level)";
            else if (currentMaxExp === 5) badge.textContent = "≤ 5 Years (Senior/Lead)";
            else badge.textContent = "All Experience Levels";
        }

        document.querySelectorAll(".exp-pill").forEach(p => {
            const pExp = parseInt(p.getAttribute("data-exp"));
            p.classList.toggle("active", pExp === currentMaxExp);
        });

        applyCombinedFilters();
    }

    function showToast(text, isError = false) {
        const toast = document.getElementById("toast");
        toast.textContent = text;
        toast.style.background = isError ? "#e11d48" : "#059669";
        toast.classList.add("show");
        setTimeout(() => toast.classList.remove("show"), 2400);
    }

    async function setJobStatus(jobId, newStatus, element) {
        const card = document.getElementById("job-card-" + jobId);
        if (!card) return;

        try {
            const resp = await fetch(`${API_BASE}/api/status`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ id: jobId, status: newStatus })
            });
            const data = await resp.json();
            if (data.success) {
                applyCardVisualState(card, newStatus);
                updateCounts(data.summary);
                showToast(`✅ Status updated to: ${newStatus.toUpperCase()}`);
            } else {
                throw new Error(data.error || "Failed");
            }
        } catch (err) {
            // Server offline or static file mode: persist locally
            localStorage.setItem("job_status_" + jobId, newStatus);
            applyCardVisualState(card, newStatus);
            showToast(`💾 Saved locally (${newStatus.toUpperCase()})`);
        }
    }

    function toggleApplied(jobId, checkbox) {
        const newStatus = checkbox.checked ? "applied" : "new";
        setJobStatus(jobId, newStatus, checkbox);
    }

    async function deleteJob(jobId, element) {
        if (!confirm("Are you sure you want to delete this job? It will be removed permanently from your database.")) {
            return;
        }
        const card = document.getElementById("job-card-" + jobId);
        try {
            const resp = await fetch(`${API_BASE}/api/delete`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ id: jobId })
            });
            const data = await resp.json();
            if (data.success) {
                removeCard(card);
                updateCounts(data.summary);
                showToast("🗑️ Job permanently deleted");
            } else {
                throw new Error(data.error || "Failed");
            }
        } catch (err) {
            removeCard(card);
            showToast("🗑️ Job removed from view");
        }
    }

    function removeCard(card) {
        if (!card) return;
        card.style.transition = "all 0.3s ease";
        card.style.opacity = "0";
        card.style.transform = "scale(0.9)";
        setTimeout(() => { card.remove(); }, 300);
    }

    function applyCardVisualState(card, newStatus) {
        const jobId = card.getAttribute("data-id");
        card.setAttribute("data-status", newStatus);
        
        const checkbox = card.querySelector(".apply-checkbox");
        const statusText = document.getElementById("status-text-" + jobId);
        const stateBadge = document.getElementById("badge-status-" + jobId);
        
        card.classList.remove("card-applied", "card-pending", "card-archived");
        stateBadge.className = `badge badge-state state-${newStatus}`;
        stateBadge.textContent = newStatus.toUpperCase();

        if (newStatus === "applied") {
            card.classList.add("card-applied");
            if (checkbox) checkbox.checked = true;
            if (statusText) statusText.textContent = "✅ Applied";
        } else if (newStatus === "pending") {
            card.classList.add("card-pending");
            if (checkbox) checkbox.checked = false;
            if (statusText) statusText.textContent = "⬜ Mark as Applied";
        } else if (newStatus === "archived") {
            card.classList.add("card-archived");
            if (checkbox) checkbox.checked = false;
            if (statusText) statusText.textContent = "⬜ Mark as Applied";
        } else {
            if (checkbox) checkbox.checked = false;
            if (statusText) statusText.textContent = "⬜ Mark as Applied";
        }

        // Re-apply combined filters
        applyCombinedFilters();
    }

    function applyCombinedFilters() {
        const cards = document.querySelectorAll(".job-card");
        let visibleCount = 0;
        const q = currentSearch.trim().toLowerCase();
        const companyCounts = {};
        const statusCounts = { new: 0, pending: 0, applied: 0, archived: 0, all: 0 };
        let totalCompanyMatching = 0;

        cards.forEach(card => {
            const cardStatus = card.getAttribute("data-status") || "new";
            const cardCompany = (card.getAttribute("data-company") || "").trim();
            const cardCompLower = cardCompany.toLowerCase();
            const cardExp = parseFloat(card.getAttribute("data-min-exp") || "2.0");
            const cardText = card.innerText.toLowerCase();

            const matchStatus = (currentFilter === "all") || (cardStatus === currentFilter);
            const matchCompany = (currentCompany === "all") || (cardCompLower === currentCompany.toLowerCase());
            const matchExp = (currentMaxExp >= 6) || (cardExp <= currentMaxExp);
            const matchSearch = (!q) || (cardText.includes(q));

            // Visible cards under all current filters
            if (matchStatus && matchCompany && matchExp && matchSearch) {
                card.style.display = "flex";
                visibleCount++;
            } else {
                card.style.display = "none";
            }

            // Company count: matches the experience filter, current status tab, and search query
            if (matchExp && matchStatus && matchSearch) {
                companyCounts[cardCompLower] = (companyCounts[cardCompLower] || 0) + 1;
                totalCompanyMatching++;
            }

            // Status counts for selected experience filter and search query
            if (matchExp && matchSearch) {
                if (statusCounts[cardStatus] !== undefined) {
                    statusCounts[cardStatus]++;
                }
                statusCounts.all++;
            }
        });

        // Sync status tab buttons & dynamic experience counts
        document.querySelectorAll(".tab-btn").forEach(btn => {
            btn.classList.toggle("active", btn.getAttribute("data-tab") === currentFilter);
        });
        const countNew = document.getElementById("count-new");
        if (countNew) countNew.textContent = statusCounts.new || 0;
        const countPending = document.getElementById("count-pending");
        if (countPending) countPending.textContent = statusCounts.pending || 0;
        const countApplied = document.getElementById("count-applied");
        if (countApplied) countApplied.textContent = statusCounts.applied || 0;
        const countAll = document.getElementById("count-all");
        if (countAll) countAll.textContent = statusCounts.all || 0;

        // Sync company pill buttons with dynamic counts and adaptive order
        document.querySelectorAll(".company-pill").forEach(p => {
            const c = p.getAttribute("data-company") || "all";
            const pillCount = p.querySelector(".pill-count");
            p.classList.toggle("active", c.toLowerCase() === currentCompany.toLowerCase());
            if (c === "all") {
                if (pillCount) pillCount.textContent = totalCompanyMatching;
                p.style.order = -999999;
            } else {
                const cnt = companyCounts[c.toLowerCase()] || 0;
                if (pillCount) pillCount.textContent = cnt;
                p.classList.toggle("pill-zero", cnt === 0);
                p.style.order = cnt > 0 ? -cnt : 1000;
            }
        });

        // Sync company select dropdown with dynamic counts
        const select = document.getElementById("company-select");
        if (select) {
            Array.from(select.options).forEach(opt => {
                const optComp = opt.value;
                if (optComp === "all") {
                    opt.textContent = `🏢 All Companies (${totalCompanyMatching})`;
                } else {
                    const cnt = companyCounts[optComp.toLowerCase()] || 0;
                    opt.textContent = `${optComp} (${cnt})`;
                }
            });
            if (select.value.toLowerCase() !== currentCompany.toLowerCase()) {
                select.value = currentCompany;
            }
        }

        // Show/hide clear search button
        const clearBtn = document.getElementById("clear-search-btn");
        if (clearBtn) {
            clearBtn.style.display = currentSearch ? "block" : "none";
        }

        // Update visible count badge
        const countVisible = document.getElementById("count-visible");
        if (countVisible) {
            countVisible.textContent = visibleCount;
        }
    }

    function filterTab(status) {
        currentFilter = status;
        applyCombinedFilters();
    }

    function selectCompany(company) {
        currentCompany = company;
        applyCombinedFilters();
    }

    function handleSearch(query) {
        currentSearch = query;
        applyCombinedFilters();
    }

    function clearSearch() {
        currentSearch = "";
        const input = document.getElementById("quick-search");
        if (input) input.value = "";
        applyCombinedFilters();
    }

    function updateCounts(summary) {
        if (!summary) return;
        applyCombinedFilters();
    }

    function openTabs(limit) {
        // Collect visible links under the current filter
        const visibleCards = Array.from(document.querySelectorAll(".job-card")).filter(c => c.style.display !== "none");
        const links = visibleCards.map(c => c.querySelector(".apply-link")?.href).filter(Boolean);
        const toOpen = limit ? links.slice(0, limit) : links;
        if (!toOpen.length) {
            alert('No jobs visible in this tab to open!');
            return;
        }
        toOpen.forEach((url, i) => {
            setTimeout(() => {
                window.open(url, '_blank');
            }, i * 160);
        });
    }

    function copyAllLinks() {
        const visibleCards = Array.from(document.querySelectorAll(".job-card")).filter(c => c.style.display !== "none");
        const links = visibleCards.map(c => c.querySelector(".apply-link")?.href).filter(Boolean);
        navigator.clipboard.writeText(links.join('\\n')).then(() => {
            const btn = document.getElementById('btn-copy');
            btn.textContent = '✅ Copied ' + links.length + ' Links!';
            setTimeout(() => { btn.textContent = '📋 Copy Links'; }, 2000);
        });
    }

    function trackClick(jobId) {
        // Optional quick-save on click
    }

    // On page load, fetch latest summary and apply initial filter (defaults to New)
    document.addEventListener("DOMContentLoaded", () => {
        fetch(`${API_BASE}/api/summary`).then(r => r.json()).then(updateCounts).catch(() => {});
        applyCombinedFilters();
    });
</script>
</head>
<body>
    <div class="sticky-header">
        <div class="header-top">
            <div class="header-info">
                <h1>🎯 Curated Engineering Radar</h1>
                <p>__DATE_STR__ • __TOTAL_JOBS__ Curated Opportunities </p>
            </div>
            <div class="action-group">
                <button class="btn btn-gold" onclick="openTabs(5)">🚀 Open Top 5 Tabs</button>
                <button class="btn btn-emerald" onclick="openTabs(10)">⚡ Open Top 10 Tabs</button>
                <button class="btn" onclick="openTabs(null)">🌐 Open All Tabs</button>
                <button id="btn-copy" class="btn btn-ghost" onclick="copyAllLinks()">📋 Copy Links</button>
            </div>
        </div>
        <div class="filter-bar">
            <button class="tab-btn active" data-tab="new" onclick="filterTab('new')">🎯 To Apply <span class="tab-count" id="count-new">__COUNT_NEW__</span></button>
            <button class="tab-btn" data-tab="pending" onclick="filterTab('pending')">⏳ Pending Review <span class="tab-count" id="count-pending">__COUNT_PENDING__</span></button>
            <button class="tab-btn" data-tab="applied" onclick="filterTab('applied')">✅ Applied <span class="tab-count" id="count-applied">__COUNT_APPLIED__</span></button>
            <button class="tab-btn" data-tab="archived" onclick="filterTab('archived')">📁 Archived</button>
            <button class="tab-btn" data-tab="all" onclick="filterTab('all')">🌐 All Opportunities <span class="tab-count" id="count-all">__TOTAL_JOBS__</span></button>
        </div>
        <div class="filter-company-row">
            <div class="company-select-wrap">
                <select id="company-select" class="company-select" onchange="selectCompany(this.value)">
                    <option value="all">🏢 All Companies (__TOTAL_JOBS__)</option>
                    __COMPANY_OPTIONS__
                </select>
            </div>
            <div class="company-pills-container">
                <button type="button" class="company-pill active" data-company="all" onclick="selectCompany('all')">All <span class="pill-count">__TOTAL_JOBS__</span></button>
                __COMPANY_PILLS__
            </div>
            <div class="search-box-wrap">
                <span class="search-icon">🔍</span>
                <input type="text" id="quick-search" class="search-box" placeholder="Filter title or tech..." oninput="handleSearch(this.value)">
                <button type="button" id="clear-search-btn" class="clear-search-btn" onclick="clearSearch()" style="display: none;">✕</button>
            </div>
            <span class="filter-results-badge">Showing <strong id="count-visible">__TOTAL_JOBS__</strong></span>
        </div>
        <div class="filter-exp-row">
            <div class="exp-title-wrap">
                <span class="exp-icon">⏳</span>
                <span class="exp-title">Experience:</span>
                <span id="exp-badge" class="exp-badge">≤ 2 Years (Target Fit: __YEARS__ yrs)</span>
            </div>
            <div class="exp-slider-container">
                <input type="range" id="exp-slider" class="exp-slider" min="1" max="6" step="1" value="2" oninput="handleExpSlider(this.value)">
                <div class="exp-slider-ticks">
                    <span onclick="setExp(1)">1 Yr</span>
                    <span onclick="setExp(2)">2 Yrs (Fit)</span>
                    <span onclick="setExp(3)">3 Yrs (Mid)</span>
                    <span onclick="setExp(4)">4 Yrs</span>
                    <span onclick="setExp(5)">5 Yrs</span>
                    <span onclick="setExp(6)">All</span>
                </div>
            </div>
            <div class="exp-pills-wrap">
                <button type="button" class="exp-pill" data-exp="1" onclick="setExp(1)">≤ 1 Yr</button>
                <button type="button" class="exp-pill active" data-exp="2" onclick="setExp(2)">≤ 2 Yrs (Fit)</button>
                <button type="button" class="exp-pill" data-exp="3" onclick="setExp(3)">≤ 3 Yrs (Mid / IBM)</button>
                <button type="button" class="exp-pill" data-exp="5" onclick="setExp(5)">≤ 5 Yrs</button>
                <button type="button" class="exp-pill" data-exp="6" onclick="setExp(6)">All Roles</button>
            </div>
        </div>
    </div>

    <div class="tip-box">
        <span>💡 <strong>Interactive UI:</strong> Click any <strong>Company Pill</strong> or choose from the dropdown to filter by company. Check the <strong>[⬜ Mark as Applied]</strong> box or click <strong>🗑️ Delete</strong> to organize your pipeline.</span>
    </div>

    <div class="container">
        <div class="grid">
            __CARDS_HTML__
        </div>
    </div>

    <div id="toast"></div>
</body>
</html>
"""
        subs = {"__DATE_STR__": date_str, "__TOTAL_JOBS__": str(len(top_jobs)), "__COUNT_NEW__": str(counts["new"]),
                "__COUNT_PENDING__": str(counts["pending"]), "__COUNT_APPLIED__": str(counts["applied"]),
                "__COMPANY_OPTIONS__": company_options_html, "__COMPANY_PILLS__": company_pills_html,
                "__CARDS_HTML__": "".join(cards_html), "__YEARS__": _target_years()}
        # one pass, so scraped text that happens to contain "__CARDS_HTML__" is never substituted again
        html_content = re.sub(r"__[A-Z_]+__", lambda m: subs.get(m.group(0), m.group(0)), template)

        with open(report_file, "w", encoding="utf-8") as f:
            f.write(html_content)
        with open(latest_file, "w", encoding="utf-8") as f:
            f.write(html_content)

        logger.info(f"HTML digest saved to: {report_file} and {latest_file}")
        return report_file

    def generate_all_reports(self, summary: CrawlSummary, top_jobs: List[Job]) -> dict:
        md_file = self.generate_markdown_report(summary, top_jobs)
        html_file = self.generate_html_report(summary, top_jobs)
        links_file = self.generate_links_file(top_jobs)
        return {
            "markdown": md_file,
            "html": html_file,
            "links": links_file
        }

    def display_terminal_summary(self, summary: CrawlSummary, top_jobs: List[Job]):
        console.print(Panel(
            f"[bold green]Crawl Completed Successfully[/bold green]\n"
            f"Companies: [cyan]{summary.successful_companies}/{summary.total_companies}[/cyan] | "
            f"Jobs Scanned: [yellow]{summary.total_jobs_scanned}[/yellow] | "
            f"New Jobs: [bold magenta]{summary.new_jobs_found}[/bold magenta] | "
            f"Curated Matches: [bold green]{len(top_jobs)}[/bold green]",
            title="🎯 Daily Job Crawler & Ranker",
            border_style="bright_blue"
        ))

        table = Table(title="Top Recommended Opportunities", border_style="dim")
        table.add_column("Score", justify="center", style="bold green", width=7)
        table.add_column("Tier", justify="center", width=12)
        table.add_column("Company", style="cyan", width=16)
        table.add_column("Role Title", style="white", width=36)
        table.add_column("Location", style="yellow", width=20)
        table.add_column("Key Stack", style="magenta", width=24)
        table.add_column("Link", style="blue")

        for job in top_jobs[:15]:
            tier_style = "bold red" if job.tier == "TOP_TIER" else ("bold yellow" if job.tier == "HIGH_MATCH" else "green")
            stack = ", ".join(job.key_technologies[:3]) if job.key_technologies else "-"
            table.add_row(
                str(job.score),
                f"[{tier_style}]{job.tier}[/{tier_style}]",
                rich_escape(job.company),
                rich_escape(job.title[:34] + ("..." if len(job.title) > 34 else "")),
                rich_escape(job.location[:18] + ("..." if len(job.location) > 18 else "")),
                rich_escape(stack),
                f"[link={rich_escape(job.url)}]Apply[/link]"
            )

        console.print(table)

    def _format_job_entry(self, job: Job) -> List[str]:
        remote_badge = " `Remote`" if job.is_remote else ""
        tech_badge = f" • **Stack:** `{', '.join(job.key_technologies[:6])}`" if job.key_technologies else ""
        reasons = " • ".join(job.summary_reasons) if job.summary_reasons else "High overall score"
        
        return [
            f"### [{_md(job.title)}]({job.url})",
            f"- **Company:** **{job.company}** | **Location:** {job.location}{remote_badge} | **Seniority:** {job.seniority or 'N/A'}",
            f"- **Match Score:** `{job.score} / 100` ({job.tier}){tech_badge}",
            f"- **Why this job:** _{reasons}_",
            f"- **Application Link:** <{job.url}>",
            ""
        ]
