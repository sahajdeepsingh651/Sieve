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
