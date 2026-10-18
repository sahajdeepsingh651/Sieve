import os
from typing import List, Dict, Any
from models import CompanyConfig
from dotenv import load_dotenv

load_dotenv()

# List of 30 Companies with their specific crawler bindings
COMPANIES: List[CompanyConfig] = [
    CompanyConfig(name="Cloudflare", crawler_type="greenhouse", endpoint_or_slug="cloudflare", weight_multiplier=1.2),
    CompanyConfig(name="Confluent", crawler_type="web_crawler", endpoint_or_slug="https://careers.confluent.io/jobs", weight_multiplier=1.2),
    CompanyConfig(name="Datadog", crawler_type="greenhouse", endpoint_or_slug="datadog", weight_multiplier=1.2),
    CompanyConfig(name="Google", crawler_type="web_crawler", endpoint_or_slug="https://careers.google.com/jobs/results/?q=software", weight_multiplier=1.3),
    CompanyConfig(name="Microsoft", crawler_type="web_crawler", endpoint_or_slug="https://apply.careers.microsoft.com/careers?start=0&sort_by=timestamp", weight_multiplier=1.25),
    CompanyConfig(name="Amazon / AWS", crawler_type="amazon", endpoint_or_slug="https://www.amazon.jobs/en/search.json", weight_multiplier=1.2),
    CompanyConfig(name="Meta", crawler_type="web_crawler", endpoint_or_slug="https://www.metacareers.com/jobs?q=software%20engineer", weight_multiplier=1.3),
    CompanyConfig(name="Atlassian", crawler_type="atlassian", endpoint_or_slug="https://www.atlassian.com/company/careers/all-jobs", weight_multiplier=1.15),
    CompanyConfig(name="NVIDIA", crawler_type="workday", endpoint_or_slug="https://nvidia.wd5.myworkdayjobs.com/wday/cxs/nvidia/NVIDIAExternalCareerSite/jobs", additional_params={"base_url": "https://nvidia.wd5.myworkdayjobs.com/NVIDIAExternalCareerSite"}, weight_multiplier=1.3),
    CompanyConfig(name="Grafana Labs", crawler_type="greenhouse", endpoint_or_slug="grafanalabs", weight_multiplier=1.2),
    CompanyConfig(name="MongoDB", crawler_type="greenhouse", endpoint_or_slug="mongodb", weight_multiplier=1.2),
    CompanyConfig(name="Cockroach Labs", crawler_type="greenhouse", endpoint_or_slug="cockroachlabs", weight_multiplier=1.25),
    CompanyConfig(name="Elastic", crawler_type="greenhouse", endpoint_or_slug="elastic", weight_multiplier=1.2),
    CompanyConfig(name="HashiCorp", crawler_type="web_crawler", endpoint_or_slug="https://www.ibm.com/careers/search?q=hashicorp", weight_multiplier=1.15),
    CompanyConfig(name="Red Hat", crawler_type="workday", endpoint_or_slug="https://redhat.wd5.myworkdayjobs.com/wday/cxs/redhat/jobs/jobs", additional_params={"base_url": "https://redhat.wd5.myworkdayjobs.com/jobs"}, weight_multiplier=1.15),
    CompanyConfig(name="Canonical", crawler_type="greenhouse", endpoint_or_slug="canonical", weight_multiplier=1.1),
    CompanyConfig(name="GitLab", crawler_type="greenhouse", endpoint_or_slug="gitlab", weight_multiplier=1.15),
    CompanyConfig(name="Uber", crawler_type="web_crawler", endpoint_or_slug="https://jobs.uber.com/en/jobs/?department=Engineer", weight_multiplier=1.2),
    CompanyConfig(name="LinkedIn", crawler_type="linkedin", endpoint_or_slug="1337", weight_multiplier=1.25),
    CompanyConfig(name="Cisco", crawler_type="workday", endpoint_or_slug="https://cisco.wd5.myworkdayjobs.com/wday/cxs/cisco/cisco_careers/jobs", additional_params={"base_url": "https://cisco.wd5.myworkdayjobs.com/cisco_careers"}, weight_multiplier=1.1),
    CompanyConfig(name="Arista Networks", crawler_type="smartrecruiters", endpoint_or_slug="aristanetworks", weight_multiplier=1.15),
    CompanyConfig(name="Akamai", crawler_type="web_crawler", endpoint_or_slug="https://fa-extu-saasfaprod1.fa.ocs.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_1/jobs", weight_multiplier=1.15),
    CompanyConfig(name="PhonePe", crawler_type="smartrecruiters", endpoint_or_slug="PHONEPELIMITED", weight_multiplier=1.15),
    CompanyConfig(name="Razorpay", crawler_type="greenhouse", endpoint_or_slug="razorpaysoftwareprivatelimited", weight_multiplier=1.15),
    CompanyConfig(name="Meesho", crawler_type="lever", endpoint_or_slug="meesho", weight_multiplier=1.1),
    CompanyConfig(name="Flipkart", crawler_type="web_crawler", endpoint_or_slug="https://flipkart.turbohire.co/dashboardv2?orgId=4d757ba0-3d57-448a-b82c-238ed87ac90f&type=0", weight_multiplier=1.15),
    CompanyConfig(name="BrowserStack", crawler_type="workday", endpoint_or_slug="https://browserstack.wd3.myworkdayjobs.com/wday/cxs/browserstack/External/jobs", additional_params={"base_url": "https://browserstack.wd3.myworkdayjobs.com/External"}, weight_multiplier=1.15),
    CompanyConfig(name="Postman", crawler_type="workday", endpoint_or_slug="https://postman.wd108.myworkdayjobs.com/wday/cxs/postman/careers/jobs", additional_params={"base_url": "https://postman.wd108.myworkdayjobs.com/careers"}, weight_multiplier=1.15),
    CompanyConfig(name="Zoho", crawler_type="web_crawler", endpoint_or_slug="https://careers.zohocorp.com/jobs/Careers", weight_multiplier=1.05),
    CompanyConfig(name="Walmart Global Tech", crawler_type="web_crawler", endpoint_or_slug="https://careers.walmart.com/results?q=software%20engineer", weight_multiplier=1.15)
]

