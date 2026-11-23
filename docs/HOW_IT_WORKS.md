# Sieve: how it works

Sieve is a personal job board. Every morning it crawls ~58 job sources, throws away every posting
that doesn't fit your criteria (level, location, role type), ranks the rest by fit, and serves
them at **http://127.0.0.1:5050**. When a job looks right, one key opens the real application form
and a browser userscript fills it in. You review it and click Submit yourself.

Everything runs on this laptop. Nothing is hosted.

---

## Daily use

| When | What |
|---|---|
| First time you're at the laptop each day (after 05:00, screen unlocked) | Crawl runs automatically, then a desktop notification lists new top matches and due follow-ups |
| Morning | Open the board → Inbox → triage with `j`/`k` (move), `s` (save), `x` (skip) |
| Applying | `p` on a job → form opens and fills → fix red fields, read yellow ones → Submit (auto-marked Applied) |
| Referrals | `r` on a job → drafted LinkedIn message + people search at that company |
| Weekly | **Follow up** view (applied 7+ days ago) · **Insights** (skill gaps vs the market) |
| When your resume changes | A ⚠ appears next to **Preferences**. Open it to see what the resume now says, accept what's right, Save |
| When your goals change | **Preferences** → change years / cities / skills → **Save & re-rank** (~20 s; Undo in the toast) |

Useful commands (run from the repo with `.venv/bin/python main.py …`):

| Command | Does |
|---|---|
| `run` | Crawl now (`-c "Google,Stripe"` for a subset) |
| `rescore` | Re-run the matcher on every stored job (keeps statuses/notes). The Preferences page does this for you on Save; run it by hand only after editing `analyzer/scorer.py` |
| `serve` | Start the board (normally the `job-crawler-ui` service does this) |
| `notify` | Send the desktop notification for the latest crawl |
| `apply <exact-id>` | Mark applied from the terminal (ambiguous names are refused) |

---

## Diagram 0: the whole system

What happens each day, from crawl to a submitted application? (Sequence diagram: edges are numbered.)

```mermaid
flowchart LR
    TIMER(["Daily gate · first unlock after 05:00"])
    subgraph SRC["Job sources (58)"]
        direction TB
        ATS(("Company ATS APIs<br/>Greenhouse · Lever · Ashby · Workday<br/>SmartRecruiters · Oracle · Eightfold<br/>Keka · Workable · YC · Wellfound"))
        BIG(("Big-company APIs<br/>Google · Amazon · IBM"))
        BOARDS(("Boards<br/>LinkedIn · Wellfound · YC"))
    end
    CRAWL["Crawlers"]
    MATCH["Matcher"]
    DB[("jobs.db")]
    NOTIFY["Desktop notification"]
    SERVER["Local server :5050"]
    BOARD["Board UI"]
    US["Autofill userscript"]
    FORM(("Company application form"))
    CLAUDE(("claude -p"))

    TIMER -->|1| CRAWL
    CRAWL -.->|2| ATS
    CRAWL -.->|2| BIG
    CRAWL -.->|2| BOARDS
    CRAWL -->|3| MATCH
    MATCH -->|4| DB
    DB -->|5| NOTIFY
    DB -->|6| SERVER
    SERVER -->|7| BOARD
    BOARD -->|8| FORM
    US -->|9| FORM
    US <-.->|9| SERVER
    SERVER -.->|9| CLAUDE
    FORM -->|10| US
    US -->|10| SERVER
```

1. The **daily gate** (systemd user service `job-crawler-gate.service`, `assist/daily_gate.py`) starts `job-crawler.service`, which runs `run_daily.sh`, the first time you are at the laptop each day: after 05:00, no successful crawl yet today, session active and not locked, network up; at most 3 tries a day. (The old 08:00 timer is disabled; `systemctl --user enable --now job-crawler.timer` brings it back.) That waits
   for the network, then runs the **Crawlers**.
2. The **Crawlers** call each source in parallel: **Company ATS APIs**, **Big-company APIs**, and
   the **Boards**. Each crawler either returns postings or raises. A source that fails or returns
   0 postings is recorded as failed, not silently treated as empty.
3. Every posting goes through the **Matcher**, which gives a verdict (eligible / stretch / rejected)
   and a 0–100 fit score. See diagram 1.
4. Postings land in **jobs.db** (SQLite). Existing rows keep their status and notes. `last_seen_at`
   marks what this crawl saw, so postings a company removed show as closed.
