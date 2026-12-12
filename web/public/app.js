// Job Finder Agent dashboard client.
// All job text comes from external boards, so it is only ever inserted as text nodes.

const $ = (id) => document.getElementById(id);

const WORK_LABELS = { all: "All", remote: "Remote", onsite: "On-site & hybrid" };
const ROLE_LABELS = { all: "All roles", systems: "Systems", m365: "M365", identity: "Identity", cloud: "Cloud" };
const BREAKDOWN_LABELS = {
  title: "Title", must_have: "Must-have skills", preferred: "Preferred skills",
  location: "Location", salary: "Salary", seniority: "Seniority",
};
const STATUS_LABELS = {
  approved: "Approved", rejected: "Rejected", to_apply: "To apply", shortlist: "Shortlisted",
  pending_approval: "Needs review", ready: "Ready",
};
const TABS = [
  { id: "all", label: "All", match: () => true },
  { id: "worklist", label: "Worklist", match: (s) => s === "to_apply" || s === "shortlist" },
  { id: "pending", label: "Unreviewed", match: (s) => s === "pending_approval" || s === "ready" },
  { id: "approved", label: "Approved", match: (s) => s === "approved" },
  { id: "to_apply", label: "To apply", match: (s) => s === "to_apply" },
  { id: "shortlist", label: "Shortlist", match: (s) => s === "shortlist" },
  { id: "rejected", label: "Rejected", match: (s) => s === "rejected" },
];
const NEGATIVE_REASON = /not a close|missing|below|differs|poor|could not|no explicit salary|does not|not declare/i;

const state = {
  // salary/seniority/skills/pay: "" means "use the saved profile"; a value is a temporary view override.
  controls: { feed: "latest", sort: "score", role: "all", salary: "", seniority: "", work: "all", skills: "", pay: "" },
  settings: null,
  data: null,
  tab: "all",
  selectedKey: null,
  loading: false,
};

// ---------- helpers ----------

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(attrs)) {
    if (value === undefined || value === null || value === false) continue;
    if (name === "class") node.className = value;
    else if (name.startsWith("on")) node.addEventListener(name.slice(2), value);
    else node.setAttribute(name, value === true ? "" : value);
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined || child === false) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

const money = (value) => (value ? `$${Math.round(value).toLocaleString()}` : null);
const orbTier = (score) => (score >= 70 ? "high" : score >= 50 ? "mid" : "low");

function safeUrl(value) {
  try {
    const url = new URL(value);
    return url.protocol === "http:" || url.protocol === "https:" ? url.href : null;
  } catch {
    return null;
  }
}

function toast(message, kind = "ok", ms = 6000) {
  const node = el("div", { class: `toast ${kind}`, role: kind === "error" ? "alert" : "status" }, message);
  $("toasts").append(node);
  setTimeout(() => node.remove(), ms);
}

async function api(path, options = {}) {
  const response = await fetch(path, { headers: { "Content-Type": "application/json" }, ...options });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok || payload.error) throw new Error(payload.error || `Request failed (${response.status})`);
  return payload;
}

function saveControls() {
  try { localStorage.setItem("jfa.controls.v3", JSON.stringify(state.controls)); } catch { /* storage unavailable */ }
}

function loadControls() {
  try {
    const saved = JSON.parse(localStorage.getItem("jfa.controls.v3") || "null");
    if (saved && typeof saved === "object") Object.assign(state.controls, saved);
  } catch { /* storage unavailable */ }
}

