import example_config  # noqa: F401  (must run before job_finder_agent reads settings)
import json
import os
import tempfile
import unittest
import urllib.error
from pathlib import Path

from job_finder_agent.cli import build_default_profile
from job_finder_agent.ingestion import JobIngestionOrchestrator
from job_finder_agent.live_sources import (
    JobSpySource,
    JSearchSource,
    QuotaLedger,
    SearchConfig,
    SearchQuery,
    annual_salary,
    fetch_live_jobs,
    jobspy_record_to_posting,
    jsearch_record_to_posting,
)
from job_finder_agent.geo import resolve_place, zip_coordinates
from job_finder_agent.models import JobPosting, UserProfile
from job_finder_agent.pipeline import matches_role_family, rank_jobs
from job_finder_agent.scoring import location_status, score_job
from job_finder_agent.sources import extract_skills, merge_duplicate_postings

NAN = float("nan")

JSEARCH_RECORD = {
    "job_title": "Senior Exchange Engineer",
    "employer_name": "Northwind Health",
    "job_publisher": "LinkedIn",
    "job_is_remote": True,
    "job_city": "Dallas",
    "job_state": "TX",
    "job_description": "Own Exchange Online and hybrid Exchange. Manage Azure AD (Entra) and O365 with PowerShell.",
    "job_apply_link": "https://www.linkedin.com/jobs/view/123",
    "apply_options": [
        {"publisher": "LinkedIn", "apply_link": "https://www.linkedin.com/jobs/view/123", "is_direct": False},
        {"publisher": "Northwind Careers", "apply_link": "https://boards.greenhouse.io/northwind/jobs/9", "is_direct": True},
    ],
    "job_min_salary": 50,
    "job_max_salary": 60,
    "job_salary_period": "HOUR",
}

JOBSPY_RECORD = {
    "site": "linkedin",
    "title": "Microsoft 365 Engineer",
    "company": "Crestline Systems",
    "location": "Boulder, CO, US",
    "is_remote": False,
    "description": "Support M365, Intune and Active Directory on Windows Server.",
    "job_url": "https://www.linkedin.com/jobs/view/456",
    "job_url_direct": NAN,
    "min_amount": 100000.0,
    "max_amount": 120000.0,
    "interval": "yearly",
    "job_level": "mid-senior level",
    "skills": NAN,
}


def _config(**overrides):
    config = SearchConfig(
        location="Denver, CO",
        radius_miles=45,
        queries=[SearchQuery("Exchange Engineer", remote=True), SearchQuery("Systems Engineer", remote=False)],
        jsearch={"monthly_request_budget": 100},
        jobspy={"pause_seconds": 3},
    )
    for key, value in overrides.items():
        setattr(config, key, value)
    return config


class FakeFrame:
    def __init__(self, records, errors=None):
        self.records = records
        self.attrs = {"errors": errors or {}}

    def to_dict(self, orient):
        assert orient == "records"
        return self.records


class SkillExtractionTests(unittest.TestCase):
    def test_m365_aliases_map_to_profile_skill_names(self):
        skills = extract_skills("Manage O365 tenants, Azure AD, and on-prem AD DS with PowerShell")
        for expected in ("microsoft 365", "entra id", "active directory", "powershell"):
            self.assertIn(expected, skills)

    def test_declared_skills_are_kept(self):
        self.assertIn("exchange", extract_skills("", ["Exchange"]))

    def test_no_partial_word_matches(self):
        self.assertNotIn("sql", extract_skills("We use mysqldump nightly"))


