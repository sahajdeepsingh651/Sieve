"""
Matching preferences, stored in jobs.db (table `prefs`) and read by the matcher.

Everything here is a decision the user owns; the resume only *suggests* (see resume_intel.py).
"""
import json
import math
import re
import sqlite3
from typing import Dict, List, Tuple

from config import DB_PATH

# label -> regex. One source of truth for the matcher, the skill radar and resume detection.
# `Go` is case-sensitive on purpose ("go live", "go-to-market" are not the language).
SKILL_LIBRARY: Dict[str, str] = {
    "Go": r"\bgolang\b|(?-i:\bGo\b)(?![- ]to\b)",
    "Python": r"\bpython\b",
    "Java": r"\bjava\b(?!script)",
    "C++": r"c\+\+",
    "Rust": r"\brust\b",
    "TypeScript / Node": r"\btypescript\b|\bnode\.?js\b",
    "Scala / Kotlin": r"\bscala\b|\bkotlin\b",
    "Distributed systems": r"\bdistributed (?:systems?|computing|databases?|storage)\b",
    "System design": r"\bsystems? design\b|\bscalab(?:le|ility) (?:systems?|services?|architectures?|backends?|distributed|infrastructure|applications?|platforms?)\b",
    "Microservices": r"\bmicro-?services?\b",
    "Concurrency": r"\bconcurren(?:cy|t)\b|\bhigh[- ]throughput\b|\blow[- ]latency\b",
    "gRPC": r"\bgrpc\b",
    "Protobuf": r"\bprotobuf\b|\bprotocol buffers\b",
    "asyncio": r"\basyncio\b|\basync(?:/await| (?:programming|python|io))\b",
    "FastAPI": r"\bfastapi\b",
    "Event-driven": r"\bevent[- ]driven\b|\bpub/?sub\b|\bnats\b|\bmessage queues?\b",
    "Kafka": r"\bkafka\b",
    "Redis": r"\bredis\b",
    "PostgreSQL": r"\bpostgres(?:ql)?\b",
    "MySQL": r"\bmysql\b",
    "NoSQL (Mongo/Cassandra/Dynamo)": r"\bmongo(?:db)?\b|\bcassandra\b|\bdynamodb\b|\bnosql\b",
    "Elasticsearch": r"\belastic ?search\b|\bopensearch\b",
    "Spark / big data": r"\bspark\b|\bhadoop\b|\bflink\b",
    "Kubernetes": r"\bkubernetes\b|\bk8s\b",
    "Docker": r"\bdocker\b|\bcontainer(?:i[sz]ed|i[sz]ation)\b",
    "Istio / service mesh": r"\bistio\b|\bservice mesh\b|\benvoy\b",
    "GitOps": r"\bgitops\b|\bkustomize\b|\bargo ?cd\b|\bhelm\b",
    "Terraform / IaC": r"\bterraform\b|\binfrastructure as code\b|\bpulumi\b",
    "AWS": r"\baws\b|\bamazon web services\b",
    "GCP": r"\bgcp\b|\bgoogle cloud\b",
    "Azure": r"\bazure\b",
    "Linux": r"\blinux\b",
    "Virtualization": r"\bqemu\b|\bkvm\b|\bvirtuali[sz]ation\b|\bhypervisor\b",
    "Networking": r"\btcp/?ip\b|\bnetworking\b|\bnetwork protocols?\b",
    "Observability": r"\bprometheus\b|\bgrafana\b|\bopentelemetry\b|\bobservability\b",
    "CI/CD": r"\bci/?cd\b|\bjenkins\b|\bgithub actions\b",
    "Data structures & algorithms": r"\bdata structures\b|\balgorithms\b",
    "LLM / GenAI": r"\bllms?\b|\bgenerative ai\b|\bgenai\b|\blarge language\b|\bonnx\b|\binference\b",
    "MCP / agents": r"\bmodel context protocol\b|\bmcp\b|\bagentic\b|\blanggraph\b",
    "Vector search": r"\bpgvector\b|\bvector (?:search|database|db)\b",
    "React / frontend": r"\breact(?:\.js|js)?\b|\bnext\.?js\b|\bvue(?:\.js)?\b|\bangular\b|\bfront-?end\b|\bhtml\b",
    "REST APIs": r"\brest(?:ful)?(?: ?apis?)?\b|\bgraphql\b|\b(?:web|http|public|backend) apis?\b|\bapi (?:design|development)\b",
    "ML / deep learning": r"\bmachine learning\b|\bdeep learning\b|\bpytorch\b|\btensorflow\b|\bscikit\b|\bmlops\b|\bfine-?tun\w*\b|\bembeddings?\b|\brag\b",
}

