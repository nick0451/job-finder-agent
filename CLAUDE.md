# Job Finder Agent

## Objective
Design and build a job search engine that aggregates job openings from multiple sources, ranks them using deterministic AI-assisted scoring, and helps automate the highest-value application workflow. The system should maximize the number of relevant opportunities considered while reducing noise, improving match quality, and optionally personalizing resume and cover letter content for each application.

## Core Goal
Create a practical, extensible agentic workflow that can:
- discover jobs across multiple channels and sources
- normalize and deduplicate postings
- evaluate fit using explainable, deterministic criteria
- prioritize the best matches for the user
- optionally tailor resume/cover letter content to each role
- support semi-automated or fully automated application flows where appropriate

## Constraints
- Prefer transparent, auditable ranking logic over opaque black-box sorting.
- Keep the matching engine deterministic where possible: fixed heuristics, stable scoring, reproducible filters.
- Treat AI as a decision support layer, not a hidden source of random ranking.
- Respect user privacy and avoid unauthorized actions.
- Avoid mass application spam or rule-breaking automation.
- Keep the pipeline modular so each stage can be improved independently: discovery, parsing, scoring, personalization, application.
- Ensure the project can be run and reasoned about by multiple agents across chats.

## Product Vision
The system should act like a research and application copilot for the user:
- gather jobs from public postings and company career pages
- extract structured signals: title, seniority, skills, salary, remote status, stack, domain, location
- compare those signals against the user profile and target role preferences
- rank opportunities by probability of fit and strategic value
- highlight borderline matches and suggest resume tuning
- when allowed, automate the final application step with controlled human review

## Deterministic AI / Decision Architecture
Use AI for interpretation and synthesis, but anchor decisions to deterministic rules:
- fixed feature extraction from job descriptions
- normalized skill and experience scoring
- explicit weighting for role alignment, seniority, employer fit, and growth opportunity
- stable ranking formulas and thresholding
- human-readable reasons for each score

This keeps the system explainable and easier to debug than fully implicit ranking.

## Resume Personalization Strategy
When personalizing application materials:
- keep resume edits minimal and targeted
- emphasize evidence that matches the posting's requirements
- avoid fabricating experience or credentials
- maintain a single source of truth for the canonical resume
- generate role-specific variants from a template with constrained modifications
- require user review before submission when automation is enabled

## Risk Controls
- no silent auto-apply without explicit approval
- no unsafe credential or identity handling
- no scraping or automation that violates platform terms
- no irreversible application actions without review and audit logs

## Orchestration Methodology for Sub-Agents
If the project is split across specialized agents, the orchestration pattern will be:
1. Shared project contract: every sub-agent receives the same core context from CLAUDE.md and state.md.
2. Single source of truth: state.md is the runtime memory for the active objective, open tasks, decisions, and blockers.
3. Clear role boundaries: one agent handles job discovery, another handles normalization, another scoring, another resume personalization, another application automation.
4. Standard I/O contract per agent: inputs, outputs, and required evidence must be explicit.
5. Synchronous checkpoints: after each agent completes a stage, a coordinator reviews artifacts and updates state.md before the next agent starts.
6. Deterministic handoff: every handoff includes the normalized job record, score rationale, and the latest constraints.
7. Human approval gates: any action that affects applications or resume content must be escalated to the user for confirmation.

This keeps sub-agents aligned by enforcing a shared objective, standardized passing format, and state-based continuity rather than ad hoc memory.

## Initial Project Direction
Phase 1:
- define user profile and job preferences
- choose source integrations and data collection strategy
- build job ingestion and normalization pipeline
- create ranking model with deterministic scoring

### Approved Source Strategy
The project will use a multi-source coverage model rather than depending on a single platform:
- primary sources: Greenhouse, Lever, company career pages, and other direct ATS/public career pages
- secondary sources: LinkedIn Jobs and Indeed for broader reach and supplemental coverage
- niche sources: Wellfound, remote-first boards, and domain-specific boards where relevant
- manual/approval-based sources: recruiter-driven or browser-assisted intake when a source is harder to automate legally or technically

This keeps the system broad and resilient while favoring sources that are easier to normalize and align with fair, compliant automation practices.

### Source Prioritization Policy
- Prefer direct ATS/company pages as the base of the pipeline because they are the most normalized and least duplicative.
- Treat LinkedIn and Indeed as supplemental, not foundational, due to access restrictions, anti-bot controls, and platform terms.
- Deduplicate frequently across sources using normalized title, company, URL, and description signatures.
- Maintain explicit approval gates before any high-risk or high-automation source uses.

Phase 2:
- add resume tailoring layer
- create explainable match reports
- prototype semi-automated application workflow

Phase 3:
- add monitoring, deduplication, and scheduling
- improve ranking with feedback loops
- evaluate real-world performance and fine-tune thresholds

## Success Criteria
The project succeeds when it can reliably:
- ingest and normalize many job postings
- score and prioritize the best fits consistently
- explain why each opportunity ranks where it does
- generate tailored resume variants with minimal changes
- support user-approved automated application workflows

## Local vs. shared files
- `state.md` is each user's private runtime ledger (git-ignored). Start one from `state.example.md`.
- Shared design decisions and their reasons live in `docs/DESIGN_DECISIONS.md`; update it when a decision applies to everyone using the project.
- Personal settings live in `profile.json`, `search_config.json` and `local_secrets.json` (git-ignored; templates are the `*.example.json` files; the dashboard's Settings panel writes them). Never hardcode a user's skills, pay, or location in code, and keep examples and tests free of the maintainer's own location.
- Never commit resumes, tailored applications, decision logs, or live job snapshots.