// Markdown-ish descriptions from boards: drop escapes, keep **bold**, everything else as text.
function descriptionNodes(text) {
  const clean = (text || "No description provided.").replace(/\\([\\`*_{}\[\]()#+\-.!|])/g, "$1");
  return clean.split(/\*\*(.+?)\*\*/g).map((part, index) => (index % 2 ? el("strong", {}, part) : document.createTextNode(part)));
}

// ---------- data ----------

async function loadSnapshots() {
  const { snapshots } = await api("/api/snapshots");
  const select = $("feedSelect");
  select.replaceChildren(
    el("option", { value: "latest" }, "Latest snapshot"),
    ...snapshots.map((name) => el("option", { value: name }, name.replace(/^jobs_(\d{4})(\d{2})(\d{2})_(\d{2})(\d{2}).*$/, "$1-$2-$3 $4:$5"))),
    el("option", { value: "demo" }, "Demo feed"),
  );
  if (![...select.options].some((option) => option.value === state.controls.feed)) state.controls.feed = "latest";
  select.value = state.controls.feed;
}

async function loadJobs() {
  const { feed, sort, role, salary, seniority, work, skills, pay } = state.controls;
  const params = new URLSearchParams({ feed, sort, role, work });
  if (salary) params.set("salary", salary);
  if (seniority) params.set("seniority", seniority);
  if (skills !== "") params.set("skills", skills);
  if (pay !== "") params.set("pay", pay ? "on" : "off");
  state.loading = true;
  $("countsText").textContent = "Ranking…";
  try {
    state.data = await api(`/api/jobs?${params}`);
    syncToolbarToProfile(state.data.profile || {});
    renderArea();
    render();
  } catch (error) {
    toast(`Could not load jobs: ${error.message}`, "error");
    $("countsText").textContent = "Could not load jobs.";
  } finally {
    state.loading = false;
  }
}

// Toolbar shows the saved profile's values unless the user has overridden them this session.
function syncToolbarToProfile(profile) {
  const { controls } = state;
  if (!controls.salary) $("salaryInput").value = profile.salary_floor ?? "";
  if (!controls.seniority && profile.seniority) $("senioritySelect").value = profile.seniority;
  if (controls.skills === "") $("skillsSelect").value = String(profile.min_core_skills ?? 2);
  if (controls.pay === "") $("payToggle").checked = Boolean(profile.pay_filter);
}

// ---------- settings ----------

const splitList = (text) => text.split(/[\n,]/).map((item) => item.trim()).filter(Boolean);
let forgetKey = false;

function fillSettings(settings) {
  const { profile, search } = settings;
  $("setMustHave").value = (profile.must_have_skills || []).join("\n");
  $("setPreferred").value = (profile.preferred_skills || []).join("\n");
  $("setRoles").value = (profile.target_roles || []).join("\n");
  $("setSalary").value = profile.salary_floor ?? "";
  $("setSeniority").value = profile.seniority || "";
  $("setHideBelow").checked = profile.hide_below_floor !== false;
  $("setMinSkills").replaceChildren(...[0, 1, 2, 3, 4].map((n) => el("option", { value: n }, n === 0 ? "Any (show all)" : `At least ${n}`)));
  $("setMinSkills").value = String(profile.min_core_skills ?? 2);
  $("setLocalQueries").value = search.queries.filter((q) => !q.remote).map((q) => q.query).join("\n");
  $("setRemoteQueries").value = search.queries.filter((q) => q.remote).map((q) => q.query).join("\n");
  $("setJobspy").checked = search.jobspy_enabled;
  forgetKey = false;
  $("setJsearchKey").value = "";
  $("setJsearchKey").placeholder = settings.jsearch_key_set ? "Key saved. Leave blank to keep it." : "Paste your RapidAPI key";
  const note = $("jsearchNote");
  note.replaceChildren("Adds Google for Jobs results (LinkedIn, Indeed, Glassdoor, ZipRecruiter). Free tier is about 100 requests a month.");
  if (settings.jsearch_key_set) {
    note.append(" ", el("button", { type: "button", class: "linkish", onclick: () => { forgetKey = true; $("setJsearchKey").placeholder = "Key will be removed when you save."; } }, "Remove saved key"));
  }
  updateQueryNote();
}

function updateQueryNote() {
  const count = splitLines($("setLocalQueries").value).length + splitLines($("setRemoteQueries").value).length;
  const max = state.settings?.limits?.max_queries ?? 15;
  $("queryNote").textContent = `${count} of ${max} searches. Each fetch uses one JSearch request per search.`;
}

const splitLines = (text) => text.split("\n").map((line) => line.trim()).filter(Boolean);

async function openSettings(show = true) {
  try {
    state.settings = await api("/api/settings");
  } catch (error) {
    toast(`Could not load settings: ${error.message}`, "error");
    return;
  }
  fillSettings(state.settings);
  $("welcomeBanner").hidden = !state.settings.profile_is_example;
  $("settingsPanel").hidden = !show;
  $("settingsButton").setAttribute("aria-expanded", String(show));
  if (show) $("setMustHave").focus();
}

function closeSettings() {
  $("settingsPanel").hidden = true;
  $("settingsButton").setAttribute("aria-expanded", "false");
}

async function saveSettings(event) {
  event.preventDefault();
  const mustHave = splitList($("setMustHave").value);
  const minSkills = Number($("setMinSkills").value);
  if (!mustHave.length) return toast("Add at least one must-have skill.", "error");
  if (minSkills > mustHave.length) return toast(`You listed ${mustHave.length} must-have skill(s), so "required" can't be ${minSkills}.`, "error");
  const queries = [
    ...splitLines($("setLocalQueries").value).map((query) => ({ query, remote: false })),
    ...splitLines($("setRemoteQueries").value).map((query) => ({ query, remote: true })),
  ];
  if (!queries.length) return toast("Add at least one search.", "error");
  const body = {
    profile: {
      must_have_skills: mustHave,
      preferred_skills: splitList($("setPreferred").value),
      target_roles: splitList($("setRoles").value),
      salary_floor: $("setSalary").value === "" ? null : Number($("setSalary").value),
      seniority: $("setSeniority").value || null,
      min_core_skills: minSkills,
      hide_below_floor: $("setHideBelow").checked,
    },
    search: { queries, jobspy_enabled: $("setJobspy").checked },
  };
  const key = $("setJsearchKey").value.trim();
  if (key) body.jsearch_api_key = key;
  else if (forgetKey) body.jsearch_api_key = "";

  $("settingsSave").disabled = true;
  try {
    await api("/api/settings", { method: "POST", body: JSON.stringify(body) });
    // New profile values take over the toolbar.
    Object.assign(state.controls, { salary: "", seniority: "", skills: "", pay: "" });
    saveControls();
    closeSettings();
    $("welcomeBanner").hidden = true;
    toast("Settings saved. Fetch live jobs to search with your new searches.", "ok", 8000);
    await loadJobs();
  } catch (error) {
    toast(error.message, "error", 9000);
  } finally {
    $("settingsSave").disabled = false;
  }
}

async function decide(key, action) {
  try {
    await api("/api/decision", { method: "POST", body: JSON.stringify({ key, action }) });
    await loadJobs();
  } catch (error) {
    toast(`Could not save decision: ${error.message}`, "error");
  }
}

// ---------- live fetch ----------

let pollTimer = null;

function showFetching(running) {
  $("fetchButton").disabled = running;
  $("fetchProgress").hidden = !running;
}

async function pollFetch() {
  const status = await api("/api/fetch").catch(() => null);
  if (!status) return;
  if (status.running) {
    showFetching(true);
    const seconds = Math.round((Date.now() - new Date(status.startedAt).getTime()) / 1000);
    $("fetchText").textContent = `Fetching live jobs… ${seconds}s (JobSpy pauses between searches)`;
    pollTimer = setTimeout(pollFetch, 3000);
    return;
  }
  showFetching(false);
  if (pollTimer === null) return; // nothing was in flight when the page opened
  pollTimer = null;
  if (status.error) {
    toast(`Live fetch failed: ${status.error}`, "error", 10000);
    return;
  }
  const { count, warnings = [] } = status.result || {};
  toast(`Fetched ${count} jobs.`, "ok");
  for (const warning of warnings) toast(warning, "error", 12000);
  state.controls.feed = "latest";
  saveControls();
  await loadSnapshots();
  await loadJobs();
}

async function startFetch() {
  try {
    await api("/api/fetch", { method: "POST" });
    pollTimer = -1;
    pollFetch();
  } catch (error) {
    toast(`Could not start fetch: ${error.message}`, "error");
  }
}

// ---------- rendering ----------

function visibleJobs() {
  const tab = TABS.find((item) => item.id === state.tab) || TABS[0];
  return (state.data?.jobs || []).filter((job) => tab.match(job.status));
}

function renderRolePills() {
  const container = $("rolePills");
  if (!container) return; // role focus is IT-specific; the default dashboard filters by skills instead
  const roles = state.data?.role_families || Object.keys(ROLE_LABELS);
  container.replaceChildren(...roles.map((role) => el("button", {
    class: "pill", type: "button", role: "radio",
    "aria-checked": String(state.controls.role === role),
    onclick: () => { state.controls.role = role; saveControls(); renderRolePills(); loadJobs(); },
  }, ROLE_LABELS[role] || role)));
}

function renderWorkPills() {
  $("workPills").replaceChildren(...Object.entries(WORK_LABELS).map(([value, label]) => el("button", {
    class: "pill", type: "button", role: "radio",
    "aria-checked": String(state.controls.work === value),
    onclick: () => { state.controls.work = value; saveControls(); renderWorkPills(); loadJobs(); },
  }, label)));
}

// Search area lives in search_config.json (shared with live fetches), not in the browser.
function renderArea() {
  const profile = state.data?.profile;
  if (!profile) return;
  const select = $("radiusSelect");
  if (!select.options.length) {
    select.replaceChildren(...(profile.radius_choices || []).map((miles) => el("option", { value: miles }, `${miles} miles`)));
  }
  if (document.activeElement !== $("zipInput")) $("zipInput").value = profile.home_zip || "";
  select.value = String(profile.radius_miles);
  $("areaNote").textContent = `Searching around ${profile.home}${profile.home_zip ? ` (${profile.home_zip})` : ""}. Remote jobs are not limited by distance.`;
}

async function saveArea(event) {
  event.preventDefault();
  const zip = $("zipInput").value.trim();
  const radius = Number($("radiusSelect").value);
  if (!/^\d{5}$/.test(zip)) {
    toast("Enter a 5-digit ZIP code.", "error");
    return;
  }
  $("areaButton").disabled = true;
  try {
    const area = await api("/api/area", { method: "POST", body: JSON.stringify({ zip, radius }) });
    toast(`Area set to ${radius} miles around ${area.location} (${zip}). Fetch live jobs to search it; the current snapshot only covers the old area.`, "ok", 9000);
    await loadJobs();
  } catch (error) {
    toast(error.message, "error");
  } finally {
    $("areaButton").disabled = false;
  }
}

function renderCounts() {
  const counts = state.data?.counts;
  const profile = state.data?.profile;
  const node = $("countsText");
  if (!counts) return node.replaceChildren();
  const parts = [el("b", {}, `${counts.shown}`), ` of ${counts.in_feed} jobs shown`];
  if (counts.hidden_role) parts.push(` · ${counts.hidden_role} outside role focus`);
  if (counts.hidden_area) parts.push(` · ${counts.hidden_area} beyond ${profile.radius_miles} mi of ${profile.home}`);
  if (counts.hidden_skills) parts.push(` · ${counts.hidden_skills} with fewer than ${profile.min_core_skills} core skills`);
  if (counts.hidden_pay) parts.push(` · ${counts.hidden_pay} paying under $${Number(profile.salary_floor).toLocaleString()}`);
  if (counts.hidden_work_type) parts.push(` · ${counts.hidden_work_type} ${state.controls.work === "remote" ? "not remote" : "remote"}`);
  node.replaceChildren(...parts);
  $("feedLabel").textContent = `Feed: ${state.data.feed}`;
}

function renderTabs() {
  const jobs = state.data?.jobs || [];
  $("reviewTabs").replaceChildren(...TABS.map((tab) => el("button", {
    class: "tab", type: "button", "aria-pressed": String(state.tab === tab.id),
    onclick: () => { state.tab = tab.id; render(); },
  }, tab.label, el("span", { class: "count" }, jobs.filter((job) => tab.match(job.status)).length))));
}

function locationChips(job) {
  const chips = [];
  if (job.remote) chips.push(el("span", { class: "chip remote" }, "Remote"));
  else if (job.distance_miles !== null && job.distance_miles !== undefined) chips.push(el("span", { class: "chip" }, `${job.distance_miles} mi`));
  else if (job.location_status === "unclear") chips.push(el("span", { class: "chip warn", title: "Location could not be placed; check whether it is remote" }, "Check location"));
  return chips;
}

function statusChip(job) {
  if (job.status === "pending_approval" || job.status === "ready") return null;
  return el("span", { class: `chip status-${job.status}` }, STATUS_LABELS[job.status]);
}

function renderList() {
  const jobs = visibleJobs();
  if (!jobs.some((job) => job.key === state.selectedKey)) state.selectedKey = jobs[0]?.key ?? null;
  const list = $("cardList");
  if (!jobs.length) {
    list.replaceChildren(el("p", { class: "empty" }, state.data?.jobs?.length ? "Nothing in this view yet." : "No jobs match these settings."));
    return;
  }
  list.replaceChildren(...jobs.map((job) => el("button", {
    class: "job-card", type: "button", "data-key": job.key,
    "aria-current": String(job.key === state.selectedKey),
    onclick: () => select(job.key),
  },
  el("div", { class: `orb ${orbTier(job.score)}`, "aria-label": `Score ${job.score}` }, el("span", {}, job.score)),
  el("div", { class: "meta" },
    el("h3", {}, job.title),
    el("p", { class: "sub" }, `${job.company} · ${job.location || "Location not listed"}`),
    el("div", { class: "chips" },
      ...locationChips(job),
      money(job.salary) && el("span", { class: "chip pay" }, money(job.salary)),
      statusChip(job),
    ),
  ))));
}

function renderDetail() {
  const pane = $("detailPane");
  const job = (state.data?.jobs || []).find((item) => item.key === state.selectedKey);
  if (!job) {
    pane.replaceChildren(el("p", { class: "empty" }, "Select a job to see why it ranks where it does."));
    return;
  }
  const max = state.data.breakdown_max || {};
  const url = safeUrl(job.url);
  const action = (label, kind, name, current) => el("button", {
    class: `aqua small ${kind}`, type: "button", disabled: current, onclick: () => decide(job.key, name),
  }, label);

  pane.replaceChildren(
    el("div", { class: "detail-head" },
      el("div", { class: `orb large ${orbTier(job.score)}`, "aria-label": `Score ${job.score} out of 100` }, el("span", {}, job.score)),
      el("div", {},
        el("h2", {}, job.title),
        el("p", { class: "sub" }, `${job.company} · ${job.location || "Location not listed"}`),
      ),
    ),
    el("div", { class: "chips" },
      ...locationChips(job).map((chip) => (chip.classList.add("big"), chip)),
      el("span", { class: "chip big pay" }, money(job.salary) || "Salary not listed"),
      job.seniority && el("span", { class: "chip big" }, `Seniority: ${job.seniority}`),
      el("span", { class: "chip big" }, `Source: ${job.source}${job.via ? ` via ${job.via}` : ""}`),
      el("span", { class: `chip big status-${job.status}` }, STATUS_LABELS[job.status] || job.status),
    ),
    el("div", { class: "actions" },
      action("✓ Approve", "go", "approve", job.status === "approved"),
      action("➜ Add to apply list", "primary", "to_apply", job.status === "to_apply"),
      action("★ Shortlist", "warn", "shortlist", job.status === "shortlist"),
      action("✕ Reject", "stop", "reject", job.status === "rejected"),
      !["pending_approval", "ready"].includes(job.status) && action("Clear decision", "", "clear", false),
    ),
    url && el("div", { class: "links" },
      el("a", { class: "aqua small", href: url, target: "_blank", rel: "noopener noreferrer" }, "Open job listing ↗"),
      el("button", {
        class: "aqua small", type: "button",
        onclick: () => navigator.clipboard.writeText(url).then(() => toast("Link copied."), () => toast("Could not copy link.", "error")),
      }, "Copy link"),
    ),
    el("section", { class: "panel" },
      el("h4", {}, "Fit summary"),
      el("p", { class: "fit" }, job.fit_summary),
    ),
    el("section", { class: "panel" },
      el("h4", {}, "Score breakdown"),
      el("div", { class: "bars" }, ...Object.entries(job.breakdown).flatMap(([name, value]) => {
        const limit = max[name] || 10;
        const pct = Math.max(0, Math.min(100, (value / limit) * 100));
        return [
          el("span", {}, BREAKDOWN_LABELS[name] || name),
          el("div", { class: `bar${value >= limit ? " full" : ""}`, role: "img", "aria-label": `${value} of ${limit}` }, el("i", { style: `width:${pct}%` })),
          el("span", { class: "num" }, `${value}/${limit}`),
        ];
      })),
    ),
    el("section", { class: "panel" },
      el("h4", {}, "Why this match?"),
      el("ul", { class: "reasons" }, ...job.reasons.map((reason) => {
        const negative = NEGATIVE_REASON.test(reason);
        return el("li", {}, el("span", { class: `mark${negative ? " minus" : ""}`, "aria-hidden": "true" }, negative ? "–" : "✓"), el("span", {}, reason));
      })),
    ),
    job.skills.length > 0 && el("section", { class: "panel" },
      el("h4", {}, "Skills detected"),
      el("div", { class: "chips" }, ...job.skills.map((skill) => el("span", { class: "chip" }, skill))),
    ),
    el("section", { class: "panel" },
      el("h4", {}, "Full description"),
      el("div", { class: "description" }, ...descriptionNodes(job.description)),
    ),
  );
}

function renderSources() {
  $("sourceList").replaceChildren(...(state.data?.sources || []).map((source) => el("li", {},
    el("b", {}, source.name.replaceAll("_", " ")),
    source.approval_required ? " · per-job review" : " · direct",
    el("br"),
    el("span", { style: "color: var(--ink-soft)" }, source.description),
  )));
}

function render() {
  renderRolePills();
  renderWorkPills();
  renderCounts();
  renderTabs();
  renderList();
  renderDetail();
  renderSources();
}

function select(key) {
  state.selectedKey = key;
  for (const card of document.querySelectorAll(".job-card")) card.setAttribute("aria-current", String(card.dataset.key === key));
  renderDetail();
}

// ---------- wiring ----------

function bindControls() {
  const { controls } = state;
  $("sortSelect").value = controls.sort;
  if (controls.seniority) $("senioritySelect").value = controls.seniority;
  if (controls.skills !== "") $("skillsSelect").value = controls.skills;
  if (controls.pay !== "") $("payToggle").checked = controls.pay;
  if (controls.salary) $("salaryInput").value = controls.salary;

  const update = (name, value) => { controls[name] = value; saveControls(); loadJobs(); };
  $("feedSelect").addEventListener("change", (event) => update("feed", event.target.value));
  $("sortSelect").addEventListener("change", (event) => update("sort", event.target.value));
  $("senioritySelect").addEventListener("change", (event) => update("seniority", event.target.value));
  $("areaForm").addEventListener("submit", saveArea);
  $("radiusSelect").addEventListener("change", () => $("areaForm").requestSubmit());
  $("salaryInput").addEventListener("change", (event) => update("salary", event.target.value));
  $("skillsSelect").addEventListener("change", (event) => update("skills", event.target.value));
  $("payToggle").addEventListener("change", (event) => update("pay", event.target.checked));
  $("fetchButton").addEventListener("click", startFetch);
  $("settingsButton").addEventListener("click", () => ($("settingsPanel").hidden ? openSettings(true) : closeSettings()));
  $("settingsCancel").addEventListener("click", closeSettings);
  $("settingsPanel").addEventListener("submit", saveSettings);
  $("setLocalQueries").addEventListener("input", updateQueryNote);
  $("setRemoteQueries").addEventListener("input", updateQueryNote);

  $("cardList").addEventListener("keydown", (event) => {
    if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
    const jobs = visibleJobs();
    const index = jobs.findIndex((job) => job.key === state.selectedKey);
    const next = jobs[Math.max(0, Math.min(jobs.length - 1, index + (event.key === "ArrowDown" ? 1 : -1)))];
    if (!next) return;
    event.preventDefault();
    select(next.key);
    document.querySelector(`.job-card[data-key="${CSS.escape(next.key)}"]`)?.focus();
  });
}

async function init() {
  loadControls();
  bindControls();
  renderRolePills();
  renderWorkPills();
  try {
    await loadSnapshots();
  } catch (error) {
    toast(`Could not list snapshots: ${error.message}`, "error");
  }
  await loadJobs();
  pollFetch(); // resume the progress bar if a fetch is already running
  await openSettings(false);
  if (state.settings?.profile_is_example) {
    $("settingsPanel").hidden = false;
    $("settingsButton").setAttribute("aria-expanded", "true");
  }
}

init();