# Which kind of engineer you want to be. key -> (label, regex on the TITLE, hint). A title can match several families;
# the best-ranked match wins, so "Backend Engineer, Cloud Platform" is backend, "Site Reliability Engineer" is devops.
ROLE_FAMILIES = {
    "fullstack": ("Full-stack engineer", r"\bfull[- ]?stack\b", "Full Stack Engineer, Software Engineer (Full Stack)"),
    "ai": ("AI / ML engineer", r"\b(ai|ml|machine learning|gen ?ai|generative ai|llm|nlp|deep learning|applied ai|agentic)\b", "AI Engineer, ML Engineer, GenAI / LLM Engineer"),
    "backend": ("Backend engineer", r"\b(back[- ]?end|server[- ]side|apis?|golang|microservices?|services?)\b|(?-i:\bGo\b)(?![- ]to\b)", "Backend Engineer, Software Engineer (Go / Python / Java)"),
    "systems": ("Systems / distributed", r"\b(distributed|infrastructure|infra|platform|systems?|storage|database|kernel|networking|network|runtime|compute|orchestration|control plane|data plane|core)\b", "Distributed systems, storage, databases, platform software"),
    "data": ("Data engineer", r"\b(data engineer\w*|analytics engineer|etl|big data|data platform|data infrastructure)\b", "Data Engineer, pipelines"),
    "devops": ("DevOps / SRE / cloud ops", r"\b(dev[- ]?ops|devsecops|sre|site reliability|reliability engineer|release engineer|build (?:and|&) release|cloud (?:engineer|ops|operations|support|security)|infrastructure engineer|platform engineer|production engineer|systems? administrator|(?<!distributed )(?<!storage )(?<!database )(?<!software )systems? engineer|network engineer|observability engineer|kubernetes (?:engineer|administrator))\b", "DevOps, SRE, cloud / platform operations, release engineering"),
    "general": ("General software engineer", r".", "Software Engineer, SDE, Member of Technical Staff (no specialty in the title)"),
}
ROLE_ORDER = ["fullstack", "ai", "backend", "systems", "data", "devops", "general"]      # display order
ROLE_PRECEDENCE = ["fullstack", "ai", "backend", "data", "devops", "systems"]           # which family a title belongs to
ROLE_POINTS = {3: 25.0, 2: 19.0, 1: 12.0}      # domain score by importance; 0 = avoid (filtered out)

# key -> (label, words that count as that city in a location string)
CITIES: Dict[str, Tuple[str, List[str]]] = {
    "bengaluru": ("Bengaluru", ["bengaluru", "bangalore"]),
    "hyderabad": ("Hyderabad", ["hyderabad"]),
    "pune": ("Pune", ["pune"]),
    "mumbai": ("Mumbai", ["mumbai", "navi mumbai", "thane"]),
    "ncr": ("Delhi NCR", ["delhi", "ncr", "noida", "gurgaon", "gurugram", "ghaziabad", "faridabad"]),
    "nashik": ("Nashik", ["nashik"]),
    "chennai": ("Chennai", ["chennai"]),
    "kolkata": ("Kolkata", ["kolkata"]),
    "ahmedabad": ("Ahmedabad", ["ahmedabad"]),
    "kochi": ("Kochi", ["kochi", "cochin"]),
    "coimbatore": ("Coimbatore", ["coimbatore"]),
    "jaipur": ("Jaipur", ["jaipur"]),
    "indore": ("Indore", ["indore"]),
    "chandigarh": ("Chandigarh", ["chandigarh", "mohali"]),
}

# Indian cities that need no "India" in the location string to be recognised as India (detection only;
# whether a city is *preferred* is a separate setting).
OTHER_INDIA = ["mysuru", "mysore", "trivandrum", "thiruvananthapuram", "visakhapatnam", "bhubaneswar", "nagpur",
               "lucknow", "surat", "vadodara", "gandhinagar", "mangalore", "hubli", "madurai", "bhopal", "patna",
               "hubballi", "kolhapur", "bhagalpur", "vijayawada", "tirupati", "jabalpur", "raipur", "dehradun", "karnal",
               "bhubaneshwar", "ranchi", "guwahati", "kanpur", "visakhapatnam", "amritsar", "ludhiana", "rajkot", "udaipur"]

# Indian states / union territories: a location that names one is in India even without "India" in the string
# ("Telangana, IND"). Matched on word boundaries. A bare ", IN" is NOT enough ("Indianapolis, IN").
INDIA_STATES = ["andhra pradesh", "arunachal pradesh", "assam", "bihar", "chhattisgarh", "goa", "gujarat", "haryana",
                "himachal pradesh", "jharkhand", "karnataka", "kerala", "madhya pradesh", "maharashtra", "manipur",
                "meghalaya", "mizoram", "nagaland", "odisha", "orissa", "punjab", "rajasthan", "sikkim", "tamil nadu",
                "telangana", "tripura", "uttar pradesh", "uttarakhand", "west bengal", "jammu", "kashmir", "ladakh",
                "puducherry", "pondicherry", "chandigarh"]

