# Job Finder Agent

A personal job search tool. It pulls postings from LinkedIn, Indeed and other job boards, then ranks them against **your skills, your pay floor and your commute**, showing the reasons behind every score. It never applies for you: you review, decide, and apply yourself.

- Finds jobs by what you can do, not by job title, in any field: IT, nursing, trades, anything you can list skills for
- Hides postings that pay under your floor (keeps ones that don't list pay)
- Filters on-site jobs by real distance from your ZIP code (10–100 miles); remote jobs always show
- Merges the same job posted on several boards
- A dashboard in your browser to review, shortlist, and track what you've applied to

Everything runs on your own computer, and your settings and results stay there.

## Get started on Windows (one click)

1. **Download** this project: click the green **Code** button above, then **Download ZIP**, and unzip it anywhere (for example your Documents folder).
2. **Double-click `Start Job Finder.cmd`.**
   - If Windows shows "Windows protected your PC", click **More info**, then **Run anyway**. This happens with any downloaded script.
   - If Python or Node.js is missing, it offers to install them for you. Say **Y**.
   - The first run takes a minute or two. It also offers to put a **Job Finder** shortcut on your desktop.
3. The dashboard opens in your browser. **Keep the black window open** while you use it; close it to stop.

From then on, just double-click the shortcut (or `Start Job Finder.cmd`).

### Your first search
1. **Settings** opens automatically the first time. Fill in:
   - **Must-have skills**: what a job has to mention to show up (e.g. `Active Directory`, `PowerShell`, or `ICU`, `BLS`). This is the most important setting.
   - **Nice-to-have skills**: these raise a job's score but never hide it.
   - **Pay floor**, and how many must-have skills a job needs.
   - **Searches**: what to search the job boards for, near you and remote.
   - Click **Save settings**.
2. Enter your **ZIP code**, pick a distance, and click **Update area**.
3. Click **Fetch live jobs**. It takes a few minutes, because the boards are searched slowly on purpose.

Each job shows a score from 0 to 100 with a breakdown and reasons. Use **Approve**, **Shortlist**, **Add to apply list** or **Reject** to keep track. **Open job listing** takes you to the posting to apply.

### More results (optional): JSearch
Add a free [RapidAPI](https://rapidapi.com/) key for **JSearch** in Settings to also search Google for Jobs (LinkedIn, Indeed, Glassdoor, ZipRecruiter). The free tier is about 100 requests a month, and each fetch uses one request per search. The tool stops at the monthly budget.

## The fine print
- **JobSpy** (on by default) reads LinkedIn's and Indeed's public search pages without logging in, slowly. It never uses your accounts, but automated reading is still against those sites' terms of service, and heavy use can get your internet connection temporarily blocked by them. You can switch it off in Settings and use JSearch only.
- **Never connect this tool to your logged-in LinkedIn account.** That's how accounts get restricted.
- Location matching covers the US only.

## How the score works
| Component | Points | What earns them |
|---|---|---|
| Must-have skills | 45 | Share of your must-have skills the posting mentions |
| Pay | 20 | Meets your floor (half credit if pay isn't listed) |
| Nice-to-have skills | 15 | Share of your nice-to-haves mentioned |
| Location | 10 | Remote, or within your distance |
| Title | 5 | Matches a title you listed, or a related one |
| Seniority | 5 | At or above your level |

The reasoning behind each rule is in [docs/DESIGN_DECISIONS.md](docs/DESIGN_DECISIONS.md).

## Mac / Linux, or manual setup
Requires Python 3.10+ and Node.js 18+.

```bash
git clone https://github.com/nick0451/job-finder-agent.git
cd job-finder-agent
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
python -m pip install -r requirements.txt
python -m job_finder_agent.setup_geo   # one-time ZIP/city data (~2 MB from census.gov)
npm start                              # opens http://127.0.0.1:4317
```

Command line, if you prefer it:

```bash
python -m job_finder_agent.cli --live              # fetch + rank, saves a snapshot
python -m job_finder_agent.cli --latest --top 25   # re-rank the last snapshot, no network
```

## Where your data lives
All of these stay on your computer and are never uploaded or committed:

| File | What it holds |
|---|---|
| `profile.json` | Your skills, pay floor, titles (Settings saves it) |
| `search_config.json` | ZIP, distance, searches (Settings and the area box save it) |
| `local_secrets.json` | Your JSearch key, if you add one |
| `decision_log.json` | Your approve / shortlist / reject history |
| `source_feeds/live/` | Fetched jobs |

The dashboard only listens on your own computer (127.0.0.1) and refuses requests from other websites.

## Using it with Claude Code
`CLAUDE.md` gives Claude the project's goals and rules. Copy `state.example.md` to `state.md` for your own private notes between sessions. Claude can help tune your profile, review matches, or tailor a copy of your resume for a specific job, keeping edits minimal and truthful.

## Project layout
- `Start Job Finder.cmd`, `scripts/windows/start.ps1`: one-click Windows launcher
- `job_finder_agent/`: Python engine (job sources, scoring, location, settings, the dashboard's JSON API)
- `web/`: dashboard (zero-dependency Node server plus static page)
- `tests/`: unit tests (`python -m unittest discover -s tests`); network calls are faked
- `profile.example.json`, `search_config.example.json`: starting settings for new users

## Known limitations
- `job_finder_agent/resume_tailoring.py` is an early placeholder and isn't connected to the dashboard.
- `python main.py` opens an older desktop window; the web dashboard is the maintained one.

## Credits
- Location data: [US Census Bureau Gazetteer files](https://www.census.gov/geographies/reference-files/time-series/geo/gazetteer-files.html) (public domain)
- Board search: [JobSpy](https://github.com/speedyapply/JobSpy) (MIT)

## License
MIT. See [LICENSE](LICENSE).
