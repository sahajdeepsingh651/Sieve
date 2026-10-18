import os
import sys
import argparse
import logging
from engine import CrawlEngine
from db.storage import JobStorage
from notifier.reporter import DigestReporter
from config import COMPANIES, LOGS_DIR

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(os.path.join(LOGS_DIR, "crawler.log"), encoding="utf-8")
    ]
)

def main():
    parser = argparse.ArgumentParser(description="🎯 Agentic Job Crawler & Ranking Intelligence System")
    subparsers = parser.add_subparsers(dest="command", help="Available subcommands")

    # Command: run
    run_parser = subparsers.add_parser("run", help="Execute the daily job crawl and ranker")
    run_parser.add_argument("-c", "--companies", help="Comma-separated list of companies to crawl (default: all 30)")
    run_parser.add_argument("-w", "--workers", type=int, default=5, help="Number of concurrent workers (default: 5)")
    run_parser.add_argument("--min-score", type=float, default=55.0, help="Minimum score for report inclusion")

    # Command: digest
    digest_parser = subparsers.add_parser("digest", help="View current top-ranked jobs from the database")
    digest_parser.add_argument("-l", "--limit", type=int, default=25, help="Number of jobs to display (default: 25)")
    digest_parser.add_argument("--min-score", type=float, default=55.0, help="Minimum score threshold (default: 55)")
    digest_parser.add_argument("--new-only", action="store_true", help="Show only newly discovered jobs")

    # Command: search
    search_parser = subparsers.add_parser("search", help="Search indexed jobs by title or technology keyword")
    search_parser.add_argument("keyword", help="Search keyword (e.g., 'distributed', 'rust', 'kafka')")
    search_parser.add_argument("-l", "--limit", type=int, default=20, help="Number of search results (default: 20)")

    # Command: open
    open_parser = subparsers.add_parser("open", help="Launch top matching jobs directly in Firefox or browser tabs")
    open_parser.add_argument("-l", "--limit", type=int, default=10, help="Number of jobs to open in tabs (default: 10)")
    open_parser.add_argument("--html", action="store_true", help="Open the interactive HTML dashboard instead of individual tabs")
    open_parser.add_argument("--min-score", type=float, default=55.0, help="Minimum score threshold (default: 55)")

    # Command: urls
    urls_parser = subparsers.add_parser("urls", help="Output plain text URLs of top jobs for piping into Firefox")
    urls_parser.add_argument("-l", "--limit", type=int, default=10, help="Number of URLs to output (default: 10)")
    urls_parser.add_argument("--min-score", type=float, default=55.0, help="Minimum score threshold (default: 55)")

    # Command: profile
    subparsers.add_parser("profile", help="Display candidate profile and parsed resume capabilities")

    # Command: companies
    subparsers.add_parser("companies", help="List all 30 monitored tech companies and crawler types")

    # Command: cron
    cron_parser = subparsers.add_parser("cron", help="Generate or install cron job configuration")
    cron_parser.add_argument("--install", action="store_true", help="Install into user crontab to run daily at 08:00 AM")

    args = parser.parse_args()

    if args.command == "run" or args.command is None:
        comp_filter = [c.strip() for c in args.companies.split(",")] if getattr(args, "companies", None) else None
        engine = CrawlEngine()
        if hasattr(args, "min_score"):
            engine.scorer.min_threshold = args.min_score
        workers = getattr(args, "workers", 5)
        engine.run(company_filter=comp_filter, max_workers=workers)

    elif args.command == "digest":
        storage = JobStorage()
        reporter = DigestReporter()
        jobs = storage.get_top_jobs(limit=args.limit, min_score=args.min_score, only_new=args.new_only)
        from models import CrawlSummary
        from datetime import datetime
        dummy_summary = CrawlSummary(
            run_id="view_digest",
            started_at=datetime.now().isoformat(),
            total_companies=len(COMPANIES),
            successful_companies=len(COMPANIES),
            total_jobs_scanned=len(jobs),
            new_jobs_found=len([j for j in jobs if j.is_new]),
            top_ranked_jobs=len(jobs)
        )
        reports = reporter.generate_all_reports(dummy_summary, jobs)
        reporter.display_terminal_summary(dummy_summary, jobs)
        print("\n📄 Generated Reports & Quick Launchers:")
        print(f"  • HTML Dashboard : firefox {reports['html']}")
        print(f"  • Markdown Report: {reports['markdown']}")
        print(f"  • Top Links List : {reports['links']}")

    elif args.command == "open":
        import subprocess
        storage = JobStorage()
        reporter = DigestReporter()
        jobs = storage.get_top_jobs(limit=args.limit, min_score=args.min_score)
        if not jobs:
            print("❌ No matching jobs found.")
            return

        from models import CrawlSummary
        from datetime import datetime
        dummy_summary = CrawlSummary(
            run_id="open",
            started_at=datetime.now().isoformat(),
            total_companies=len(COMPANIES),
            successful_companies=len(COMPANIES),
            total_jobs_scanned=len(jobs),
            top_ranked_jobs=len(jobs)
        )
        reports = reporter.generate_all_reports(dummy_summary, jobs)

        if args.html:
            print(f"🌐 Launching interactive HTML dashboard in Firefox: {reports['html']}")
            subprocess.Popen(["firefox", reports["html"]])
        else:
            urls = [j.url for j in jobs[:args.limit] if j.url]
            print(f"🚀 Opening {len(urls)} job postings directly in Firefox tabs...")
            subprocess.Popen(["firefox"] + urls)

    elif args.command == "urls":
        storage = JobStorage()
        jobs = storage.get_top_jobs(limit=args.limit, min_score=args.min_score)
        for j in jobs:
            if j.url:
                print(j.url)

    elif args.command == "search":
        storage = JobStorage()
        reporter = DigestReporter()
        jobs = storage.search_jobs(args.keyword, limit=args.limit)
        from models import CrawlSummary
        from datetime import datetime
        dummy_summary = CrawlSummary(
            run_id="search",
            started_at=datetime.now().isoformat(),
            total_companies=len(COMPANIES),
            successful_companies=len(COMPANIES),
            total_jobs_scanned=len(jobs),
            top_ranked_jobs=len(jobs)
        )
        reporter.display_terminal_summary(dummy_summary, jobs)

    elif args.command == "profile":
        from analyzer.resume_parser import ResumeParser
        from rich.console import Console
        from rich.panel import Panel
        from rich.table import Table
        console = Console()
        parser = ResumeParser()
        prof = parser.get_candidate_profile()
        
        console.print(Panel(
            f"[bold cyan]Candidate:[/bold cyan] {prof.get('name', 'Sahaj Deep Singh')}\n"
            f"[bold cyan]Experience Level:[/bold cyan] {prof.get('experience_level', '1 year 5 months')}\n"
            f"[bold cyan]Resume Path:[/bold cyan] {parser.resume_path}\n"
            f"[bold cyan]File Status:[/bold cyan] {'[green]Loaded & Active[/green]' if os.path.exists(parser.resume_path) else '[red]File Not Found[/red]'}\n"
            f"[bold cyan]Remote Preference:[/bold cyan] Neutral (Offline / In-Office / Hybrid welcomed equally)",
            title="👤 Candidate Profile & Capabilities",
            border_style="bright_blue"
        ))
        
        table = Table(title="Detected Core Stack & Target Roles", border_style="dim")
        table.add_column("Category", style="yellow", width=22)
        table.add_column("Details", style="white")
        table.add_row("Resume Stack", ", ".join(prof.get("skills", [])))
        table.add_row("Target Roles", ", ".join(prof.get("target_roles", [])[:8]) + "...")
        table.add_row("Blocked Senior Roles", ", ".join(prof.get("blocked_senior_titles", [])[:8]) + "...")
        table.add_row("Target Locations", ", ".join(prof.get("preferred_locations", [])))
        if prof.get("excluded_locations"):
            table.add_row("Excluded Locations", ", ".join(prof.get("excluded_locations", [])))
        console.print(table)

    elif args.command == "companies":
        from rich.console import Console
        from rich.table import Table
        console = Console()
        table = Table(title="30 Monitored Tech Companies")
        table.add_column("#", justify="right", style="cyan")
        table.add_column("Company", style="bold white")
        table.add_column("Crawler Type", style="yellow")
        table.add_column("Endpoint / Identifier", style="dim")
        table.add_column("Reputation Multiplier", justify="center", style="green")

        for idx, comp in enumerate(COMPANIES, 1):
            table.add_row(
                str(idx),
                comp.name,
                comp.crawler_type,
                comp.endpoint_or_slug[:50] + ("..." if len(comp.endpoint_or_slug) > 50 else ""),
                f"{comp.weight_multiplier}x"
            )
        console.print(table)

    elif args.command == "cron":
        project_dir = os.path.abspath(os.path.dirname(__file__))
        python_bin = os.path.join(project_dir, ".venv", "bin", "python")
        cron_script = os.path.join(project_dir, "run_daily.sh")
        
        cron_line = f"0 8 * * * cd {project_dir} && {cron_script} >> {project_dir}/logs/cron.log 2>&1"
        
        print("\n📅 Recommended Crontab Entry (Daily at 8:00 AM):")
        print("--------------------------------------------------------------------------------")
        print(cron_line)
        print("--------------------------------------------------------------------------------\n")
        
        if args.install:
            os.system(f'(crontab -l 2>/dev/null; echo "{cron_line}") | crontab -')
            print("✅ Successfully installed to user crontab!")

if __name__ == "__main__":
    main()