5. **Desktop notification** lists today's new matches and any due follow-ups.
6. The **Local server** (`job-crawler-ui` service, starts at login) reads jobs.db live.
7. The **Board UI** shows Inbox / Stretch / Filtered out / pipeline views.
8. Pressing `p` on a job opens the **Company application form** in a new tab, tagged `#sieve`.
9. The **Autofill userscript** (Violentmonkey) sees the tag and fills the form. It gets the profile,
   saved answers and resume from the **Local server**, and asks the server to draft free-text answers
   with **claude -p** (your Claude Code login, no API key).
10. When you click Submit on the **Company application form**, the userscript sends the short
    answers back to the **Local server**. The server marks the job Applied and saves those answers
    for the next form.

---

## Diagram 1: one posting through the matcher

Why is a job in the Inbox, in Stretch, or filtered out? (Sequence diagram, numbered.) The numbers in the
diagram are the defaults for 1.5 years of experience; they move with your **Preferences**.

```mermaid
flowchart TB
    IN(["Posting · title, location, description"])
    SEN{"Seniority gate"}
    ROLE{"Role-type gate"}
    LOC{"Location gate"}
    STR{"Stretch check"}
    SCORE["Fit score · stack 40 · domain 25 · level 20 · location 5"]
    OUT[("Filtered out · with reason")]
    STRETCH[("Stretch view")]
    INBOX[("Inbox")]

    IN -->|1| SEN
    SEN -- "1 · senior / staff / lead / II+ / asks 4+ yrs" --> OUT
    SEN -->|2| ROLE
    ROLE -- "2 · sales / support / hardware / intern / PhD" --> OUT
    ROLE -->|3| LOC
    LOC -- "3 · outside India, Chennai-only" --> OUT
    LOC -->|4| STR
    STR -->|5| SCORE
    SCORE -- "6 · stretch" --> STRETCH
    SCORE -- "6 · eligible" --> INBOX
```

1. **Seniority gate**: rejects titles containing Senior/Staff/Principal/Lead/Manager/Architect or a
   level II and above (SDE-2, Engineer 3, L5…). It also rejects any job whose required experience is 4+ years. The years
   come from the title if it states them ("(4-8 Yrs)"). Otherwise it's the *smallest* "N years" in the
   description, ignoring "Masters + 0 years"-style alternative-degree paths. This step forks: a reject
   goes to **Filtered out** with the reason stored, and a pass goes on.
2. **Role-type gate**: must be an engineering title, and not sales/solutions/support/customer/hardware/
   intern/PhD-track. Same fork as step 1.
3. **Location gate**: an Indian hub (Bengaluru, Pune, Hyderabad, Mumbai, NCR, Nashik) or remote that
   is explicitly worldwide/APAC. Chennai-only is out. Same fork.
4. **Stretch check**: asks exactly 3 years, has an "Intermediate"/mid-level title, or is remote with
   no stated policy (some Wellfound posts) → stretch.
5. **Fit score**: resume-stack matches (Go weighted highest, then distributed systems, Kubernetes,
   gRPC…), domain from the title (systems/infra > backend > general SWE > consulting/frontend/QA),
   level fit, location. A small company-bar bonus is added on top.
6. Fork on the stretch flag: stretch jobs go to **Stretch view**, the rest to **Inbox**, sorted by
   score.

Every rejected posting stays in **Filtered out** with its reason, so a wrong rejection can be spotted
and rescued (`s`). *What counts as a good job* (years, cities, skills, title keywords) is set on the
**Preferences** page; the gate *logic* lives in `analyzer/scorer.py`.

---

## Preferences, and what your resume does (and doesn't) do

**Roles.** Preferences → Roles says what kind of engineer you want to be, judged from the job title: Full-stack, AI / ML
and Backend are *Target* (rank highest); Systems / distributed and general "Software Engineer" are *Good*; Data is *OK*;
DevOps / SRE / cloud-platform ops is *Avoid* (filtered out, visible under Filtered out). A title like "Backend Engineer,
Cloud Platform" counts as backend; "Platform Engineer" counts as DevOps. Skills defaults lean the same way (Python, Go,
LLM / GenAI, Microservices, PostgreSQL as Key; Kubernetes, Docker, cloud as Nice).

**Preferences** (sidebar → You → Preferences) holds everything about what you want. It is stored in
`jobs.db` and read by the matcher on every crawl and re-rank:

