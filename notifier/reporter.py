import os
import logging
from datetime import datetime
from typing import List
from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich.text import Text
from models import Job, CrawlSummary
from config import REPORTS_DIR

logger = logging.getLogger(__name__)
console = Console()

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
            "> Automated intelligence crawl across 30 premier tech & infrastructure engineering companies.",
            "",
            "## 📊 Executive Crawl Summary",
            f"- **Companies Monitored:** {summary.total_companies} ({summary.successful_companies} active, {summary.failed_companies} failed)",
            f"- **Total Opportunities Scanned:** {summary.total_jobs_scanned}",
            f"- **New Opportunities Discovered Today:** {summary.new_jobs_found}",
            f"- **Curated High-Value Matches (Score ≥ 55):** {len(top_jobs)}",
            "",
            "---",
            ""
        ]

        # Top Tier Section
        if top_tier:
            lines.append("## 🏆 Top Tier Recommendations (Score ≥ 75)")
            lines.append("Highest priority roles matching core distributed systems, cloud architecture, and modern tech stacks.")
            lines.append("")
            for job in top_tier:
                lines.extend(self._format_job_entry(job))
            lines.append("")

        # High Match Section
        if high_tier:
            lines.append("## ⚡ High-Value Engineering Roles (Score 65 - 74)")
            lines.append("Strong technical alignment and ownership scope.")
            lines.append("")
            for job in high_tier:
                lines.extend(self._format_job_entry(job))
            lines.append("")

        # Good Match Section
        if good_tier:
            lines.append("## 🚀 Relevant Engineering Openings (Score 55 - 64)")
            lines.append("")
            lines.append("| Company | Title | Location | Seniority | Score | Link |")
            lines.append("| :--- | :--- | :--- | :--- | :---: | :--- |")
            for job in good_tier:
                loc = job.location.split(",")[0] if job.location else "Global"
                remote_tag = " (Remote)" if job.is_remote and "remote" not in loc.lower() else ""
                lines.append(f"| **{job.company}** | {job.title} | {loc}{remote_tag} | {job.seniority or 'N/A'} | `{job.score}` | [Apply]({job.url}) |")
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
        
        cards_html = []
        for job in top_jobs:
            tier_class = "tier-top" if job.tier == "TOP_TIER" else ("tier-high" if job.tier == "HIGH_MATCH" else "tier-good")
            tech_tags = "".join(f'<span class="tag tag-tech">{t}</span>' for t in job.key_technologies[:6])
            reasons_html = "".join(f'<li>{r}</li>' for r in job.summary_reasons)
            loc_str = job.location or "Global"
            remote_tag = '<span class="tag tag-remote">Remote</span>' if job.is_remote else ""
            
            card = f"""
            <div class="job-card {tier_class}">
                <div class="card-header">
                    <div class="badge-group">
                        <span class="badge {tier_class}-badge">{job.tier.replace('_', ' ')}</span>
                        <span class="score-badge">{job.score} / 100</span>
                    </div>
                    <span class="company-name">{job.company}</span>
                </div>
                <h3 class="job-title"><a href="{job.url}" target="_blank" class="apply-link">{job.title}</a></h3>
                <div class="meta-row">
                    <span>📍 {loc_str}</span>
                    {remote_tag}
                    <span>💼 {job.seniority or 'SDE (1-2 yrs)'}</span>
                </div>
                <div class="tags-row">
                    {tech_tags}
                </div>
                <ul class="reasons-list">
                    {reasons_html}
                </ul>
                <div class="card-footer">
                    <a href="{job.url}" target="_blank" class="btn btn-apply">Apply on {job.company} ↗</a>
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
        background: rgba(15, 23, 42, 0.92);
        backdrop-filter: blur(12px);
        border-bottom: 1px solid var(--border-color);
        padding: 16px 28px;
        display: flex;
        justify-content: space-between;
        align-items: center;
        flex-wrap: wrap;
        gap: 16px;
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
        padding: 9px 16px;
        border-radius: 8px;
        font-size: 0.88rem;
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
    .tip-box {
        background: rgba(56, 189, 248, 0.08);
        border: 1px solid rgba(56, 189, 248, 0.25);
        color: #7dd3fc;
        padding: 10px 18px;
        margin: 20px 28px;
        border-radius: 8px;
        font-size: 0.85rem;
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
        transition: transform 0.2s, border-color 0.2s;
    }
    .job-card:hover {
        transform: translateY(-2px);
        border-color: #64748b;
    }
    .tier-top { border-top: 4px solid var(--accent-gold); }
    .tier-high { border-top: 4px solid var(--accent-blue); }
    .tier-good { border-top: 4px solid var(--accent-emerald); }
    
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
</style>
<script>
    function openTabs(limit) {
        const links = Array.from(document.querySelectorAll('.apply-link')).map(a => a.href);
        const toOpen = limit ? links.slice(0, limit) : links;
        if (!toOpen.length) {
            alert('No links found to open!');
            return;
        }
        toOpen.forEach((url, i) => {
            setTimeout(() => {
                window.open(url, '_blank');
            }, i * 160);
        });
    }

    function copyAllLinks() {
        const links = Array.from(document.querySelectorAll('.apply-link')).map(a => a.href);
        navigator.clipboard.writeText(links.join('\\n')).then(() => {
            const btn = document.getElementById('btn-copy');
            btn.textContent = '✅ Copied ' + links.length + ' Links!';
            setTimeout(() => { btn.textContent = '📋 Copy All Links'; }, 2000);
        });
    }
</script>
</head>
<body>
    <div class="sticky-header">
        <div class="header-info">
            <h1>🎯 Curated Engineering Radar</h1>
            <p>__DATE_STR__ • __TOTAL_JOBS__ Curated Opportunities • Sahaj Deep Singh (1-2 yrs)</p>
        </div>
        <div class="action-group">
            <button class="btn btn-gold" onclick="openTabs(5)">🚀 Open Top 5 Tabs</button>
            <button class="btn btn-emerald" onclick="openTabs(10)">⚡ Open Top 10 Tabs</button>
            <button class="btn" onclick="openTabs(null)">🌐 Open All Tabs</button>
            <button id="btn-copy" class="btn btn-ghost" onclick="copyAllLinks()">📋 Copy Links</button>
        </div>
    </div>

    <div class="tip-box">
        💡 <strong>Quick Multi-Tab Tip:</strong> Clicking the buttons above will open each job in its own tab in Firefox. If Firefox blocks opening multiple tabs at once on your first click, click the <em>"Options / Allow pop-ups"</em> notification in the URL bar.
    </div>

    <div class="container">
        <div class="grid">
            __CARDS_HTML__
        </div>
    </div>
</body>
</html>
"""
        html_content = template.replace("__DATE_STR__", date_str)\
                               .replace("__TOTAL_JOBS__", str(len(top_jobs)))\
                               .replace("__CARDS_HTML__", "".join(cards_html))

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
                job.company,
                job.title[:34] + ("..." if len(job.title) > 34 else ""),
                job.location[:18] + ("..." if len(job.location) > 18 else ""),
                stack,
                f"[link={job.url}]Apply[/link]"
            )

        console.print(table)

    def _format_job_entry(self, job: Job) -> List[str]:
        remote_badge = " `Remote`" if job.is_remote else ""
        tech_badge = f" • **Stack:** `{', '.join(job.key_technologies[:6])}`" if job.key_technologies else ""
        reasons = " • ".join(job.summary_reasons) if job.summary_reasons else "High overall score"
        
        return [
            f"### [{job.title}]({job.url})",
            f"- **Company:** **{job.company}** | **Location:** {job.location}{remote_badge} | **Seniority:** {job.seniority or 'N/A'}",
            f"- **Match Score:** `{job.score} / 100` ({job.tier}){tech_badge}",
            f"- **Why this job:** _{reasons}_",
            f"- **Application Link:** <{job.url}>",
            ""
        ]