RESUME_PATH = os.path.expanduser(os.getenv("RESUME_PATH", "~/Downloads/resumes/latest/Software_Engineer_Sahaj.pdf"))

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
    # Skills extracted directly from Sahaj's resume
    "skills": [
        "go", "golang", "python", "grpc", "fastapi", "flask", "asyncio",
        "redis", "postgresql", "pgvector", "mysql", "sqlite",
        "kubernetes", "docker", "istio", "qemu", "kustomize", "gitops",
        "linux", "distributed systems", "microservices", "langgraph",
        "langchain", "mcp", "llm", "onnx", "bash", "rest"
    ],
    # Preferred tech locations (offline / in-office / hybrid / remote treated equally)
    "preferred_locations": [
        "bengaluru", "bangalore", "pune", "mumbai", "hyderabad",
        "nashik", "noida", "gurgaon", "delhi", "india",
        "remote", "hybrid"
    ],
    # Excluded locations (removed per candidate preference)
    "excluded_locations": ["chennai"],
    # Negative keywords (penalized or excluded)
    "negative_keywords": [
        "sales executive", "account executive", "marketing manager",
        "recruiter", "talent acquisition", "hr specialist", "business development",
        "telecalling", "customer support", "inside sales", "billing", "unpaid",
        "legal counsel", "claims executive"
    ],
    # Minimum score threshold for Daily Digest inclusion (0 - 100)
    "min_score_threshold": 50.0,
    "top_tier_score_threshold": 70.0,
}

DB_PATH = os.path.join(os.path.dirname(__file__), "jobs.db")
REPORTS_DIR = os.path.join(os.path.dirname(__file__), "reports")
LOGS_DIR = os.path.join(os.path.dirname(__file__), "logs")
os.makedirs(REPORTS_DIR, exist_ok=True)
os.makedirs(LOGS_DIR, exist_ok=True)