IMPORTANCE_WEIGHT = {1: 2.0, 2: 4.0, 3: 7.0}   # nice-to-have / good / key

DEFAULTS = {
    "years": 1.5,
    "staff": 8.0,                     # years of experience at which Staff / Principal / Lead / Architect titles open up
    "cities": ["bengaluru", "hyderabad", "pune", "mumbai", "ncr", "nashik"],
    "excluded_cities": ["chennai"],
    "only_preferred_cities": False,   # False: any India location passes, preferred cities just rank higher
    "remote_global": True,            # remote roles explicitly open worldwide / APAC
    # What you want to be: a backend, AI or full-stack engineer. 3 = target, 2 = good, 1 = OK, 0 = avoid (filtered out).
    "roles": {"fullstack": 3, "ai": 3, "backend": 3, "systems": 2, "general": 2, "data": 1, "devops": 0},
    "skills": {
        "Python": 3, "Go": 3, "LLM / GenAI": 3, "Microservices": 3, "PostgreSQL": 3,
        "FastAPI": 2, "Distributed systems": 2, "gRPC": 2, "Redis": 2, "Kafka": 2, "Event-driven": 2, "System design": 2,
        "MCP / agents": 2, "Vector search": 2, "TypeScript / Node": 2, "React / frontend": 2, "REST APIs": 2, "ML / deep learning": 2,
        "Docker": 1, "Kubernetes": 1, "AWS": 1, "GCP": 1, "Azure": 1, "NoSQL (Mongo/Cassandra/Dynamo)": 1, "Java": 1,
        "Concurrency": 1, "asyncio": 1, "Protobuf": 1, "CI/CD": 1, "Linux": 1,
    },
    "autopilot_batch": 10,   # each morning after the crawl, Autopilot prepares this many top jobs (0 = off)
    "avoid_title": [],    # extra words that reject a job when found in its title
    "boost_title": [],    # extra words that rank a job higher when found in its title
}


_ROLE_RX = {k: re.compile(v[1], re.I) for k, v in ROLE_FAMILIES.items()}
# A "Software Engineer" or a Distributed / Storage / Database / Kernel title that merely mentions Kubernetes or cloud
# infrastructure is not an ops role; real ops words (below) still win.
_SOFTWARE_QUALIFIER = re.compile(r"\b(?:software|distributed|storage|database|databases|kernel|filesystem)\b", re.I)
_OPS_WORDS = re.compile(r"\b(?:dev[- ]?ops|devsecops|sre|site reliability|reliability engineer|release engineer|build (?:and|&) release|"
                        r"production engineer|systems? administrator|observability engineer|network engineer|cloud (?:ops|operations|support))\b", re.I)


def role_of(title: str, roles: Dict[str, int]) -> Tuple[str, int]:
    """(family, importance) for a job title. Precedence, not best-score, so "Platform Engineer" (devops AND systems)
    is devops, while "Backend Engineer, Cloud Platform" is backend. 'general' applies only when nothing else matched."""
    for k in ROLE_PRECEDENCE:
        if _ROLE_RX[k].search(title):
            if k == "devops" and _SOFTWARE_QUALIFIER.search(title) and not _OPS_WORDS.search(title):
                continue
            return k, roles.get(k, 1)
    return "general", roles.get("general", 2)


def derive(years: float, staff: float = None) -> Dict:
    """What the experience number means for the filters. Mirrored in web/index.html (derive())."""
    years = float(years)
    staff = float(DEFAULTS["staff"] if staff is None else staff)
    eligible = math.ceil(years)
    return {
        "eligible_max": eligible,                 # JD asks <= this -> eligible
        "stretch_max": eligible + 1,              # == this -> stretch; above -> filtered out
        "allow_level2": years >= 2.5,             # "SDE II" / "Engineer 2" / "Intermediate" titles
        "allow_senior": years >= 5.0,             # "Senior" / level III+ titles
        "allow_staff": years >= staff,            # "Staff" / "Principal" / "Lead" / "Architect" titles
        "entry_fit": years < 3,                   # entry-level titles are a fit (else they rank low)
    }


def _conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE IF NOT EXISTS prefs (key TEXT PRIMARY KEY, value TEXT)")
    return conn


def _snapshot() -> Tuple[Dict, int]:
    """(preferences, version) from ONE statement, so they always belong together."""
    with _conn() as conn:
        rows = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM prefs")}
    stored = {k: json.loads(v) for k, v in rows.items() if not k.startswith("_")}
    out = json.loads(json.dumps(DEFAULTS))
    out.update({k: v for k, v in stored.items() if k in DEFAULTS})
    out["roles"] = {**DEFAULTS["roles"], **(out.get("roles") or {})}
    try:
        version = int(json.loads(rows.get("_version", "0")))
    except (TypeError, ValueError):
        version = 0
    return out, version