class ScoringRegressionTests(unittest.TestCase):
    def test_hyphenated_skill_matches_profile(self):
        profile = build_default_profile()
        job = JobPosting(title="Systems Engineer", company="X", location="Remote", remote=True, skills=["hyper-v"])
        self.assertGreater(score_job(job, profile).breakdown["preferred"], 0)

    def test_city_state_location_matches_preference(self):
        profile = build_default_profile()
        job = JobPosting(title="Systems Engineer", company="X", location="Boulder, CO")
        self.assertEqual(score_job(job, profile).breakdown["location"], 10)

    def test_source_directory_keeps_skills_and_url(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            payload = {"jobs": [{
                "title": "Senior Exchange Engineer",
                "company": "Northwind Health",
                "location": "Remote",
                "skills": ["exchange", "microsoft 365"],
                "description": "Entra ID and PowerShell.",
                "url": "https://example.com/jobs/1",
            }]}
            Path(temp_dir, "greenhouse.json").write_text(json.dumps(payload), encoding="utf-8")
            job = JobIngestionOrchestrator().scrape_json_sources_from_directory(temp_dir).jobs[0]
        self.assertEqual(job["url"], "https://example.com/jobs/1")
        self.assertEqual(job["company"], "Northwind Health")
        for skill in ("exchange", "microsoft 365", "entra id", "powershell"):
            self.assertIn(skill, job["skills"])


class AreaFilterTests(unittest.TestCase):
    # Home is ZIP 80202 (downtown Denver). Straight-line miles from Census data noted per row.
    JOBS = [
        {"title": "Exchange Engineer", "company": "remote", "location": "Remote", "remote": True},
        {"title": "Exchange Engineer", "company": "denver", "location": "Denver, CO, US"},               # 6.2
        {"title": "Exchange Engineer", "company": "denver-metro", "location": "Denver Metropolitan Area"},  # ambiguous name -> nearest Denver
        {"title": "Exchange Engineer", "company": "castle-rock", "location": "Castle Rock, Colorado"},    # 27.1
        {"title": "Exchange Engineer", "company": "bennett", "location": "Bennett, CO, USA"},            # 30.2
        {"title": "Exchange Engineer", "company": "unknown-co-town", "location": "Nowheresville, CO"},
        {"title": "Exchange Engineer", "company": "country-only", "location": "United States"},
        {"title": "Exchange Engineer", "company": "greeley", "location": "Greeley, CO"},                 # 47.5
        {"title": "Exchange Engineer", "company": "colorado-springs", "location": "Greater Colorado Springs Area"},  # 62.4
        {"title": "Exchange Engineer", "company": "aurora-il", "location": "Aurora, IL"},                # same name, other state
        {"title": "Exchange Engineer", "company": "new-york", "location": "New York, NY, USA"},
        {"title": "Exchange Engineer", "company": "irving", "location": "Irving, TX (hybrid)"},
    ]

    def _profile(self, radius=40):
        profile = build_default_profile()
        profile.home_coordinates = zip_coordinates("80202")
        profile.radius_miles = radius
        profile.min_core_skills = 0  # these fixtures carry no skills; test distance only
        return profile

    def _companies(self, profile):
        return sorted(item.job.company for item in rank_jobs(self.JOBS, profile))

    def test_radius_keeps_towns_within_40_miles(self):
        self.assertEqual(
            self._companies(self._profile(40)),
            sorted(["remote", "denver", "denver-metro", "castle-rock", "bennett", "unknown-co-town", "country-only"]),
        )

    def test_radius_applies_in_every_direction(self):
        self.assertIn("castle-rock", self._companies(self._profile(radius=30)))
        self.assertNotIn("bennett", self._companies(self._profile(radius=30)))
        self.assertIn("greeley", self._companies(self._profile(radius=50)))
        self.assertNotIn("colorado-springs", self._companies(self._profile(radius=60)))
        self.assertIn("colorado-springs", self._companies(self._profile(radius=70)))
        self.assertNotIn("aurora-il", self._companies(self._profile(radius=100)))

    def test_remote_only_hides_local_jobs(self):
        profile = self._profile()
        profile.preferred_locations = ["remote"]
        profile.home_coordinates = None
        self.assertEqual(self._companies(profile), ["country-only", "remote"])

    def test_filter_is_off_unless_profile_opts_in(self):
        profile = UserProfile(preferred_locations=["remote"])
        self.assertEqual(len(rank_jobs(self.JOBS, profile)), len(self.JOBS))

    def test_in_area_reason_reports_distance(self):
        job = JobPosting(title="Exchange Engineer", company="G", location="Bennett, CO")
        result = score_job(job, self._profile())
        self.assertEqual(location_status(job, self._profile()), "in_area")
        self.assertEqual(result.breakdown["location"], 10)
        self.assertTrue(any("30.2 mi" in reason for reason in result.reasons))


class GeoLookupTests(unittest.TestCase):
    def test_zip_and_board_location_formats_resolve(self):
        self.assertIsNotNone(zip_coordinates("80202"))
        self.assertIsNone(zip_coordinates("00000"))
        self.assertIsNone(zip_coordinates("8020"))
        for text, label in [
            ("Greater Colorado Springs Area", "Colorado Springs, CO"),
            ("Irving, TX (hybrid)", "Irving, TX"),
            ("Boulder, Colorado", "Boulder, CO"),
            ("Aurora, IL", "Aurora, IL"),
        ]:
            self.assertEqual(resolve_place(text)[0], label, text)
        # A name several states share resolves only with a home to measure from.
        self.assertIsNone(resolve_place("Denver Metropolitan Area"))
        self.assertEqual(resolve_place("Denver Metropolitan Area", zip_coordinates("80202"))[0], "Denver, CO")
        self.assertIsNone(resolve_place("United States"))


class RoleFamilyTests(unittest.TestCase):
    def test_systems_family_includes_related_titles(self):
        for title in ("Sr. Systems Engineer II", "Systems Engineer (Exchange, Hybrid M365)", "System Administrator",
                      "Infrastructure Engineer", "Messaging Engineer", "Windows Server Engineer"):
            self.assertTrue(matches_role_family(title, "systems"), title)

    def test_systems_family_excludes_unrelated_titles(self):
        for title in ("Area Manager II", "EHS Specialist", "Data Center Facilities Technician, Electrical", "Ecosystems Engineer"):
            self.assertFalse(matches_role_family(title, "systems"), title)

    def test_all_keeps_everything(self):
        self.assertTrue(matches_role_family("Area Manager", "all"))


class JSearchTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.ledger = QuotaLedger(Path(self.temp_dir.name) / "usage.json", monthly_budget=100)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_record_maps_to_posting(self):
        job = jsearch_record_to_posting(JSEARCH_RECORD)
        self.assertEqual(job.source, "linkedin")
        self.assertEqual(job.via, "jsearch")
        self.assertEqual(job.location, "Remote")
        self.assertTrue(job.remote)
        self.assertEqual(job.salary, 114400)
        self.assertEqual(job.seniority, "senior")
        self.assertEqual(job.url, "https://boards.greenhouse.io/northwind/jobs/9")
        for skill in ("exchange", "exchange online", "hybrid exchange", "entra id", "microsoft 365", "powershell"):
            self.assertIn(skill, job.skills)

    def test_queries_use_location_and_remote_flag(self):
        calls = []

        def fake_get(url, headers):
            calls.append((url, headers))
            return {"data": [JSEARCH_RECORD]}

        source = JSearchSource(_config().queries, _config(), api_key="k", ledger=self.ledger, http_get=fake_get)
        jobs = source.fetch_jobs()
        self.assertEqual(len(jobs), 2)
        self.assertIn("work_from_home=true", calls[0][0])
        self.assertIn("Systems+Engineer+in+Denver", calls[1][0])
        self.assertIn("radius=72", calls[1][0])
        self.assertNotIn("radius", calls[0][0])
        self.assertEqual(calls[0][1]["X-RapidAPI-Key"], "k")
        self.assertEqual(self.ledger.used(), 2)

    def test_missing_key_skips_without_calling(self):
        os.environ.pop("JSEARCH_API_KEY", None)
        os.environ.pop("RAPIDAPI_KEY", None)
        source = JSearchSource(_config().queries, _config(), ledger=self.ledger, http_get=lambda *_: self.fail("called"))
        self.assertEqual(source.fetch_jobs(), [])
        self.assertIn("JSEARCH_API_KEY", source.warnings[0])

    def test_budget_stops_requests(self):
        ledger = QuotaLedger(Path(self.temp_dir.name) / "tight.json", monthly_budget=1)
        source = JSearchSource(_config().queries, _config(), api_key="k", ledger=ledger, http_get=lambda *_: {"data": []})
        source.fetch_jobs()
        self.assertEqual(ledger.used(), 1)
        self.assertIn("budget", source.warnings[0])

    def test_rate_limit_stops_remaining_queries(self):
        calls = []

        def limited(url, headers):
            calls.append(url)
            raise urllib.error.HTTPError(url, 429, "Too Many Requests", None, None)

        source = JSearchSource(_config().queries, _config(), api_key="k", ledger=self.ledger, http_get=limited)
        source.fetch_jobs()
        self.assertEqual(len(calls), 1)
        self.assertIn("429", source.warnings[0])


class JobSpyTests(unittest.TestCase):
    def test_record_maps_to_posting_and_handles_nan(self):
        job = jobspy_record_to_posting(JOBSPY_RECORD)
        self.assertEqual(job.source, "linkedin")
        self.assertEqual(job.via, "jobspy")
        self.assertEqual(job.url, "https://www.linkedin.com/jobs/view/456")
        self.assertEqual(job.salary, 110000)
        self.assertEqual(job.seniority, "senior")
        for skill in ("microsoft 365", "intune", "active directory", "windows server"):
            self.assertIn(skill, job.skills)

    def test_queries_are_paced_and_never_pass_credentials(self):
        calls, sleeps = [], []

        def fake_scrape(**kwargs):
            calls.append(kwargs)
            return FakeFrame([JOBSPY_RECORD], errors={"indeed": "blocked"} if len(calls) == 2 else None)

        source = JobSpySource(_config().queries, _config(), scrape=fake_scrape, sleep=sleeps.append)
        jobs = source.fetch_jobs()
        self.assertEqual(len(jobs), 2)
        self.assertEqual(sleeps, [3.0])
        self.assertTrue(calls[0]["is_remote"])
        self.assertEqual(calls[1]["location"], "Denver, CO")
        self.assertEqual(calls[1]["distance"], 45)
        for kwargs in calls:
            self.assertFalse({"username", "password", "cookies", "credentials"} & set(kwargs))
        self.assertIn("blocked", source.warnings[0])

    def test_one_failing_query_does_not_abort(self):
        def flaky(**kwargs):
            if kwargs["search_term"] == "Exchange Engineer":
                raise RuntimeError("429")
            return FakeFrame([JOBSPY_RECORD])

        source = JobSpySource(_config().queries, _config(), scrape=flaky, sleep=lambda _: None)
        self.assertEqual(len(source.fetch_jobs()), 1)


class MergeAndOrchestrationTests(unittest.TestCase):
    def test_same_opening_across_channels_is_merged(self):
        a = jsearch_record_to_posting(JSEARCH_RECORD).to_record()
        b = dict(a, via="jobspy", source="indeed", description="short", salary=None, skills=["okta"])
        b["company"] = "Northwind Health, Inc."
        merged = merge_duplicate_postings([a, b])
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["via"], "jobspy+jsearch")
        self.assertEqual(merged[0]["also_seen_on"], ["indeed"])
        self.assertEqual(merged[0]["salary"], 114400)
        self.assertIn("okta", merged[0]["skills"])

    def test_fetch_live_jobs_writes_snapshot(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            config = _config()
            ledger = QuotaLedger(Path(temp_dir) / "usage.json", 100)
            jsearch = JSearchSource(config.queries[:1], config, api_key="k", ledger=ledger, http_get=lambda *_: {"data": [JSEARCH_RECORD]})
            jobspy = JobSpySource(config.queries[:1], config, scrape=lambda **_: FakeFrame([JOBSPY_RECORD]), sleep=lambda _: None)
            result = fetch_live_jobs(config, jsearch=jsearch, jobspy=jobspy, snapshot_dir=Path(temp_dir))
            saved = json.loads(result.snapshot_path.read_text(encoding="utf-8"))
        self.assertEqual(len(result.jobs), 2)
        self.assertEqual(len(saved["jobs"]), 2)

    def test_annual_salary_conversion(self):
        self.assertEqual(annual_salary(9000, None, "MONTH"), 108000)
        self.assertIsNone(annual_salary(NAN, None, "YEAR"))


if __name__ == "__main__":
    unittest.main()


class SkillFirstRankingTests(unittest.TestCase):
    CORE = "Exchange, Microsoft 365, Entra ID, PowerShell and Active Directory on Windows Server"

    def _job(self, title, salary=None, description=CORE, location="Remote"):
        return {"title": title, "company": title, "location": location, "remote": location == "Remote",
                "salary": salary, "description": description, "skills": extract_skills(description)}

    def test_skills_not_title_decide_visibility(self):
        jobs = [
            self._job("IT Administrator", 110000),
            self._job("Infrastructure Analyst", 120000),
            self._job("Systems Engineer", 120000, description="Kubernetes and Terraform"),
        ]
        shown = [item.job.title for item in rank_jobs(jobs, build_default_profile())]
        self.assertIn("IT Administrator", shown)
        self.assertIn("Infrastructure Analyst", shown)
        self.assertNotIn("Systems Engineer", shown)

    def test_pay_floor_hides_listed_pay_below_but_keeps_unlisted(self):
        jobs = [self._job("Admin A", 95000), self._job("Admin B", None), self._job("Admin C", 100000)]
        shown = sorted(item.job.title for item in rank_jobs(jobs, build_default_profile()))
        self.assertEqual(shown, ["Admin B", "Admin C"])

    def test_pay_outweighs_title(self):
        profile = build_default_profile()
        profile.hide_below_floor = False
        ranked = rank_jobs([self._job("Exchange Engineer", 80000), self._job("Desktop Specialist", 140000)], profile)
        self.assertEqual(ranked[0].job.title, "Desktop Specialist")

    def test_unknown_town_in_far_state_is_outside(self):
        profile = build_default_profile()
        profile.home_coordinates = zip_coordinates("80202")
        profile.radius_miles = 50
        far = JobPosting(title="x", company="y", location="Bedford, MA, USA")
        near = JobPosting(title="x", company="y", location="Nowheresville, CO")
        self.assertEqual(location_status(far, profile), "outside")
        self.assertEqual(location_status(near, profile), "unclear")

    def test_regional_company_names_merge(self):
        jobs = [
            self._job("MEM Engineer", 175420, location="Denver, CO"),
            dict(self._job("MEM Engineer", 175420, location="Denver, CO, USA"), company="MEM Engineer North America"),
        ]
        self.assertEqual(len(rank_jobs(jobs, build_default_profile())), 1)
