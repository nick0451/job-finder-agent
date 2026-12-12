# Source Registry and Priority Model

## Objective
Define the job source strategy in a way that is durable, explainable, and easy to extend without losing the core design intent.

## Source Categories

### 1. Primary Sources
These are the backbone of the job intake system.
- Greenhouse
- Lever
- Company career pages
- Other direct ATS customer-facing career pages

Why:
- highest normalization quality
- broad coverage across startups and mid-size companies
- easier to deduplicate and compare
- lower legal and anti-bot friction than mass-platform scraping

### 2. Secondary Sources
These provide additional reach, but should remain supplemental.
- LinkedIn Jobs
- Indeed

Why:
- broad discovery value
- useful when the direct ATS pipeline misses opportunities
- but more limited by terms, bot protections, and platform friction

### 3. Tertiary Sources
Useful for specific contexts and broader coverage.
- Wellfound
- remote-first boards
- niche domain boards
- event-based recruiting channels

Why:
- useful for targeted search or startup discovery
- higher variance in quality and formatting
- should be lower priority than ATS sources

### 4. Manual/Approved Sources
Human-driven or low-automation intake channels.
- recruiter referrals
- direct outreach intake
- browser-assisted collection with explicit approval

Why:
- reduces risk when automation would violate platform terms or be operationally noisy
- good for strategic opportunities that are not easy to ingest mechanically

## Priority Rules
1. Prefer ATS and direct career-page postings over public board scraping.
2. Deduplicate across URL, title, company, and normalized description before scoring.
3. Rank sources by freshness, normalization quality, and user relevance.
4. Keep LinkedIn and Indeed as supplemental discoverability channels, not the default source of truth.
5. Require explicit review before using any source with higher automation risk or platform friction.

## Default Intake Composition
A healthy initial mix should look roughly like:
- 55% direct ATS / company career pages
- 25% LinkedIn + Indeed coverage
- 20% niche and manual sources

This gives the project enough reach without depending too heavily on the most sensitive or noisy inputs.

## Phase Gate
Before adding a new source, each source should be assessed on:
- legal/compliance risk
- normalization quality
- duplication potential
- signal quality for the target role profile
- maintenance burden

## Next Step
Move to the next planning object: the source registry and ingestion orchestration contract, including fetch, normalize, dedupe, and score flows.
