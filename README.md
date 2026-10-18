# 🎯 Agentic Daily Job Crawler & Intelligence Ranker

An autonomous, multi-source job intelligence crawler and ranking engine built specifically for modern software, distributed systems, platform, cloud infrastructure, and systems engineering opportunities across **30 premier tech organizations**.

Runs daily like a cron job, deduplicates postings, scores each job using a multi-factor intelligence algorithm, and outputs a daily curated digest with direct application links.

---

## 🏢 Monitored Companies (30 Tech Companies)

| # | Company | Platform / Engine | Primary Engineering Focus |
|---|---|---|---|
| 1 | **Cloudflare** | Greenhouse API | Edge Compute, Distributed Networking, Rust/Go, DNS |
| 2 | **Confluent** | WebScraper (Firecrawl) | Apache Kafka, Stream Processing, Distributed Systems |
| 3 | **Datadog** | Greenhouse API | Observability, High-Throughput Ingestion, Cloud Infra |
| 4 | **Google** | WebScraper (Firecrawl) | Global Infrastructure, Distributed Storage, Systems |
| 5 | **Microsoft** | WebScraper (Firecrawl) | Cloud Architecture, Azure, Systems Security, OS |
| 6 | **Amazon / AWS** | Amazon Jobs JSON API | Distributed Systems, Cloud Services, EC2/S3/Kinesis |
| 7 | **Meta** | WebScraper (Firecrawl) | AI Infrastructure, MTIA, Large-Scale Distributed Backend |
| 8 | **Atlassian** | Atlassian Careers Parser | Enterprise Cloud Platforms, Distributed Services |
| 9 | **NVIDIA** | Workday CXS JSON API | GPU Computing, AI Systems, Storage Architecture |
| 10 | **Grafana Labs** | Greenhouse API | Metrics, Open-Source Observability, Cloud Native |
| 11 | **MongoDB** | Greenhouse API | Distributed Databases, Storage Engines, Replication |
| 12 | **Cockroach Labs**| Greenhouse API | Distributed SQL, Raft Consensus, Distributed Storage |
| 13 | **Elastic** | Greenhouse API | Distributed Search, Analytics Engines, Observability |
| 14 | **HashiCorp** | WebScraper (Firecrawl) | Terraform, Nomad, Vault, Multi-Cloud Automation |
| 15 | **Red Hat** | Workday CXS JSON API | Linux Kernel, Kubernetes, OpenShift, Open Source |
| 16 | **Canonical** | Greenhouse API | Ubuntu, Linux Systems, Container Infrastructure |
| 17 | **GitLab** | Greenhouse API | DevOps Platform, Cloud Infrastructure, Remote-First |
| 18 | **Uber** | WebScraper (Firecrawl) | Real-Time Systems, Microservices Architecture |
| 19 | **LinkedIn** | LinkedIn Guest API | High-Throughput Distributed Systems, Data Infrastructure |
| 20 | **Cisco** | Workday CXS JSON API | High-Speed Networking, Routing, Cloud Systems |
| 21 | **Arista Networks** | SmartRecruiters API | Cloud Networking, Software-Driven Switching, EOS |
| 22 | **Akamai** | WebScraper (Firecrawl) | Global Content Delivery Network, Edge Cloud, Security |
| 23 | **PhonePe** | SmartRecruiters API | High-Scale Fintech Transaction Engines, SRE |
| 24 | **Razorpay** | Greenhouse API | Payment Gateways, High-Availability Banking Ingestion |
| 25 | **Meesho** | Lever API | High-Concurrency E-Commerce Infrastructure |
| 26 | **Flipkart** | WebScraper (TurboHire) | Ultra-Scale E-Commerce, Commerce Cloud Platform |
| 27 | **BrowserStack**| Workday CXS JSON API | Distributed Testing Clouds, Real Device Infrastructure |
| 28 | **Postman** | Workday CXS JSON API | API Platform, Testing Frameworks, Cloud Backend |
| 29 | **Zoho** | WebScraper (Firecrawl) | Cloud SaaS Suites, Distributed Storage & Messaging |
| 30 | **Walmart Global Tech** | WebScraper (Firecrawl) | Retail Platforms, Supply Chain & Cloud Systems |

---

## 🧠 The Intelligence & Ranking Engine

The core value of this system lies in **filtering the noise** (out of 3,000+ jobs) to isolate only **exceptionally high-leverage engineering roles**.

Each job description is evaluated across 6 dimensions to compute a score out of 100:

