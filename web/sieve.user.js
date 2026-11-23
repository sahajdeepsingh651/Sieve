// ==UserScript==
// @name         Sieve Autofill
// @namespace    sieve.local
// @version      1.4.0
// @description  Fills job applications from your Sieve profile, drafts free-text answers, learns your edits. Never clicks submit.
// @match        https://*.greenhouse.io/*
// @match        https://jobs.lever.co/*
// @match        https://jobs.ashbyhq.com/*
// @match        https://*.myworkdayjobs.com/*
// @match        https://jobs.smartrecruiters.com/*
// @match        https://www.amazon.jobs/*
// @match        https://account.amazon.jobs/*
// @match        https://*.oraclecloud.com/hcmUI/*
// @match        https://careers.ibm.com/*
// @match        https://apply.careers.microsoft.com/*
// @match        https://www.google.com/about/careers/*
// @match        https://wellfound.com/*
// @match        https://www.workatastartup.com/*
// @match        http://127.0.0.1:5050/*
// @grant        GM_xmlhttpRequest
// @connect      127.0.0.1
// @run-at       document-idle
// ==/UserScript==

(function () {
  "use strict";
  const VERSION = "1.4.0";
  const API = "http://127.0.0.1:5050";

  // On the Sieve board itself: just announce that the script is installed.
  if (location.host === "127.0.0.1:5050") {
    document.documentElement.dataset.sieveExt = VERSION;
    return;
  }

  // ------------------------------------------------------------------ transport
  function gm(method, path, body, responseType) {
    return new Promise((resolve, reject) => {
      GM_xmlhttpRequest({
        method, url: API + path, responseType: responseType || "json",
        headers: { "Content-Type": "application/json", "X-Sieve": "1" },
        data: body ? JSON.stringify(body) : undefined,
        timeout: 60000,
        onload: (r) => (r.status >= 200 && r.status < 300 ? resolve(r.response) : reject(new Error((r.response && r.response.error) || "HTTP " + r.status))),
        onerror: () => reject(new Error("Sieve server not reachable at " + API)),
        ontimeout: () => reject(new Error("Sieve server timed out")),
      });
    });
  }
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  // Breadcrumb in the server log so "nothing happened" can be told apart from "script never ran".
  if (window.top === window) gm("GET", "/api/hello?v=" + VERSION + "&url=" + encodeURIComponent(location.href)).catch(() => {});

  // ------------------------------------------------------------------ field discovery
  const SKIP_TYPES = new Set(["hidden", "submit", "button", "image", "reset", "search", "password"]);
  const norm = (s) => (s || "").toLowerCase().replace(/\*|\(required\)|\(optional\)/g, " ").replace(/[^a-z0-9 ]+/g, " ").replace(/\s+/g, " ").trim().slice(0, 200);
  const clean = (s) => (s || "").replace(/\s+/g, " ").replace(/\s*[*✱]\s*$/, "").trim();
  const visible = (el) => el.type === "file" || !!(el.offsetParent || el.getClientRects().length);

  function containerText(el) {
    let node = el.parentElement;
    for (let i = 0; i < 6 && node && node !== document.body; i++, node = node.parentElement) {
      const lab = node.querySelector(":scope > label, :scope > legend, :scope > .label, :scope > .text, :scope > [class*='label'], :scope > [class*='question'], :scope > div > label");
      if (lab && !lab.contains(el) && clean(lab.innerText)) return clean(lab.innerText);
      if (node.matches("fieldset") && node.querySelector("legend")) return clean(node.querySelector("legend").innerText);
    }
    return "";
  }
  function labelOf(el) {
    let t = "";
    if (el.id) {
      const l = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
      if (l) t = l.innerText;
    }
    if (!t && el.getAttribute("aria-labelledby")) t = el.getAttribute("aria-labelledby").split(/\s+/).map((i) => (document.getElementById(i) || {}).innerText || "").join(" ");
    if (!t) t = el.getAttribute("aria-label") || "";
    if (!t && el.type !== "radio") { const l = el.closest("label"); if (l) t = l.innerText; }
    if (!t) t = containerText(el);
    if (!t) t = el.placeholder || el.name || "";
    return clean(t);
  }
  function optionLabel(el) {
    if (el.id) { const l = document.querySelector(`label[for="${CSS.escape(el.id)}"]`); if (l) return clean(l.innerText); }
    const l = el.closest("label"); if (l) return clean(l.innerText);
    return clean(el.value);
  }

  function collect() {
    const out = [];
    const radios = new Map();
    for (const el of document.querySelectorAll("input, textarea, select")) {
      if (SKIP_TYPES.has(el.type) || el.disabled || el.readOnly || !visible(el) || el.closest("#sieve-panel-host")) continue;
      // Hidden proxies (react-select's required-input shim, intl-tel search boxes).
      if (el.type !== "file" && (el.getAttribute("aria-hidden") === "true" || (el.tabIndex === -1 && !el.id && !el.name))) continue;
      if (el.type === "radio") {
        const key = el.name || containerText(el);
        if (!radios.has(key)) radios.set(key, { kind: "radio", els: [], label: "" });
        radios.get(key).els.push(el);
        continue;
      }
      const kind = el.tagName === "SELECT" ? "select" : el.tagName === "TEXTAREA" ? "textarea"
        : el.type === "file" ? "file" : el.type === "checkbox" ? "checkbox"
        : el.getAttribute("role") === "combobox" ? "combobox" : "text";
      let label = labelOf(el);
      // File inputs are usually labelled by their "Attach" button; the field name says what it is.
      if (kind === "file") label = clean(`${containerText(el)} ${el.id} ${el.name} ${label}`.replace(/[_-]+/g, " "));
      out.push({ kind, el, label });
    }
    for (const g of radios.values()) {
      const fs = g.els[0].closest("fieldset");
      g.label = clean((fs && fs.querySelector("legend") && fs.querySelector("legend").innerText) || containerText(g.els[0]) || g.els[0].name);
      g.el = g.els[0];
      out.push(g);
    }
    // Ashby-style Yes/No button pairs with no underlying input.
    for (const wrap of document.querySelectorAll("div, fieldset")) {
      const btns = [...wrap.querySelectorAll(":scope > button, :scope > div > button")];
      if (btns.length !== 2 || wrap.querySelector("input, textarea, select")) continue;
      const texts = btns.map((b) => clean(b.innerText).toLowerCase());
      if (texts[0] === "yes" && texts[1] === "no") out.push({ kind: "yesno", el: wrap, btns, label: containerText(wrap) || labelOf(wrap) });
    }
    return out;
  }

  // ------------------------------------------------------------------ what goes where
  const EEO = /\b(gender|race|ethnic|veteran|disab|hispanic|latino|sexual orientation|pronoun|transgender|religion|caste)\b/;
  const CONSENT = /\b(i (certify|agree|acknowledge|consent|confirm|understand)|terms|privacy (policy|notice)|declaration|attest)\b/;
  // Some employers disqualify AI-written applications (Canonical: "plagiarism, the use of AI ... will disqualify").
  // On those pages nothing is AI-drafted: the question goes to the human instead.
  const NO_AI = /plagiari[sz]m|use of (generative )?ai\b|ai[- ]generated|generated content|only my own words|written (entirely )?by (me|yourself)/i;
  const FREE_TEXT = /\?|\b(why|describe|tell us|explain|what (excites|interests|motivates)|cover letter|additional information|anything else|about yourself|summary)\b/;

  function profileValue(label, p) {
    const l = label.toLowerCase();
    // Long labels are narrative questions ("...visas and vaccinations. Are you willing...", "...your high school results...").
    // Keyword rules on them filled a travel-commitment question with "No" and a school-results essay with the university name.
    if (l.length > 120) return null;
    const R = [
      [/\bfirst\s*name|given name|forename/, p.first_name],
      [/\blast\s*name|surname|family name/, p.last_name],
      [/preferred (first )?name|nick ?name/, p.preferred_name || p.first_name],
      [/^(full |your |legal )?name\s*\*?$/, `${p.first_name} ${p.last_name}`],
      [/e-?mail/, p.email],
      [/phone|mobile|contact number|whatsapp/, p.phone],
      [/linkedin/, p.linkedin],
      [/github/, p.github],
      [/portfolio|personal (web)?site|^website|blog/, p.website || p.github],
      [/current (company|employer|organi[sz]ation)|^company( name)?$|present employer|most recent (company|employer)/, p.current_company],
      [/current (job )?title|current (role|designation)|^job title$|^title$/, p.current_title],
      [/years of (professional |relevant |total |work )?experience(?! (with|in|using|of) )|total experience|experience in years|how many years of (total |professional |relevant |work )?experience( do you have)?\s*\??$/, p.years_experience],
      [/notice period|serving notice|how soon can you join|joining time/, p.notice_period],
      [/current (ctc|compensation|salary|package|base)|present ctc/, p.current_ctc],
      [/expected (ctc|compensation|salary|package)|salary expectation|desired (salary|compensation)|compensation expectation/, p.expected_ctc],
      [/start date|earliest.*(start|join)|available to start|when can you start|date available/, p.earliest_start],
      [/(?<!high )(?<!secondary )\b(school|university|college|institution)\b(?!.*\b(perform|result|grade|marks|percentage|score)\b)/, p.university],
      [/\bdegree\b(?!.*\b(result|grade|score|percentage|class)\b)/, p.degree],
      [/discipline|major|field of study|specialization/, p.major],
      [/nationality/, p.nationality],
      [/passport (country|issuing)|country of (citizenship|passport)|citizenship/, p.citizenship_country],
      [/graduation (year|date)|year of graduation|passing year|grad year/, p.grad_year],
      [/\b(c?gpa|grade point)\b/, p.cgpa],
      [/sponsor|work visa|require.*visa/, p.needs_sponsorship],
      [/(currently|previously|ever).{0,30}(employed|worked|contracted).{0,20}(by|for|at)|former employee|worked here before/,
        ctx && ctx.job && ctx.job.company && l.includes(String(ctx.job.company).toLowerCase().split(/[ ,(]/)[0]) || /\bthis company\b|\bus\b|\bour\b/.test(l) ? "No" : null],
      [/in which country do you (currently )?(work|live|reside)|country (of|where you) (currently )?(residence|work|live|reside)|^country( of residence)?$|^country\b|current country/, (p.location || "India").split(",").pop().trim()],
      [/(legally )?(authori[sz]ed|eligible|permitted|right) to work/, /(united states|\bu\.?s\.?\b|canada|united kingdom|\buk\b|europe|australia|singapore|germany|ireland)/.test(l) ? "" : p.work_auth_india],
      [/relocat/, p.willing_to_relocate],
      [/how did you (hear|find|learn|get to know|come to know|come across)|where did you (hear|find)|^source$|how were you referred/, p.heard_from],
      [/are you (currently )?(based|located|living|residing) (in|out of|at)\b/, (() => {
        const m = l.match(/(?:in|out of|at)\s+([a-z .]+?)\s*\??$/);
        if (!m || !p.location) return "";
        const city = m[1].replace(/bengaluru/, "bangalore"), loc = p.location.toLowerCase().replace(/bengaluru/, "bangalore");
        return loc.includes(city.trim()) ? "Yes" : "No";
      })()],
      [/\b(city|location|where.*(based|located|live)|current address)\b/, p.location],
    ];
    for (const [rx, v] of R) if (rx.test(l)) return v || "";
    return null; // no rule for this label
  }

  // ------------------------------------------------------------------ setters
  function setValue(el, v) {
    const isCombo = el.getAttribute("role") === "combobox";
    const proto = el.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : el.tagName === "SELECT" ? HTMLSelectElement.prototype : HTMLInputElement.prototype;
    Object.getOwnPropertyDescriptor(proto, "value").set.call(el, v);
    for (const t of isCombo ? ["input"] : ["input", "change", "blur"]) el.dispatchEvent(new Event(t, { bubbles: true }));
  }
  function pickBest(options, want) {
    const w = norm(want);
    if (!w) return null;
    const yes = /^(y|yes|true)$/.test(w), no = /^(n|no|false)$/.test(w);
    const scored = options.map((o) => {
      const t = norm(o.text);
      let s = 0;
      if (t === w) s = 100;
      else if (yes && /^yes\b/.test(t)) s = 90;
      else if (no && /^no\b/.test(t)) s = 90;
      else if (t.startsWith(w) || w.startsWith(t)) s = 60;
      else if (t.includes(w) || (w.length > 3 && w.includes(t) && t.length > 2)) s = 40;
      // Sentence-style options: "I have never been employed by X" is a No, "I am authorized..." a Yes.
      else if (no && /\b(never|not|no|none|don t|do not|haven t|have not|am not|won t|will not)\b/.test(t)) s = 70;
      else if (yes && /^(i am|i have|i do|i will|i can|yes)\b/.test(t) && !/\b(never|not|no)\b/.test(t)) s = 50;
      return { o, s };
    }).filter((x) => x.s > 0).sort((a, b) => b.s - a.s);
    return scored.length ? scored[0].o : null;
  }
  function fillSelect(el, want) {
    const opts = [...el.options].filter((o) => o.value !== "" && !/^select|^choose|^--/i.test(o.text.trim())).map((o) => ({ text: o.text, value: o.value }));
    const best = pickBest(opts, want);
    if (!best) return false;
    setValue(el, best.value);
    return true;
  }
  function fillRadio(group, want) {
    const best = pickBest(group.els.map((e) => ({ text: optionLabel(e), el: e })), want);
    if (!best) return false;
    best.el.click();
    return true;
  }
  function comboOptions(el) {
    const lb = el.getAttribute("aria-controls") || el.getAttribute("aria-owns");
    const menu = lb && document.getElementById(lb);
    const opts = menu ? menu.querySelectorAll('[role="option"]') : document.querySelectorAll('[role="option"]');
    return [...opts].filter((o) => o.offsetParent || o.getClientRects().length).map((o) => ({ text: o.innerText, el: o }));
  }
  function press(node) {
    const o = { bubbles: true, cancelable: true, button: 0, view: window };
    node.dispatchEvent(new MouseEvent("mousedown", o));
    node.dispatchEvent(new MouseEvent("mouseup", o));
    node.dispatchEvent(new MouseEvent("click", o));
  }
  // Remote-search dropdowns (School, Discipline, Nationality) rarely contain the exact text of your profile value.
  // Try the full value, then its first words; for school/discipline fall back to "Other". Anything but the exact
  // value comes back as "loose" so the review shows it yellow ("check this"), never as a confident green.
  async function fillCombobox(el, want, label) {
    const w = String(want).trim(), words = w.split(/\s+/);
    const tries = [w];
    if (words.length > 2) tries.push(words.slice(0, 2).join(" "));
    if (words.length > 1) tries.push(words[0]);
    if (/^indian$/i.test(w)) tries.push("India");
    for (let i = 0; i < tries.length; i++) {
      if (await fillComboboxOnce(el, tries[i], label)) return i === 0 ? true : "loose";
    }
    if (/school|universit|college|institution|discipline|major|field of study|degree/i.test(label || "") && await fillComboboxOnce(el, "Other", label)) return "loose";
    return false;
  }
  async function fillComboboxOnce(el, want, label) {
    // Location autocompletes (Google Places etc.) only match on the city.
    const isLoc = /location|city/.test((label || "").toLowerCase());
    const typed = isLoc ? String(want).split(",")[0].trim() : String(want);
    // Greenhouse's react-select opens on a full press (mousedown + mouseup) of the control.
    el.focus();
    press(el.closest('[class*="control"]') || el);
    await sleep(300);
    let best = pickBest(comboOptions(el), typed);           // short lists (Yes/No): pick without typing
    if (!best) {
      setValue(el, typed);
      for (let i = 0; i < 12 && !best; i++) {              // remote lists (cities) take a moment
        await sleep(350);
        const opts = comboOptions(el);
        best = pickBest(opts, typed) || (isLoc && opts.length ? opts[0] : null);
      }
    }
    if (best) { press(best.el); await sleep(200); return true; }
    el.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
    return false;
  }
  async function attachResume(input, p) {
    const blob = await gm("GET", "/api/resume.pdf", null, "blob");
    const name = `${(p.first_name || "Resume").replace(/\s+/g, "_")}_${(p.last_name || "").replace(/\s+/g, "_")}_Resume.pdf`;
    const dt = new DataTransfer();
    dt.items.add(new File([blob], name, { type: "application/pdf" }));
    input.files = dt.files;
    input.dispatchEvent(new Event("input", { bubbles: true }));
    input.dispatchEvent(new Event("change", { bubbles: true }));
  }

  // ------------------------------------------------------------------ marking
  const COLORS = { filled: "#10b981", ai: "#eab308", you: "#ef4444", eeo: "#94a3b8" };
  const META = new WeakMap();   // field element -> { state, src }, read back by report() for the review table
  function mark(f, state, src) {
    META.set(f.el, { state, src: src || "" });
    const target = f.kind === "radio" ? (f.els[0].closest("fieldset") || f.els[0].parentElement) : f.kind === "file" ? (f.el.closest("div") || f.el) : f.el;
    if (!target || !target.style) return;
    target.style.outline = `2px solid ${COLORS[state]}`;
    target.style.outlineOffset = "2px";
    if (state === "ai" && f.el.style) f.el.style.background = "rgba(234,179,8,.12)";
    target.dataset.sieve = state;
  }

  // ------------------------------------------------------------------ main fill
  let ctx = null, lastRes = null;
  async function loadContext() {
    ctx = await gm("GET", "/api/autofill?url=" + encodeURIComponent(location.href));
    return ctx;
  }

  // Ashby-style Yes/No buttons. Only a plain yes/no answer clicks one, and never a button that would submit the form
  // (a <button> without a type inside a <form> is a submit button).
  function clickYesNo(f, want) {
    const w = String(want).trim();
    const b = /^(y|yes|true)$/i.test(w) ? f.btns[0] : /^(n|no|false)$/i.test(w) ? f.btns[1] : null;
    if (!b || b.getAttribute("type") === "submit" || (!b.hasAttribute("type") && b.form)) return false;
    b.click();
    return true;
  }
  let fillRun = null;
  function fill() {     // one fill at a time: the auto-fill and the panel button must not run in parallel
    if (!fillRun) fillRun = fillOnce().finally(() => { fillRun = null; });
    return fillRun;
  }
  async function fillOnce() {
    setStatus("Filling…");
    try { await loadContext(); } catch (e) { return setStatus(e.message, true); }
    const p = ctx.profile, learned = ctx.answers || {};
    const fields = collect();
    const res = { filled: 0, ai: 0, you: [], eeo: 0 };
    const drafts = [];
    let resumeDone = false;

    for (const f of fields) {
      const label = f.label || "";
      const l = label.toLowerCase();
      const empty = f.kind === "radio" ? !f.els.some((e) => e.checked)
        : f.kind === "checkbox" ? !f.el.checked
        : f.kind === "file" ? !(f.el.files && f.el.files.length)
        : f.kind === "yesno" ? true : !valueOf(f);
      if (!empty) continue;
      if (EEO.test(l)) { res.eeo++; mark(f, "eeo", "left blank on purpose"); continue; }
      if (f.kind === "checkbox") { if (CONSENT.test(l)) { res.you.push(f); mark(f, "you", "consent: you tick it"); } continue; }
      if (f.kind === "file") {
        if (/cover/.test(l)) continue;
        if (!resumeDone && (/resume|cv|curriculum/.test(l) || fields.filter((x) => x.kind === "file").length === 1)) {
          // Yellow, not green: some ATSs process the file asynchronously; eyeball that the filename shows.
          try { await attachResume(f.el, p); resumeDone = true; res.resume = true; mark(f, "ai", "resume"); } catch (e) { res.you.push(f); mark(f, "you", "resume upload failed"); }
        }
        continue;
      }

      let want = learned[norm(label)], src = "saved answer";
      if (want === undefined || want === null) { want = profileValue(label, p); src = "profile"; }

      if (want) {
        let ok = true;
        // Option lists phrase "where did you hear" a dozen ways; try close equivalents in order.
        const alts = /how did you|where did you|^source$|referred/.test(l) ? [want, "careers page", "company website", "website", "linkedin", "other"] : [want];
        if (f.kind === "select") ok = alts.some((a) => fillSelect(f.el, a));
        else if (f.kind === "radio") ok = alts.some((a) => fillRadio(f, a));
        else if (f.kind === "yesno") ok = clickYesNo(f, want);
        else if (f.kind === "combobox") ok = await fillCombobox(f.el, want, label);
        else {
          setValue(f.el, f.el.maxLength > 0 ? String(want).slice(0, f.el.maxLength) : String(want));
          await sleep(60);
          ok = !!f.el.value;   // autocompletes (Lever location) clear free text that wasn't picked from their list
        }
        if (ok === "loose") { res.ai++; mark(f, "ai", "closest dropdown match: check it"); }
        else if (ok) { res.filled++; mark(f, "filled", src); } else { res.you.push(f); mark(f, "you", "could not set the value"); }
        continue;
      }

      const freeText = f.kind === "textarea" || (f.kind === "text" && FREE_TEXT.test(l) && l.length > 20);
      if (freeText && label) drafts.push(f);
      else if (want === "" || f.el.required || f.el.getAttribute("aria-required") === "true" || /\*/.test(label + (f.el.closest("label") || {}).innerText)) { res.you.push(f); mark(f, "you", want === "" ? "your profile has no value" : "no rule for this question"); }
    }

    // AI drafts last (slowest), three at a time.
    const noAi = NO_AI.test(document.body.innerText || "");
    if (noAi) setStatus("This form says AI-written answers disqualify you: drafts are starting points in red. Rewrite them in your own words.");
    for (let i = 0; i < drafts.length; i += 3) {
      setStatus(`Drafting ${Math.min(i + 3, drafts.length)}/${drafts.length} answers…`);
      await Promise.all(drafts.slice(i, i + 3).map(async (f) => {
        try {
          const r = await gm("POST", "/api/draft", { url: location.href, id: ctx.job && ctx.job.id, question: f.label, max_words: f.el.maxLength > 0 ? Math.floor(f.el.maxLength / 7) : f.kind === "text" ? 20 : 150 });
          if (r.text) {
            setValue(f.el, f.el.maxLength > 0 ? r.text.slice(0, f.el.maxLength) : r.text);
            res.ai++;
            if (noAi) mark(f, "you", "THIS FORM BANS AI ANSWERS: rewrite in your own words"); else mark(f, "ai", "AI draft");
          } else { res.you.push(f); mark(f, "you", "personal fact the resume lacks"); }
        } catch (e) { res.you.push(f); mark(f, "you", "AI draft unavailable"); }
      }));
    }
    lastRes = res;
    renderResult(res);
  }

  // ------------------------------------------------------------------ learn on submit
  let lastCapture = 0;
  function snapshot() {
    return collect().map((f) => {
      // Same reader as the Autopilot report: an untouched <select> is "", a react-select shows its chosen text.
      const value = f.kind === "checkbox" || f.kind === "file" || f.kind === "yesno" ? "" : valueOf(f);
      return { label: f.label, value, kind: f.kind };
    }).filter((x) => x.label && x.value);
  }
  const NARRATIVE = /\b(why|describe|tell us|explain|what (excites|interests|motivates)|cover letter|additional information|anything else|about yourself|summary)\b/;
  let confirmWatch = null;
  function capture() {
    if (Date.now() - lastCapture < 5000) return;
    const fields = snapshot();
    // Only a filled application counts: an "Apply" button that merely opens the flow, or a site
    // search box, must not mark the job applied.
    const identity = fields.some((f) => /e-?mail|first name|full name|^name$/i.test(f.label));
    if (fields.length < 3 || !identity) return;
    lastCapture = Date.now();
    // Free text (why-this-company, cover letters) is company-specific: never reuse it elsewhere.
    const learnable = fields.filter((f) => f.kind !== "textarea" && f.value.length <= 100 && !(f.kind === "text" && NARRATIVE.test(f.label.toLowerCase())));
    // 1) Learn what you typed now. 2) Mark the job applied only once the site actually accepted the form:
    // a submit that fails validation (unticked consent box, captcha) keeps the form on screen and must not count.
    const url0 = location.href;
    gm("POST", "/api/submitted", { url: url0, fields: learnable, final: false })
      .then((r) => setStatus(`Saved ${r.learned} answers for next time`)).catch(() => {});
    watchForConfirmation(url0);
  }
  function watchForConfirmation(url0) {
    if (confirmWatch) return;
    const base = url0.split("#")[0], t0 = Date.now();
    const THANKS = /thank you for (applying|your application|submitting)|application (has been |was )?(successfully )?(submitted|received|sent)|we('ve| have) received your application|successfully (submitted|applied)/i;
    let goneFor = 0;
    confirmWatch = setInterval(() => {
      goneFor = formPresent() ? 0 : goneFor + 1;          // the form must stay gone: a re-render while it validates doesn't count
      const moved = location.href.split("#")[0] !== base, said = THANKS.test((document.body.innerText || "").slice(0, 20000));
      if (goneFor >= 3 || moved || said) {
        clearInterval(confirmWatch); confirmWatch = null;
        gm("POST", "/api/submitted", { url: url0, fields: [], final: true })
          .then((r) => setStatus(r.status === "applied" ? "Marked applied in Sieve ✓" : "Submitted")).catch(() => {});
      } else if (Date.now() - t0 > 180000) { clearInterval(confirmWatch); confirmWatch = null; }
    }, 1500);
  }
  document.addEventListener("submit", capture, true);
  document.addEventListener("click", (e) => {
    const b = e.target.closest && e.target.closest('button, input[type="submit"], [role="button"]');
    if (!b) return;
    const t = (b.innerText || b.value || "").trim().toLowerCase();
    if (/^(submit( application)?|apply( now)?|send application|submit your application)$/.test(t)) capture();
  }, true);


  // ------------------------------------------------------------------ programmatic API (used by Sieve Autopilot)
  // Autopilot drives a Chrome window; it calls these instead of simulating keystrokes, and reads back a
  // structured report so the board can show every field with where its value came from.
  let lastFields = [];
  const isRequired = (f) => (f.els || [f.el]).some((e) => e.required || e.getAttribute("aria-required") === "true") || /\*/.test(f.label || "");
  function valueOf(f) {
    if (f.kind === "radio") { const c = f.els.find((e) => e.checked); return c ? optionLabel(c) : ""; }
    if (f.kind === "select") return f.el.selectedOptions[0] && f.el.value !== "" ? clean(f.el.selectedOptions[0].text) : "";
    if (f.kind === "checkbox") return f.el.checked ? "checked" : "";
    if (f.kind === "file") return f.el.files && f.el.files.length ? [...f.el.files].map((x) => x.name).join(", ") : "";
    if (f.kind === "yesno") { const on = f.btns.find((b) => b.getAttribute("aria-pressed") === "true" || /active|selected|checked/.test(b.className)); return on ? clean(on.innerText) : ""; }
    if (f.kind === "combobox") {   // react-select keeps the chosen text beside the input, not in it
      const box = f.el.closest('[class*="control"]');
      const sv = box && box.querySelector('[class*="single-value"], [class*="singleValue"]');
      return clean(sv ? sv.innerText : f.el.value);
    }
    return f.el.value || "";
  }
  async function comboChoices(el) {
    try {
      el.focus(); press(el.closest('[class*="control"]') || el); await sleep(350);
      const t = comboOptions(el).map((o) => clean(o.text)).filter(Boolean).slice(0, 40);
      el.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
      return t;
    } catch (e) { return []; }
  }
  async function buildReport(withChoices) {
    lastFields = collect();
    const out = [];
    for (let i = 0; i < lastFields.length; i++) {
      const f = lastFields[i], m = META.get(f.el) || {}, value = valueOf(f);
      let options = [];
      if (f.kind === "select") options = [...f.el.options].filter((o) => o.value !== "" && !/^select|^choose|^--/i.test(o.text.trim())).map((o) => clean(o.text));
      else if (f.kind === "radio") options = f.els.map(optionLabel);
      else if (f.kind === "yesno") options = ["Yes", "No"];
      else if (f.kind === "combobox" && withChoices && m.state === "you" && !value) options = await comboChoices(f.el);
      const label = f.kind === "file" ? (/resume|cv|curriculum/i.test(f.label) ? "Resume / CV" : /cover/i.test(f.label) ? "Cover letter" : "File upload") : (f.label || f.kind);
      out.push({ i, label, kind: f.kind, options, required: isRequired(f), value,
                 state: m.state || (value ? "prefilled" : "empty"), src: m.src || (value ? "already on the form" : "") });
    }
    return out;
  }
  async function fillOne(i, want, label) {
    if (want == null || want === "") return false;
    // The page may have re-rendered since the question was asked: find the field again by its label.
    const fresh = collect(), same = (x) => clean(x.label || "").toLowerCase() === clean(label || "").toLowerCase();
    const f = label ? (fresh[i] && same(fresh[i]) ? fresh[i] : fresh.find(same)) : fresh[i];
    lastFields = fresh;
    if (!f) return false;
    let ok = false;
    if (f.kind === "select") ok = fillSelect(f.el, want);
    else if (f.kind === "radio") ok = fillRadio(f, want);
    else if (f.kind === "yesno") ok = clickYesNo(f, want);
    else if (f.kind === "combobox") ok = await fillCombobox(f.el, want, f.label);
    else if (f.kind === "checkbox") { if (/^(y|yes|true|checked)$/i.test(String(want)) && !f.el.checked) f.el.click(); ok = f.el.checked; }
    else if (f.kind === "file") ok = false;
    else { setValue(f.el, f.el.maxLength > 0 ? String(want).slice(0, f.el.maxLength) : String(want)); await sleep(60); ok = !!f.el.value; }
    if (ok && f.kind !== "file") ok = !!valueOf(f) || f.kind === "yesno";      // a value written to a detached element doesn't count
    if (ok) {
      mark(f, "filled", "you answered");
      if (lastRes) { lastRes.you = lastRes.you.filter((x) => x.el !== f.el); lastRes.filled++; if (shadow) renderResult(lastRes); }
    }
    return ok;
  }
  window.__sieve = {
    version: VERSION,
    formPresent: () => formPresent(),
    fill: async () => { await fill(); return buildReport(true); },
    report: (withChoices) => buildReport(!!withChoices),
    fillOne,
  };

  // ------------------------------------------------------------------ panel
  let shadow, statusEl, bodyEl;
  function panel() {
    if (shadow) return;
    const host = document.createElement("div");
    host.id = "sieve-panel-host";
    host.style.cssText = "position:fixed;right:16px;bottom:16px;z-index:2147483647";
    shadow = host.attachShadow({ mode: "open" });
    shadow.innerHTML = `<style>
      .p{font:13px/1.4 system-ui,sans-serif;background:#111;color:#eee;border-radius:12px;padding:10px 12px;width:280px;box-shadow:0 8px 30px rgba(0,0,0,.35)}
      .h{display:flex;align-items:center;gap:8px;font-weight:700}.h span{flex:1}
      .j{color:#aaa;font-size:12px;margin:2px 0 8px}
      button{font:inherit;border:0;border-radius:8px;padding:6px 10px;cursor:pointer}
      .go{background:#2dd4bf;color:#062b27;font-weight:600}.x{background:transparent;color:#888}
      .s{margin-top:8px;color:#ccc}.s.err{color:#f87171}
      ul{margin:6px 0 0;padding-left:16px;max-height:160px;overflow:auto}li{cursor:pointer;color:#fca5a5}li:hover{text-decoration:underline}
      .k{display:inline-block;width:9px;height:9px;border-radius:2px;margin-right:4px}
      .min .b{display:none}</style>
      <div class="p"><div class="h">▼ <span>Sieve</span><button class="x" id="min">–</button></div>
      <div class="b"><div class="j" id="job">Checking this posting…</div>
      <button class="go" id="fill">Fill application</button> <span style="color:#777;font-size:11px">Alt+Shift+F</span>
      <div class="s" id="st"></div><div id="res"></div>
      <div style="color:#777;font-size:11px;margin-top:8px">Never submits. Review, then click Submit yourself.</div></div></div>`;
    document.documentElement.appendChild(host);
    statusEl = shadow.getElementById("st");
    bodyEl = shadow.getElementById("res");
    shadow.getElementById("fill").onclick = fill;
    shadow.getElementById("min").onclick = () => shadow.querySelector(".p").classList.toggle("min");
    loadContext().then((c) => {
      shadow.getElementById("job").textContent = c.job ? `${c.job.title} · ${c.job.company}${c.job.status === "applied" ? " · already applied" : ""}` : "Not in your Sieve board (fill still works)";
    }).catch((e) => setStatus(e.message, true));
  }
  function setStatus(msg, err) {
    if (!statusEl) return;
    statusEl.textContent = msg;
    statusEl.className = "s" + (err ? " err" : "");
  }
  function renderResult(r) {
    setStatus("");
    const items = r.you.map((f, i) => `<li data-i="${i}">${(f.label || f.kind).slice(0, 60).replace(/</g, "&lt;")}</li>`).join("");
    bodyEl.innerHTML = `<div class="s">
      <span class="k" style="background:${COLORS.filled}"></span>${r.filled} filled &nbsp;
      <span class="k" style="background:${COLORS.ai}"></span>${r.ai} AI drafts &nbsp;
      <span class="k" style="background:${COLORS.you}"></span>${r.you.length} need you
      ${r.resume ? `<br><span class="k" style="background:${COLORS.ai}"></span>Resume attached — check the filename shows` : ""}
      ${r.eeo ? `<br><span class="k" style="background:${COLORS.eeo}"></span>${r.eeo} optional demographic, left blank` : ""}</div>
      ${items ? `<ul>${items}</ul>` : ""}`;
    bodyEl.querySelectorAll("li").forEach((li) => (li.onclick = () => {
      const f = r.you[+li.dataset.i];
      (f.el || f.els[0]).scrollIntoView({ block: "center", behavior: "smooth" });
      try { (f.el || f.els[0]).focus(); } catch (e) {}
    }));
  }

  // "Armed" = opened from Sieve's Prepare button. Survives in-tab navigation (Workday posting -> Apply -> form).
  const ARM = "sieve.armed";
  const armed = () => { try { return sessionStorage.getItem(ARM) === "1"; } catch (e) { return false; } };
  if (/sieve/.test(location.hash)) { try { sessionStorage.setItem(ARM, "1"); } catch (e) {} }

  // Show the panel where there is a form worth filling, or (top frame) whenever we were armed.
  function formFields() { return collect().filter((f) => f.kind !== "checkbox"); }
  function formPresent() {
    const fs = formFields();
    return fs.length >= 3 || fs.some((f) => f.kind === "textarea");
  }
  let autoDone = false;
  async function tick() {
    const present = formPresent();
    if (!present) {
      if (armed() && window.top === window) {
        panel();
        if (!bodyEl.innerHTML) setStatus("Waiting for the application form — click this site's Apply button (sign in if asked). I'll fill it when it appears.");
      }
      return;
    }
    panel();
    if (!autoDone && armed()) {
      autoDone = true;
      await sleep(800);
      await fill();
      try { sessionStorage.removeItem(ARM); } catch (e) {}   // multi-page forms: Alt+Shift+F on each next page
    }
  }
  let timer;
  new MutationObserver(() => { clearTimeout(timer); timer = setTimeout(tick, 600); }).observe(document.documentElement, { childList: true, subtree: true });
  tick();
  document.addEventListener("keydown", (e) => { if (e.altKey && e.shiftKey && e.code === "KeyF") { e.preventDefault(); panel(); fill(); } });
})();
