import os
from typing import List, Dict, Any
from models import CompanyConfig
from dotenv import load_dotenv

load_dotenv()

# List of 30 Companies with their specific crawler bindings
COMPANIES: List[CompanyConfig] = [
    CompanyConfig(name="Cloudflare", crawler_type="greenhouse", endpoint_or_slug="cloudflare", weight_multiplier=1.2),
    CompanyConfig(name="Confluent", crawler_type="ibm", endpoint_or_slug="ibm", additional_params={"query": "confluent"}, weight_multiplier=1.2),
    CompanyConfig(name="Datadog", crawler_type="greenhouse", endpoint_or_slug="datadog", weight_multiplier=1.2),
    CompanyConfig(name="Google", crawler_type="google", endpoint_or_slug="google", additional_params={"query": "software engineer"}, weight_multiplier=1.0),
    CompanyConfig(name="Microsoft", crawler_type="eightfold", endpoint_or_slug="https://apply.careers.microsoft.com", additional_params={"domain": "microsoft.com"}, weight_multiplier=1.0),
    CompanyConfig(name="Amazon / AWS", crawler_type="amazon", endpoint_or_slug="https://www.amazon.jobs/en/search.json", weight_multiplier=1.0),
    CompanyConfig(name="Meta", crawler_type="linkedin", endpoint_or_slug="10667", weight_multiplier=1.0),
    CompanyConfig(name="Atlassian", crawler_type="atlassian", endpoint_or_slug="https://www.atlassian.com/company/careers/all-jobs", weight_multiplier=1.0),
    CompanyConfig(name="NVIDIA", crawler_type="workday", endpoint_or_slug="https://nvidia.wd5.myworkdayjobs.com/wday/cxs/nvidia/NVIDIAExternalCareerSite/jobs", additional_params={"base_url": "https://nvidia.wd5.myworkdayjobs.com/NVIDIAExternalCareerSite"}, weight_multiplier=1.0),
    CompanyConfig(name="Grafana Labs", crawler_type="greenhouse", endpoint_or_slug="grafanalabs", weight_multiplier=1.2),
    CompanyConfig(name="MongoDB", crawler_type="greenhouse", endpoint_or_slug="mongodb", weight_multiplier=1.2),
    CompanyConfig(name="Cockroach Labs", crawler_type="greenhouse", endpoint_or_slug="cockroachlabs", weight_multiplier=1.25),
    CompanyConfig(name="Elastic", crawler_type="greenhouse", endpoint_or_slug="elastic", weight_multiplier=1.2),
    CompanyConfig(name="Red Hat", crawler_type="workday", endpoint_or_slug="https://redhat.wd5.myworkdayjobs.com/wday/cxs/redhat/jobs/jobs", additional_params={"base_url": "https://redhat.wd5.myworkdayjobs.com/jobs", "search": ""}, weight_multiplier=1.0),
    CompanyConfig(name="Canonical", crawler_type="greenhouse", endpoint_or_slug="canonical", weight_multiplier=1.1),
    CompanyConfig(name="GitLab", crawler_type="greenhouse", endpoint_or_slug="gitlab", weight_multiplier=1.15),
    CompanyConfig(name="Uber", crawler_type="oracle_hcm", endpoint_or_slug="https://iaziqy.fa.ocs.oraclecloud.com", additional_params={"site": "UberCareers"}, weight_multiplier=1.0),
    CompanyConfig(name="LinkedIn", crawler_type="linkedin", endpoint_or_slug="1337", weight_multiplier=1.0),
    CompanyConfig(name="Cisco", crawler_type="workday", endpoint_or_slug="https://cisco.wd5.myworkdayjobs.com/wday/cxs/cisco/cisco_careers/jobs", additional_params={"base_url": "https://cisco.wd5.myworkdayjobs.com/cisco_careers"}, weight_multiplier=1.0),
    CompanyConfig(name="Arista Networks", crawler_type="smartrecruiters", endpoint_or_slug="aristanetworks", weight_multiplier=1.15),
    CompanyConfig(name="Akamai", crawler_type="oracle_hcm", endpoint_or_slug="https://fa-extu-saasfaprod1.fa.ocs.oraclecloud.com", additional_params={"site": "CX_1"}, weight_multiplier=1.0),
    CompanyConfig(name="PhonePe", crawler_type="smartrecruiters", endpoint_or_slug="PHONEPELIMITED", weight_multiplier=1.15),
    CompanyConfig(name="Razorpay", crawler_type="greenhouse", endpoint_or_slug="razorpaysoftwareprivatelimited", weight_multiplier=1.15),
    CompanyConfig(name="Meesho", crawler_type="lever", endpoint_or_slug="meesho", weight_multiplier=1.1),
    CompanyConfig(name="Flipkart", crawler_type="linkedin", endpoint_or_slug="321062", weight_multiplier=1.0),
    CompanyConfig(name="BrowserStack", crawler_type="workday", endpoint_or_slug="https://browserstack.wd3.myworkdayjobs.com/wday/cxs/browserstack/External/jobs", additional_params={"base_url": "https://browserstack.wd3.myworkdayjobs.com/External", "search": ""}, weight_multiplier=1.15),
    CompanyConfig(name="Postman", crawler_type="workday", endpoint_or_slug="https://postman.wd108.myworkdayjobs.com/wday/cxs/postman/careers/jobs", additional_params={"base_url": "https://postman.wd108.myworkdayjobs.com/careers", "search": ""}, weight_multiplier=1.15),
    # Zoho lists ~2 public openings (sales/support) and hires engineers off-platform; nothing to crawl.
    CompanyConfig(name="Zoho", crawler_type="linkedin", endpoint_or_slug="38373", weight_multiplier=1.05, enabled=False),
    CompanyConfig(name="Walmart Global Tech", crawler_type="workday", endpoint_or_slug="https://walmart.wd504.myworkdayjobs.com/wday/cxs/walmart/WalmartExternal/jobs", additional_params={"base_url": "https://walmart.wd504.myworkdayjobs.com/WalmartExternal", "search": "", "facets": {"locationCountry": ["c4f78be1a8f14da0ab49ce1162348a5e"]}}, weight_multiplier=1.0),
    CompanyConfig(name="IBM", crawler_type="ibm", endpoint_or_slug="ibm", additional_params={"exclude": "confluent"}, weight_multiplier=1.0),
    # --- Added 2026-10-24: infra / data / security / devtools companies hiring engineers in India ---
    CompanyConfig(name="Databricks", crawler_type="greenhouse", endpoint_or_slug="databricks", weight_multiplier=1.0),
    CompanyConfig(name="Stripe", crawler_type="greenhouse", endpoint_or_slug="stripe", weight_multiplier=1.0),
    CompanyConfig(name="Rubrik", crawler_type="greenhouse", endpoint_or_slug="rubrik", weight_multiplier=1.2),
    CompanyConfig(name="Pure Storage", crawler_type="greenhouse", endpoint_or_slug="purestorage", weight_multiplier=1.2),
    CompanyConfig(name="Zscaler", crawler_type="greenhouse", endpoint_or_slug="zscaler", weight_multiplier=1.15),
    CompanyConfig(name="Okta", crawler_type="greenhouse", endpoint_or_slug="okta", weight_multiplier=1.15),
    CompanyConfig(name="Netskope", crawler_type="greenhouse", endpoint_or_slug="netskope", weight_multiplier=1.15),
    CompanyConfig(name="Fivetran", crawler_type="greenhouse", endpoint_or_slug="fivetran", weight_multiplier=1.15),
    CompanyConfig(name="Harness", crawler_type="greenhouse", endpoint_or_slug="harnessinc", weight_multiplier=1.2),
    CompanyConfig(name="Twilio", crawler_type="greenhouse", endpoint_or_slug="twilio", weight_multiplier=1.1),
    CompanyConfig(name="New Relic", crawler_type="greenhouse", endpoint_or_slug="newrelic", weight_multiplier=1.15),
    CompanyConfig(name="Coinbase", crawler_type="greenhouse", endpoint_or_slug="coinbase", weight_multiplier=1.15),
    CompanyConfig(name="Sumo Logic", crawler_type="greenhouse", endpoint_or_slug="sumologic", weight_multiplier=1.1),
    CompanyConfig(name="Samsara", crawler_type="greenhouse", endpoint_or_slug="samsara", weight_multiplier=1.15),
    CompanyConfig(name="Chainguard", crawler_type="greenhouse", endpoint_or_slug="chainguard", weight_multiplier=1.2),
    CompanyConfig(name="Snowflake", crawler_type="ashby", endpoint_or_slug="snowflake", weight_multiplier=1.2),
    CompanyConfig(name="Sarvam AI", crawler_type="ashby", endpoint_or_slug="sarvam", weight_multiplier=1.2),
    CompanyConfig(name="Atlan", crawler_type="ashby", endpoint_or_slug="atlan", weight_multiplier=1.1),
    CompanyConfig(name="Supabase", crawler_type="ashby", endpoint_or_slug="supabase", weight_multiplier=1.2),
    CompanyConfig(name="PostHog", crawler_type="ashby", endpoint_or_slug="posthog", weight_multiplier=1.15),
    CompanyConfig(name="CRED", crawler_type="lever", endpoint_or_slug="cred", weight_multiplier=1.1),
    CompanyConfig(name="Paytm", crawler_type="lever", endpoint_or_slug="paytm", weight_multiplier=1.0),
    # --- Startup boards: each job is stored under the startup's own name ---
    CompanyConfig(name="YC Startups", crawler_type="yc", endpoint_or_slug="ycombinator", weight_multiplier=1.15),
    CompanyConfig(name="Wellfound", crawler_type="wellfound", endpoint_or_slug="wellfound", weight_multiplier=1.05),
    # --- Added 2026-11-17 on request ---
    CompanyConfig(name="Infosys", crawler_type="infosys", endpoint_or_slug="infosys", weight_multiplier=1.0),
    CompanyConfig(name="Deloitte India (US offices)", crawler_type="avature", endpoint_or_slug="https://usijobs.deloitte.com/en_US/careersUSI", weight_multiplier=1.0),
    CompanyConfig(name="HashedIn by Deloitte", crawler_type="hashedin", endpoint_or_slug="hashedin", weight_multiplier=1.05),
    CompanyConfig(name="Vehant Technologies", crawler_type="vehant", endpoint_or_slug="vehant", weight_multiplier=1.0),
    # NatWest's job site is behind Cloudflare, but its applications live on Workday (tenant "RBS").
    CompanyConfig(name="NatWest Group", crawler_type="workday", endpoint_or_slug="https://rbs.wd3.myworkdayjobs.com/wday/cxs/rbs/RBS/jobs",
                  additional_params={"base_url": "https://rbs.wd3.myworkdayjobs.com/RBS", "search": "",
                                     "facets": {"locationCountry": ["c4f78be1a8f14da0ab49ce1162348a5e"]}}, weight_multiplier=1.1),
    # --- Added 2026-11-21: smaller / mid-size companies on Greenhouse, Lever and Ashby (big names reject most resumes) ---
    CompanyConfig(name="Hevo Data", crawler_type="lever", endpoint_or_slug="hevodata", weight_multiplier=1.2),
    CompanyConfig(name="Zeta", crawler_type="lever", endpoint_or_slug="zeta", weight_multiplier=1.2),
    CompanyConfig(name="Sigmoid", crawler_type="greenhouse", endpoint_or_slug="sigmoid", weight_multiplier=1.2),
    CompanyConfig(name="BitGo", crawler_type="greenhouse", endpoint_or_slug="bitgo", weight_multiplier=1.2),
    CompanyConfig(name="Anyscale", crawler_type="ashby", endpoint_or_slug="anyscale", weight_multiplier=1.2),
    CompanyConfig(name="Together AI", crawler_type="greenhouse", endpoint_or_slug="togetherai", weight_multiplier=1.2),
    CompanyConfig(name="ClickHouse", crawler_type="ashby", endpoint_or_slug="clickhouse", weight_multiplier=1.2),
    CompanyConfig(name="Cerebras", crawler_type="ashby", endpoint_or_slug="cerebras", weight_multiplier=1.2),
    CompanyConfig(name="Turing", crawler_type="greenhouse", endpoint_or_slug="turing", weight_multiplier=1.2),
    CompanyConfig(name="Yugabyte", crawler_type="greenhouse", endpoint_or_slug="yugabyte", weight_multiplier=1.2),
    CompanyConfig(name="Starburst", crawler_type="greenhouse", endpoint_or_slug="starburst", weight_multiplier=1.2),
    CompanyConfig(name="SingleStore", crawler_type="greenhouse", endpoint_or_slug="singlestore", weight_multiplier=1.2),
    CompanyConfig(name="StarTree", crawler_type="greenhouse", endpoint_or_slug="startree", weight_multiplier=1.2),
    CompanyConfig(name="Druva", crawler_type="greenhouse", endpoint_or_slug="druva", weight_multiplier=1.2),
    CompanyConfig(name="Nebius", crawler_type="greenhouse", endpoint_or_slug="nebius", weight_multiplier=1.2),
    CompanyConfig(name="Sardine", crawler_type="ashby", endpoint_or_slug="sardine", weight_multiplier=1.2),
    CompanyConfig(name="SigNoz", crawler_type="ashby", endpoint_or_slug="signoz", weight_multiplier=1.2),
    CompanyConfig(name="Writer", crawler_type="ashby", endpoint_or_slug="writer", weight_multiplier=1.2),
    CompanyConfig(name="Render", crawler_type="ashby", endpoint_or_slug="render", weight_multiplier=1.2),
    CompanyConfig(name="Replit", crawler_type="ashby", endpoint_or_slug="replit", weight_multiplier=1.2),
    CompanyConfig(name="Baseten", crawler_type="ashby", endpoint_or_slug="baseten", weight_multiplier=1.2),
    CompanyConfig(name="ElevenLabs", crawler_type="ashby", endpoint_or_slug="elevenlabs", weight_multiplier=1.2),
    CompanyConfig(name="Linear", crawler_type="ashby", endpoint_or_slug="linear", weight_multiplier=1.2),
    CompanyConfig(name="Alchemy", crawler_type="ashby", endpoint_or_slug="alchemy", weight_multiplier=1.2),
    CompanyConfig(name="Coder", crawler_type="ashby", endpoint_or_slug="coder", weight_multiplier=1.2),
    CompanyConfig(name="Dremio", crawler_type="greenhouse", endpoint_or_slug="dremio", weight_multiplier=1.2),
    CompanyConfig(name="Hightouch", crawler_type="ashby", endpoint_or_slug="hightouch", weight_multiplier=1.2),
    CompanyConfig(name="Slice", crawler_type="greenhouse", endpoint_or_slug="slice", weight_multiplier=1.2),
    CompanyConfig(name="Pinecone", crawler_type="ashby", endpoint_or_slug="pinecone", weight_multiplier=1.2),
    CompanyConfig(name="Temporal", crawler_type="ashby", endpoint_or_slug="temporal", weight_multiplier=1.2),
    CompanyConfig(name="Cresta", crawler_type="greenhouse", endpoint_or_slug="cresta", weight_multiplier=1.2),
    CompanyConfig(name="Observe.AI", crawler_type="greenhouse", endpoint_or_slug="observeai", weight_multiplier=1.2),
    CompanyConfig(name="Tailscale", crawler_type="greenhouse", endpoint_or_slug="tailscale", weight_multiplier=1.2),
    CompanyConfig(name="Fireworks AI", crawler_type="ashby", endpoint_or_slug="fireworks", weight_multiplier=1.2),
    CompanyConfig(name="Cohere", crawler_type="ashby", endpoint_or_slug="cohere", weight_multiplier=1.2),
    CompanyConfig(name="PlanetScale", crawler_type="greenhouse", endpoint_or_slug="planetscale", weight_multiplier=1.2),
    CompanyConfig(name="Lightning AI", crawler_type="greenhouse", endpoint_or_slug="lightningai", weight_multiplier=1.2),
    CompanyConfig(name="Railway", crawler_type="ashby", endpoint_or_slug="railway", weight_multiplier=1.2),
    CompanyConfig(name="Prefect", crawler_type="ashby", endpoint_or_slug="prefect", weight_multiplier=1.2),
    # --- Added 2026-11-21 (research pass): Indian product cos + startups with India engineering teams, verified live boards ---
    CompanyConfig(name="HighRadius", crawler_type="greenhouse", endpoint_or_slug="highradius", weight_multiplier=1.2),
    CompanyConfig(name="Emergent", crawler_type="greenhouse", endpoint_or_slug="emergentlabsinc", weight_multiplier=1.2),
    CompanyConfig(name="Instawork", crawler_type="greenhouse", endpoint_or_slug="instawork", weight_multiplier=1.2),
    CompanyConfig(name="InMobi", crawler_type="greenhouse", endpoint_or_slug="inmobi", weight_multiplier=1.2),
    CompanyConfig(name="Glance", crawler_type="greenhouse", endpoint_or_slug="glance", weight_multiplier=1.2),
    CompanyConfig(name="CloudSEK", crawler_type="greenhouse", endpoint_or_slug="cloudsek", weight_multiplier=1.2),
    CompanyConfig(name="Zenoti", crawler_type="greenhouse", endpoint_or_slug="zenoti", weight_multiplier=1.2),
    CompanyConfig(name="Commvault", crawler_type="greenhouse", endpoint_or_slug="commvault", weight_multiplier=1.2),
    CompanyConfig(name="TrueFoundry", crawler_type="greenhouse", endpoint_or_slug="truefoundry", weight_multiplier=1.2),
    CompanyConfig(name="Groww", crawler_type="greenhouse", endpoint_or_slug="groww", weight_multiplier=1.2),
    CompanyConfig(name="Agoda", crawler_type="greenhouse", endpoint_or_slug="agoda", weight_multiplier=1.2),
    CompanyConfig(name="Sourcegraph", crawler_type="greenhouse", endpoint_or_slug="sourcegraph91", weight_multiplier=1.2),
    CompanyConfig(name="Ema", crawler_type="ashby", endpoint_or_slug="ema", weight_multiplier=1.2),
    CompanyConfig(name="Plane", crawler_type="ashby", endpoint_or_slug="plane", weight_multiplier=1.2),
    CompanyConfig(name="Kong", crawler_type="ashby", endpoint_or_slug="kong", weight_multiplier=1.2),
    CompanyConfig(name="Smallest.ai", crawler_type="ashby", endpoint_or_slug="smallest", weight_multiplier=1.2),
    CompanyConfig(name="Composio", crawler_type="ashby", endpoint_or_slug="composio", weight_multiplier=1.2),
    CompanyConfig(name="Navi", crawler_type="ashby", endpoint_or_slug="navi", weight_multiplier=1.2),
    CompanyConfig(name="Giga", crawler_type="ashby", endpoint_or_slug="gigaml", weight_multiplier=1.2),
    CompanyConfig(name="Sentry", crawler_type="ashby", endpoint_or_slug="sentry", weight_multiplier=1.2),
    CompanyConfig(name="MindTickle", crawler_type="lever", endpoint_or_slug="mindtickle", weight_multiplier=1.2),
    CompanyConfig(name="FamPay", crawler_type="lever", endpoint_or_slug="fampay", weight_multiplier=1.2),
    CompanyConfig(name="Fi Money", crawler_type="lever", endpoint_or_slug="fi", weight_multiplier=1.2),
    CompanyConfig(name="Pocket FM", crawler_type="lever", endpoint_or_slug="pocketfm", weight_multiplier=1.2),
    CompanyConfig(name="Porter", crawler_type="lever", endpoint_or_slug="porter", weight_multiplier=1.2),
    CompanyConfig(name="Zomato (Eternal)", crawler_type="lever", endpoint_or_slug="eternal", weight_multiplier=1.2),
    CompanyConfig(name="Freshworks", crawler_type="smartrecruiters", endpoint_or_slug="Freshworks", weight_multiplier=1.2),
    CompanyConfig(name="Swiggy", crawler_type="linkedin", endpoint_or_slug="9252341", weight_multiplier=1.15),
    CompanyConfig(name="Zepto", crawler_type="linkedin", endpoint_or_slug="76108196", weight_multiplier=1.15),
    # --- Added 2026-11-21: Indian startups on Keka / Workable career portals (Darwinbox is behind Cloudflare bot checks: not crawled) ---
    CompanyConfig(name="Fynd", crawler_type="keka", endpoint_or_slug="fynd", weight_multiplier=1.2),
    CompanyConfig(name="Zluri", crawler_type="keka", endpoint_or_slug="zluri", weight_multiplier=1.2),
    CompanyConfig(name="GoKwik", crawler_type="keka", endpoint_or_slug="gokwik", weight_multiplier=1.2),
    CompanyConfig(name="SurveySparrow", crawler_type="keka", endpoint_or_slug="surveysparrow", weight_multiplier=1.2),
    CompanyConfig(name="Jupiter", crawler_type="keka", endpoint_or_slug="jupiter", weight_multiplier=1.2),
    CompanyConfig(name="Signzy", crawler_type="keka", endpoint_or_slug="signzy", weight_multiplier=1.2),
    CompanyConfig(name="Kuku FM", crawler_type="keka", endpoint_or_slug="kukufm", weight_multiplier=1.2),
    CompanyConfig(name="LambdaTest", crawler_type="keka", endpoint_or_slug="lambdatest", weight_multiplier=1.2),
    CompanyConfig(name="Zuddl", crawler_type="keka", endpoint_or_slug="zuddl", weight_multiplier=1.2),
    CompanyConfig(name="Skit.ai", crawler_type="keka", endpoint_or_slug="skit", weight_multiplier=1.2),
    CompanyConfig(name="WebEngage", crawler_type="keka", endpoint_or_slug="webklipper", weight_multiplier=1.2),
    CompanyConfig(name="CARS24", crawler_type="keka", endpoint_or_slug="cars24", weight_multiplier=1.2),
    CompanyConfig(name="Shopflo", crawler_type="keka", endpoint_or_slug="shopflo", weight_multiplier=1.2),
    CompanyConfig(name="Open Financial", crawler_type="keka", endpoint_or_slug="openfinancial", weight_multiplier=1.2),
    CompanyConfig(name="Writesonic", crawler_type="workable", endpoint_or_slug="writesonic", weight_multiplier=1.2),
]