### 1. Role & Domain Leverage (0 – 35 pts)
- **Top Systems Roles (35 pts):** Distributed Systems, Kernel, Storage Engines, Network Mesh, Platform Infrastructure, SRE.
- **Core Software Roles (30 pts):** Backend Engineering, Data Engineering, Firmware, SDE II/III.
- **AI/ML Platform Roles (28 pts):** GenAI Infrastructure, Model Serving, GPU Runtimes.
- **Architecture & Technical Leadership (32 pts):** Technical Leads, Principal Architects.

### 2. High-Performance Tech Stack Density (0 – 25 pts)
Evaluates presence and density of high-value technologies:
- **Languages:** `Rust`, `Go`, `C++`, `C`, `Python`
- **Infrastructure & Distributed Tech:** `Kubernetes`, `Kafka`, `gRPC`, `Docker`, `Linux internals`, `eBPF`, `Raft/Paxos Consensus`, `Low Latency`, `High Throughput`, `Distributed Storage`.

### 3. Seniority & Strategic Ownership (0 – 15 pts)
- **Staff / Principal / Fellow (15 pts):** Strategic cross-team impact and architecture.
- **Senior / Lead (13 pts):** Direct technical ownership.
- **Mid-Level / SDE II (11 pts):** Solid hands-on execution.
- **Early Career (7 pts):** Specialized entry/university opportunities.

### 4. Recency & Freshness Multiplier (0 – 15 pts)
Fresh job postings receive an immense conversion boost:
- **Posted within 24–48 hours:** 15 pts
- **Posted within 3–7 days:** 11 pts
- **Older / Unspecified:** 2–5 pts

### 5. Location & Remote Flexibility (0 – 10 pts)
- **Full Remote:** 10 pts
- **Key Engineering Hubs (Bengaluru, SF, Seattle, London, etc.):** 8 pts
- **Hybrid / Flexible:** 6 pts

### 6. Company Multiplier & Negative Filtering
- **Company Multiplier (1.0x – 1.3x):** Rewarding tier-1 engineering bar.
- **Negative Filtering (-10 to -30 pts):** Instantly filters out sales, non-technical HR, support recruiters, and marketing postings.

---

## 🚀 Quickstart & Usage

### 1. Run Crawl & Daily Digest
```bash
# Activate virtual environment
source .venv/bin/activate

# Run crawl across all 30 companies
python main.py run

# Run targeted crawl for specific companies
python main.py run -c "Cloudflare,NVIDIA,Confluent,Datadog"
```

### 2. View Top Ranked Jobs
```bash
python main.py digest --limit 20
```

### 3. Search Indexed Database
```bash
python main.py search "distributed systems"
python main.py search "rust"
python main.py search "kafka"
```

### 4. List All Monitored Companies
```bash
python main.py companies
```

### 5. Setup Daily Cron Execution
Run the crawler automatically every morning at 08:00 AM:
```bash
# Print or install the cron schedule
python main.py cron --install
```

Or manually add to `crontab -e`:
```crontab
0 8 * * * cd /home/sahaj/Projects/agentic_crawler && ./run_daily.sh >> /home/sahaj/Projects/agentic_crawler/logs/cron.log 2>&1
```

---

## 📁 Project Structure

```
agentic_crawler/
├── analyzer/
│   └── scorer.py            # Intelligence scoring & ranking algorithm
├── crawlers/
│   ├── base.py              # Base crawler interface & requests session
│   ├── greenhouse.py        # Cloudflare, Datadog, MongoDB, Cockroach, Elastic, etc.
│   ├── workday.py           # NVIDIA, Cisco, Postman, BrowserStack, Red Hat
│   ├── smartrecruiters.py   # Arista Networks, PhonePe
│   ├── lever.py             # Meesho
│   ├── amazon.py            # Amazon / AWS Jobs JSON API
│   ├── atlassian.py         # Atlassian Careers HTML parser
│   ├── linkedin.py          # LinkedIn Guest Job API
│   ├── web_crawler.py       # Confluent, Google, Meta, Microsoft, Uber, Flipkart, etc.
│   └── registry.py          # Factory mapping company configs to crawlers
├── db/
│   └── storage.py           # SQLite persistence, deduplication, search index
├── notifier/
│   └── reporter.py          # Markdown digest generator & Rich terminal UI
├── reports/                 # Daily generated Markdown digests (e.g. daily_digest_YYYY-MM-DD.md)
├── logs/                    # Crawler run logs
├── config.py                # Company definitions, target profile, scoring weights
├── models.py                # Pydantic data schemas
├── main.py                  # CLI interface
├── run_daily.sh             # Executable shell runner for cron
└── requirements.txt         # Dependencies
```