| Setting | Effect |
|---|---|
| Years of experience | The one number behind level. For *y* years: JD asking ≤ ceil(y) → eligible; ceil(y)+1 → Stretch; more → filtered out. "Level II" titles are admitted from 2.5 yrs, "Senior" from 5, "Staff/Principal/Lead" from 8. Management titles are always out (IC roles only). Below 3 yrs, entry-level titles rank high; above, low |
| Cities | ✓ preferred (rank higher, and accepted even with no "India" in the text) · ✕ excluded (a job located *only* there is filtered out) · off. Option: *only* preferred cities |
| Remote | Include remote roles that explicitly say worldwide / APAC |
| Skills | Off / Nice / Good / Key per skill, plus your own. Key skills weigh most and show as "missing" on jobs that lack them |
| Title keywords | "Filter out titles containing…" and "Rank higher when the title contains…" |

**Your resume does not change these automatically.** A wrong guess about years of experience would
silently flood the Inbox with roles that reject you, so the resume only *suggests*:

- It is re-read whenever the file changes (path: `RESUME_PATH` in `.env`).
- **Preferences → Resume check** shows what it found: years of full-time experience (from the dates
  in the Experience section; internships are listed separately), skills it found that aren't in your
  list (one click to add), and contact details that differ from your Profile.
- Nothing is applied until you press **Save & re-rank**. After a save the resume counts as reviewed.

Besides suggestions, the resume file is used directly in three places: it is the PDF the autofill
uploads, the source text for AI drafts, and the "on your resume" column of the Insights skill radar.
The Profile page's contact fields start from your resume but are plain editable values, not live-parsed.

---

## Diagram 2: what the autofill does on a form

Which fields get filled automatically, and which are left for you? (Sequence diagram, numbered.)

```mermaid
flowchart TB
    OPEN(["Form opened with #sieve, or Alt+Shift+F"])
    FIELDS["Find fields + labels"]
    KIND{"What is this field?"}
    PROFILE[/"Profile + saved answers"/]
    DRAFT["AI draft"]
    GREEN["Green · filled"]
    YELLOW["Yellow · read it"]
    RED["Red · needs you"]
    SUBMIT(["You click Submit"])
    LEARN[("Saved answers + job → Applied")]

    OPEN -->|1| FIELDS
    FIELDS -->|2| KIND
    KIND -.->|3| PROFILE
    KIND -- "3 · known question" --> GREEN
    KIND -- "4 · free-text question" --> DRAFT
    DRAFT --> YELLOW
    KIND -- "5 · consent / salary blank / no match" --> RED
    GREEN -->|6| SUBMIT
    YELLOW -->|6| SUBMIT
    RED -->|6| SUBMIT
    SUBMIT -->|7| LEARN
```

1. The userscript starts when a supported application page has a form. It fills automatically when
   the tab was opened from the board's Prepare button. On sign-in sites (Workday, Amazon…) it waits
   until the form appears after you click the site's Apply button. On later pages of a multi-page
   form, press `Alt+Shift+F`.
