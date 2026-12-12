# Design decisions

Decisions that apply to everyone using this project, with the reason behind each. Personal choices (your skills, pay, location, applications) belong in your own git-ignored `state.md`, `profile.json` and `search_config.json`.

## Ranking is deterministic and explainable
- Every score is a fixed formula (`scoring.WEIGHTS`) with a human-readable reason per component. No model decides ranking.
- Weights: core (must-have) skills 45, pay 20, preferred skills 15, location 10, title 5, seniority 5.
- Why: skills and pay predict a good fit better than job titles, which vary wildly between employers ("IT Administrator" and "Systems Engineer" can be the same job).

## What shows up is decided by skills and pay, not titles
- A posting must mention at least `min_core_skills` of your must-have skills (default 2).
- Listed pay below `salary_floor` is hidden; postings without pay stay visible (roughly 40% of postings list none).
- Pay is the midpoint of a posted range, so $90k–$110k counts as $100k.
- Skills from your profile are added to the built-in skill vocabulary, and skills are re-detected when ranking, so editing the profile takes effect on saved snapshots. This is what makes the tool work for any field, not only IT.
- The IT-specific "role focus" buttons were removed from the dashboard for the same reason: skills already decide what shows.

## Sources
- Preferred: direct ATS/company sources (Greenhouse, Lever).
- Job boards (LinkedIn, Indeed, Glassdoor, ZipRecruiter) come through two channels, neither of which touches your own accounts:
  - **JSearch** (RapidAPI): a paid/free-tier API over Google for Jobs. A monthly request budget protects the free tier.
  - **JobSpy**: open-source library reading logged-out public search pages, at low volume with pauses. It never takes credentials.
- Rejected: driving a logged-in LinkedIn session (including browser extensions). It violates LinkedIn's User Agreement and gets accounts restricted.
- Note: logged-out scraping is still against most boards' terms. JobSpy can be switched off in the dashboard's Settings (stored as `"jobspy": {"enabled": false}` in `search_config.json`) if you prefer JSearch only.
- LinkedIn's remote filter returns hybrid and on-site roles; JobSpy's `is_remote` flag is the reliable one.

## Location is measured, not guessed
- Home is a ZIP code plus a radius (10–100 miles in 10-mile steps), stored in `search_config.json` and shared by searches and filtering.
- Distances are straight-line from offline US Census Gazetteer data (`python -m job_finder_agent.setup_geo`), with no geocoding service calls.
- On-site/hybrid postings outside the radius are hidden. Remote postings are never distance-limited.
- A town the data can't place is kept as "check location", unless nothing in its state is within the radius (New England towns are not Census places).
- A place name several states share ("Denver Metropolitan Area", "Springfield") resolves to the one nearest your home. Hyphenated metros ("Dallas-Fort Worth Metroplex") fall back to their first city.
- There is no built-in town table: without the Census files, distances are unknown and on-site jobs match by name only. The Windows launcher downloads the files on first run.
- Work type filter: All / Remote / On-site & hybrid.

## Duplicates
- The same opening seen on several boards is merged by company + title + place, keeping the richest record. Regional company suffixes ("North America", "USA") are ignored when matching.

## Human approval gates
- Nothing is ever submitted automatically. The dashboard records decisions (approve, reject, shortlist, to-apply) with an audit trail in `decision_log.json`; applying happens on the employer's site, by you.
- Resume tailoring keeps one canonical resume and produces per-job copies with minimal, truthful edits. Never add skills, titles or experience the person hasn't confirmed, and never present a role description as a job title.

## Dashboard
- `npm start` (or `Start Job Finder.cmd`) runs a zero-dependency Node server bound to 127.0.0.1. It never ranks anything itself; it calls `python -m job_finder_agent.api`, so scoring has one implementation.
- Settings (profile, searches, JSearch key) are edited in the dashboard, so non-technical users never touch JSON. A save is validated completely before anything is written, so a rejected save changes nothing.
- The JSearch key is stored in git-ignored `local_secrets.json` and never sent back to the browser.
- The API only accepts requests whose Host/Origin is the dashboard itself, and changes only as JSON. That stops other websites (and DNS-rebinding) from reading jobs or changing settings through the browser.
- The toolbar's quick filters start from the saved profile; changing one is a temporary override for the session.
- Design: subtle Frutiger Aero (soft color fields, light glass), with no animations.

## Windows launcher
- `Start Job Finder.cmd` runs `scripts/windows/start.ps1`: it finds Python 3.10+ and Node 18+ (offering winget installs, with a Y/n prompt), creates `.venv`, reinstalls packages only when `requirements.txt` changes, downloads the Census data once, offers a desktop shortcut once, and starts the dashboard. If the dashboard is already running it just opens the browser.
- Keep the script ASCII-only with CRLF line endings (`.gitattributes` enforces CRLF); Windows PowerShell 5.1 misreads non-ASCII scripts.