RESUME_PATH = os.path.expanduser(os.getenv("RESUME_PATH", "~/Downloads/resumes/latest/resume.pdf"))

# Intelligence & Ranking Engine Profile Configuration
DEFAULT_TARGET_PROFILE = {
    # Target roles matching 1.5 yrs experience: strictly non-senior
    "target_roles": [
        "software engineer", "software engineer 1", "software engineer i",
        "software development engineer", "software development engineer i",
        "sde 1", "sde i", "sde", "backend engineer", "backend developer",
        "systems engineer", "platform engineer", "infrastructure engineer",
        "cloud engineer", "distributed systems engineer", "ai engineer",
        "associate software engineer", "member of technical staff",
        "mts 1", "mts i", "mts", "junior software engineer"
    ],
    # Senior / Lead roles to block completely (user has 1 yr 5 mos experience)
    "blocked_senior_titles": [
        "senior", "sr.", "sr ", "sr-", "staff", "principal", "lead",
        "architect", "manager", "director", "head of", "vp", "fellow",
        "distinguished", "sde 3", "sde iii", "software engineer 3",
        "software engineer iii", "sde 2", "sde ii", "software engineer 2",
        "software engineer ii", "level 6", "l6", "l5", "e5", "e6",
        "team lead", "tech lead"
    ],
    # Skills extracted from the resume
    "skills": [
        "go", "golang", "python", "grpc", "fastapi", "flask", "asyncio",
        "redis", "postgresql", "pgvector", "mysql", "sqlite",
        "kubernetes", "docker", "istio", "qemu", "kustomize", "gitops",
        "linux", "distributed systems", "microservices", "langgraph",
        "langchain", "mcp", "llm", "onnx", "bash", "rest"
    ],
    # Preferred tech locations (India hubs; remote only if workable from India)
    "preferred_locations": [
        "bengaluru", "bangalore", "pune", "mumbai", "hyderabad",
        "nashik", "noida", "gurgaon", "delhi", "india"
    ],
    # Excluded locations (removed per candidate preference)
    "excluded_locations": ["chennai"],
    # Negative keywords (penalized or excluded)
    "negative_keywords": [
        "sales executive", "sales engineer", "account executive", "marketing manager",
        "recruiter", "talent acquisition", "hr specialist", "business development",
        "telecalling", "customer support", "inside sales", "billing", "unpaid",
        "legal counsel", "claims executive"
    ],
    # Minimum score threshold for Daily Digest inclusion (0 - 100)
    "min_score_threshold": 50.0,
    "top_tier_score_threshold": 70.0,
}

# SIEVE_DB lets tests run against a copy of the database instead of the real one.
DB_PATH = os.getenv("SIEVE_DB") or os.path.join(os.path.dirname(__file__), "jobs.db")
REPORTS_DIR = os.path.join(os.path.dirname(__file__), "reports")
LOGS_DIR = os.path.join(os.path.dirname(__file__), "logs")
os.makedirs(REPORTS_DIR, exist_ok=True)
os.makedirs(LOGS_DIR, exist_ok=True)