2. **Find fields + labels**: text boxes, dropdowns (including Greenhouse's searchable ones), radio
   groups, Yes/No buttons, file inputs.
3. **What is this field?** For known questions (name, email, phone, LinkedIn, GitHub, country, city,
   current company, years of experience, notice period, CTC, work authorization, "worked here
   before?", "how did you hear"…), it looks up **Profile + saved answers** and fills them → **Green**.
4. Free-text questions (why this company, cover letter) get an **AI draft** from `claude -p`, using only
   your resume, the job description and a short brief of the company taken from its own website (fetched once per
   company, cached 30 days; it starts loading when you press Autopilot) → **Yellow**. The resume upload is also yellow:
   check that the filename shows.
5. Legal acknowledgements, a blank profile value, demographic questions (left blank, grey) and
   anything it can't match → **Red**. The panel lists them; click one to jump to it.
6. You review and click **Submit**. The script never clicks it.
7. On Submit it saves your short factual answers for reuse (never free text, never demographics)
   and marks the job **Applied**, which updates the daily goal and streak.

Support level by site:

| Site | Level |
|---|---|
| Greenhouse, Lever, Ashby | Tested end to end (except a real upload): ~10–11 fields per form |
| Workday, SmartRecruiters, Amazon, Oracle (Uber, Akamai), IBM, Microsoft, Google, Wellfound, Work at a Startup | Basic: generic label matching, untested on real forms |
| LinkedIn (Meta, Flipkart, LinkedIn jobs) | Not supported: Easy Apply lives on LinkedIn |

---

## Autopilot: Chrome fills it, asks you, you review and Submit

Press `f` on a job (or the **Autopilot ▶** button). A visible Chrome window opens the application, fills it, and
stops with the form ready. **You review it in that window and click Submit yourself. Autopilot never does.**

```
f on a job -> board server starts assist/autopilot.py (a subprocess) -> Chrome (own profile, ~/.sieve/chrome-profile)
  -> waits for the form (sign in / click Apply yourself if the site needs it)
  -> runs the same fill code as the Firefox userscript (web/sieve.user.js, via its window.__sieve API)
  -> anything it can't answer becomes a question on the board's Autopilot tab -> you answer -> it types it in
     and saves it to "learned answers" (you are asked each question once)
  -> "Ready for your review": the Chrome window stays open on the form; the board lists every field with where
     its value came from (profile / saved answer / AI draft / you answered / left blank / needs you) + a screenshot
  -> you click Submit in Chrome -> the board marks the job Applied
```

What it will not do, by design:

- **Submit.** Two independent guards: the filler has no code path that clicks or submits, and the page blocks any
  script-made click on a submit-like button and any submit with no human click/keypress in the last 90 s.
- **Guess consent, legal or demographic answers.** Consent boxes are left unticked; gender/race/veteran/disability
  stay blank; anything without a clear rule is asked, not guessed. Long narrative questions never match keyword
  rules (a "willing to travel / visas" question once matched the sponsorship rule and got "No").
- **AI-draft where it's banned.** If the form says AI-written answers disqualify you (Canonical does), nothing is
  drafted and you get the questions to write yourself.
- **Run on LinkedIn** (automating it risks your account), or on sites outside the supported list.

First run on a site that needs an account (Workday, Infosys, Deloitte): sign in once in the Autopilot Chrome window;
the profile remembers it. Captchas and email codes are yours too. Screenshots (and videos with `"record": true`) land in
`data/autopilot/` (git-ignored; they contain your details).

Check it works: `.venv/bin/python tests/e2e_autopilot.py` runs a headless Chrome against a local fake application form
on a throwaway database (asks, answers, never submits, blocks a script-made submit, detects your submit, doesn't re-ask).

**Mail (Gmail).** Profile-free setup on the **Mail** page (key `m`): Gmail address + a Google app password, saved only in `~/.config/sieve/gmail.json` (chmod 600). The board checks the inbox read-only every 10 minutes (`assist/mail.py`), keeps mail from companies you saved/applied to (matched by company name with an ATS sender such as Greenhouse/Lever/Ashby, or the company's own domain), labels it received / assessment / interview / rejection / offer with keyword rules (no AI, nothing leaves the laptop), shows it on the Mail page and on the job, suggests the status change, and sends a desktop notification for interviews, assessments, offers and rejections.

**Background fill and Review.** One-page forms (Greenhouse / Lever / Ashby) are filled by a **headless** Chrome in the background (`assist/autopilot.py`, profile `~/.sieve/chrome-profile-headless`), so nothing appears on your screen; the tab closes once the form is filled. **Review application** (key `v`) opens a **visible** Chrome window (a second runner, profile `~/.sieve/chrome-profile`), fills the form again from your saved answers and the cached AI drafts (`draft_cache`: one draft per job + question + resume version, so both fills show identical text), and raises the window. Sign-in sites (Workday, Wellfound…) open visibly from the start because you have to log in. Answers you give are saved per job (`job_answers`, any length) and, when short, learned for all jobs; a long free-text answer never lands in another company's form.

**Submit safety.** Two layers: the filler has no code that clicks Submit, and an in-page guard blocks synthetic clicks on submit-type buttons, `form.submit()` and submit events unless you clicked/typed in the tab within 90 s. The userscript's bridge to the board is private to the injected script (page scripts, ads and embeds cannot call it; sub-frames are refused) and only runs on hosts that match the userscript's `@match` list exactly. A job is marked **Applied** only after the site accepts the form (the form disappears, the page moves to a confirmation, or it says "application received"): a submit that fails validation is not counted, and the tab is never auto-closed.

**Today view.** The board opens on **Today** whenever Autopilot has work: your prepared applications, ready ones first, then ones needing answers, then still filling, then submitted. Open one to see the full job page (description, why it matched) with an Autopilot panel on top: its questions to answer inline, what was filled (AI drafts are yellow in the form), and **Review application ▶** (key `v`), which switches Chrome to that job's filled tab. You check it and click Submit; the board then marks it Applied.

**Morning batch.** `run_daily.sh` ends with `main.py autopilot`: right after the crawl it takes your top N inbox jobs
(N = Preferences → Autopilot, default 10, 0 = off) on one-page forms (Greenhouse / Lever / Ashby; sign-in sites like
Workday are skipped), moves them to Saved, and opens them as **tabs in one Chrome window**. A runner (`assist/autopilot.py
--serve`, started with `systemd-run` so the daily service ending or a board restart doesn't close your tabs) fills them
one after another, fetches each company's brief for the AI answers, and sends a desktop notification when it's done.
You come back to: the Autopilot tab listing who needs answers, and N filled tabs to review and submit. An answer you
give once (e.g. nationality) is applied to the same question on the other tabs. Once a day (use `main.py autopilot --force`
or the **Prepare my top N now** button to run it again); roles that were already prepared, or re-posted copies of them, are
never picked twice. Close the Chrome window when you're done; unsubmitted tabs are marked closed.

Limits to know: fill takes 30–60 s on long forms; remote-search dropdowns (School, Nationality) are asked when the exact
text isn't in the list; a form that re-renders after load is detected and re-filled once.

---

## Where things live

| Path | What |
|---|---|
| `config.py` | The 58 sources (`COMPANIES`) and how each is crawled |
| `crawlers/` | One crawler per source type (`greenhouse.py`, `workday.py`, `google.py`, `wellfound.py`, `infosys.py`, `avature.py` for Deloitte, …) |
| `analyzer/scorer.py` | The matcher: gates, stretch rules, scoring (reads Preferences) |
| `analyzer/rescore.py` | Re-rank all stored jobs (used by the Preferences page and `main.py rescore`) |
| `db/storage.py` | SQLite schema, migrations, status changes |
| `engine.py` | Runs all crawlers in parallel, records per-source success/failure |
| `server.py` | The board's HTTP server and JSON API |
| `web/index.html` | The board UI (single file, no build step) |
| `web/sieve.user.js` | The autofill userscript (also what Autopilot injects into Chrome) |
| `assist/autopilot.py` | Autopilot: runner (Chrome tabs via Playwright), question queue, submit guards, morning batch |
| `assist/apply_urls.py` | Where each posting's application form lives, and which sites can be batched |
| `tests/e2e_autopilot.py` | End-to-end test of Autopilot on a local fake form |
| `assist/prefs.py` | Preferences store, the skill vocabulary, city list, how years map to filters |
| `assist/resume_intel.py` | Reads the resume and suggests years / skills / contact details |
| `assist/` (rest) | Profile & saved answers, `claude -p` drafting (assist/llm.py), insights (skill radar, follow-ups) |
| `run_daily.sh` | What the daily timer runs: wait for network → crawl → notify |
| `assist/daily_gate.py` + `~/.config/systemd/user/job-crawler-gate.service` | Starts the daily crawl when you first sit down (replaces the 08:00 timer) |
| `~/.config/systemd/user/job-crawler.service` | The oneshot that runs `run_daily.sh` |
| `~/.config/systemd/user/job-crawler-ui.service` | Keeps the board running while you're logged in |
| `.env` (gitignored) | optional `RESUME_PATH` (no API keys are needed: drafting uses your `claude` login) |

## Data and privacy

- Everything lives in `jobs.db` on this laptop. The server only listens on `127.0.0.1`. It rejects
  requests with a foreign `Host` header (DNS rebinding), and rejects writes without the `X-Sieve`
  header, so other websites can't change data or read your profile.
- **What leaves the machine:** the crawl requests to job sites; and for each AI draft or referral
  message, your resume text, that job's description and the company brief go to Anthropic through your logged-in `claude` CLI (the first draft for a company also lets Claude search and read that company's website).

## Testing without touching your data

`SIEVE_DB=/path/to/copy.db SIEVE_PORT=5051 .venv/bin/python main.py serve` runs a second board on a copy of
the database. Use it for experiments; saving preferences or changing a job's status re-writes the DB.

## Troubleshooting

| Symptom | Check |
|---|---|
| Board doesn't load | `systemctl --user status job-crawler-ui` · `tail logs/server.log` |
| No new jobs | Board → sources pill: which sources failed and why · `tail logs/cron.log` |
| Autopilot stuck / Chrome didn't open | `tail logs/autopilot.log` · Stop it on the Autopilot tab · it needs a display (the service inherits `DISPLAY` from your session) |
| No Sieve panel on a form | Violentmonkey installed and script enabled? Reload the form. `grep "autofill script" logs/server.log` shows every page the script loaded on; if the page isn't listed, the script didn't run there |
| Panel says "server not reachable" | The board service is down: `systemctl --user restart job-crawler-ui` |
| A good job was filtered out | **Filtered out** view shows the reason → `s` rescues it; fix the rule in `analyzer/scorer.py` and `rescore` |