def get_prefs() -> Dict:
    return _snapshot()[0]


def get_prefs_versioned() -> Tuple[Dict, int]:
    return _snapshot()


def version() -> int:
    """Bumped (in the same transaction) by every save/reset. A scorer remembers the version it was built from, so a
    crawl or rescore can tell afterwards that the preferences changed underneath it (see analyzer/rescore.is_stale)."""
    return _snapshot()[1]


def validate(p: Dict, base: Dict = None) -> Dict:
    """Coerce to a safe, complete preference dict (the UI is untrusted input). Keys missing from `p` keep their value
    from `base` (default: the saved preferences), so a partial update merges instead of wiping cities and skills."""
    base = get_prefs() if base is None else base
    p = p or {}

    def pick(key):
        v = p.get(key)
        return base.get(key, DEFAULTS.get(key)) if v is None else v

    out = {}
    for key, lo, hi in (("years", 0.0, 15.0), ("staff", 5.0, 20.0)):
        try:
            out[key] = max(lo, min(hi, round(float(pick(key)), 1)))
        except (TypeError, ValueError):
            out[key] = base.get(key, DEFAULTS[key])
    out["cities"] = [c for c in pick("cities") if c in CITIES]
    out["excluded_cities"] = [c for c in pick("excluded_cities") if c in CITIES and c not in out["cities"]]
    out["only_preferred_cities"] = bool(pick("only_preferred_cities"))
    try:
        out["autopilot_batch"] = max(0, min(25, int(pick("autopilot_batch"))))
    except (TypeError, ValueError):
        out["autopilot_batch"] = base.get("autopilot_batch", DEFAULTS["autopilot_batch"])
    out["remote_global"] = bool(pick("remote_global"))
    skills = {}
    for label, imp in (pick("skills") or {}).items():
        label = str(label).strip()[:40]
        try:
            imp = int(imp)
        except (TypeError, ValueError):
            continue
        if label and imp in IMPORTANCE_WEIGHT:
            skills[label] = imp
    out["skills"] = skills
    roles = {}
    given = {**(base.get("roles") or {}), **(p.get("roles") or {})}
    for k in ROLE_FAMILIES:
        try:
            v = int(given.get(k, DEFAULTS["roles"][k]))
        except (TypeError, ValueError):
            v = DEFAULTS["roles"][k]
        roles[k] = v if v in (0, 1, 2, 3) else DEFAULTS["roles"][k]
    out["roles"] = roles
    for key in ("avoid_title", "boost_title"):
        words = [str(w).strip().lower()[:30] for w in (pick(key) or []) if str(w).strip()]
        out[key] = list(dict.fromkeys(words))[:30]
    return out


def _bump_version(conn):
    conn.execute("INSERT INTO prefs (key, value) VALUES ('_version', '1') "
                 "ON CONFLICT(key) DO UPDATE SET value = CAST(value AS INTEGER) + 1")


def save_prefs(p: Dict) -> Dict:
    clean = validate(p)
    with _conn() as conn:
        for k, v in clean.items():
            conn.execute("INSERT INTO prefs (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                         (k, json.dumps(v)))
        _bump_version(conn)          # same transaction as the values
        conn.commit()
    return get_prefs()


def reset_prefs() -> Dict:
    with _conn() as conn:
        conn.execute("DELETE FROM prefs WHERE key NOT LIKE '\\_%' ESCAPE '\\'")
        _bump_version(conn)
        conn.commit()
    return get_prefs()


# ---- small internal state (e.g. which resume version the user last reviewed) ----
def get_state(key: str, default=None):
    with _conn() as conn:
        row = conn.execute("SELECT value FROM prefs WHERE key = ?", ("_" + key,)).fetchone()
    return json.loads(row["value"]) if row else default


def set_state(key: str, value):
    with _conn() as conn:
        conn.execute("INSERT INTO prefs (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                     ("_" + key, json.dumps(value)))
        conn.commit()


# ---- compiled form used by the matcher ----
def skill_pattern(label: str) -> str:
    """Library regex, or a safe word-match for a skill the user typed in themselves."""
    if label in SKILL_LIBRARY:
        return SKILL_LIBRARY[label]
    import re
    return r"(?<![\w])" + re.escape(label.lower()) + r"(?![\w])"


def city_words(keys: List[str]) -> List[str]:
    return [w for k in keys if k in CITIES for w in CITIES[k][1]]


def all_india_words() -> List[str]:
    return [w for _, (_, ws) in CITIES.items() for w in ws] + OTHER_INDIA
