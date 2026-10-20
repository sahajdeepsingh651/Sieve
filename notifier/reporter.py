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
        counts = {"new": 0, "pending": 0, "applied": 0, "archived": 0, "total": len(top_jobs)}
        
        for job in top_jobs:
            status = job.status or "new"
            if status in counts:
                counts[status] += 1
            else:
                counts["new"] += 1
                
            tier_class = "tier-top" if job.tier == "TOP_TIER" else ("tier-high" if job.tier == "HIGH_MATCH" else "tier-good")
            tech_tags = "".join(f'<span class="tag tag-tech">{t}</span>' for t in job.key_technologies[:6])
            reasons_html = "".join(f'<li>{r}</li>' for r in job.summary_reasons)
            loc_str = job.location or "Global"
            remote_tag = '<span class="tag tag-remote">Remote</span>' if job.is_remote else ""
            
            is_applied = (status == "applied")
            is_pending = (status == "pending")
            is_archived = (status == "archived")
            checked_attr = "checked" if is_applied else ""
            status_text = "✅ Applied" if is_applied else "⬜ Mark as Applied"
            card_extra_class = "card-applied" if is_applied else ("card-pending" if is_pending else ("card-archived" if is_archived else ""))
            
            card = f"""
            <div id="job-card-{job.id}" class="job-card {tier_class} {card_extra_class}" data-id="{job.id}" data-status="{status}">
                <div class="card-header">
                    <div class="badge-group">
                        <span class="badge {tier_class}-badge">{job.tier.replace('_', ' ')}</span>
                        <span class="score-badge">{job.score} / 100</span>
                        <span id="badge-status-{job.id}" class="badge badge-state state-{status}">{status.upper()}</span>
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
                <div class="status-action-row">
                    <label class="status-checkbox-label">
                        <input type="checkbox" class="apply-checkbox" onchange="toggleApplied('{job.id}', this)" {checked_attr}>
                        <span class="custom-check"></span>
                        <span class="status-text" id="status-text-{job.id}">{status_text}</span>
                    </label>
                    <div class="quick-status-actions">
                        <button type="button" class="btn-pill btn-pill-pending {'active' if is_pending else ''}" onclick="setJobStatus('{job.id}', 'pending', this)">⏳ Pending</button>
                        <button type="button" class="btn-pill btn-pill-archive {'active' if is_archived else ''}" onclick="setJobStatus('{job.id}', 'archived', this)">📁 Archive</button>
                    </div>
                </div>
                <div class="card-footer">
                    <a href="{job.url}" target="_blank" class="btn btn-apply" onclick="trackClick('{job.id}')">Apply on {job.company} ↗</a>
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

        // Apply current active tab filter
        if (currentFilter !== "all" && currentFilter !== newStatus) {
            card.style.display = "none";
        } else {
            card.style.display = "flex";
        }
    }

    function filterTab(status) {
        currentFilter = status;
        document.querySelectorAll(".tab-btn").forEach(btn => {
            btn.classList.toggle("active", btn.getAttribute("data-tab") === status);
        });

        const cards = document.querySelectorAll(".job-card");
        cards.forEach(card => {
            const cardStatus = card.getAttribute("data-status") || "new";
            if (status === "all") {
                card.style.display = "flex";
            } else if (status === cardStatus) {
                card.style.display = "flex";
            } else {
                card.style.display = "none";
            }
        });
    }

    function updateCounts(summary) {
        if (!summary) return;
        const countNew = document.getElementById("count-new");
        const countPending = document.getElementById("count-pending");
        const countApplied = document.getElementById("count-applied");
        const countAll = document.getElementById("count-all");
        
        if (countNew) countNew.textContent = summary.new || 0;
        if (countPending) countPending.textContent = summary.pending || 0;
        if (countApplied) countApplied.textContent = summary.applied || 0;
        if (countAll) countAll.textContent = summary.total || 0;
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
        filterTab("new");
    });
</script>
</head>
<body>
    <div class="sticky-header">
        <div class="header-top">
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
        <div class="filter-bar">
            <button class="tab-btn active" data-tab="new" onclick="filterTab('new')">🎯 To Apply <span class="tab-count" id="count-new">__COUNT_NEW__</span></button>
            <button class="tab-btn" data-tab="pending" onclick="filterTab('pending')">⏳ Pending Review <span class="tab-count" id="count-pending">__COUNT_PENDING__</span></button>
            <button class="tab-btn" data-tab="applied" onclick="filterTab('applied')">✅ Applied <span class="tab-count" id="count-applied">__COUNT_APPLIED__</span></button>
            <button class="tab-btn" data-tab="archived" onclick="filterTab('archived')">📁 Archived</button>
            <button class="tab-btn" data-tab="all" onclick="filterTab('all')">🌐 All Opportunities <span class="tab-count" id="count-all">__TOTAL_JOBS__</span></button>
        </div>
    </div>

    <div class="tip-box">
        <span>💡 <strong>Interactive UI:</strong> Click the <strong>[⬜ Mark as Applied]</strong> checkbox next to any job to instantly mark it as applied in the database without touching a terminal.</span>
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
        html_content = template.replace("__DATE_STR__", date_str)\
                               .replace("__TOTAL_JOBS__", str(len(top_jobs)))\
                               .replace("__COUNT_NEW__", str(counts["new"]))\
                               .replace("__COUNT_PENDING__", str(counts["pending"]))\
                               .replace("__COUNT_APPLIED__", str(counts["applied"]))\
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
