import example_config  # noqa: F401  (must run before job_finder_agent reads settings)
import json
import os
import tempfile
import unittest

from job_finder_agent.ingestion import JobIngestionOrchestrator
from job_finder_agent.sources import GreenhouseAdapter, LeverAdapter, deduplicate_jobs


class SourceAdapterTests(unittest.TestCase):
    def test_greenhouse_payload_is_normalized(self):
        payload = {
            "jobs": [
                {
                    "title": "Senior Python Engineer",
                    "location": "Remote",
                    "salary": "$200,000",
                    "description": "We build Python APIs with FastAPI, PostgreSQL, and AWS.",
                    "url": "https://example.com/jobs/green-1",
                    "departments": [{"name": "Engineering"}],
                    "metadata": [{"name": "seniority", "value": "senior"}],
                }
            ]
        }

        jobs = GreenhouseAdapter(payload).fetch_jobs()

        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0].company, "Engineering")
        self.assertEqual(jobs[0].title, "Senior Python Engineer")
        self.assertTrue(jobs[0].remote)
        self.assertEqual(jobs[0].source, "greenhouse")
        self.assertIn("python", [skill.lower() for skill in jobs[0].skills])

    def test_lever_payload_is_normalized(self):
        payload = {
            "data": [
                {
                    "text": "Backend Engineer",
                    "categories": {
                        "location": ["New York, NY"],
                        "team": ["Platform"],
                    },
                    "description": "Work with Go, PostgreSQL, and Kubernetes.",
                    "hostedUrl": "https://example.com/jobs/lever-1",
                    "commitment": "Full-time",
                }
            ]
        }

        jobs = LeverAdapter(payload).fetch_jobs()

        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0].company, "Platform")
        self.assertFalse(jobs[0].remote)
        self.assertEqual(jobs[0].source, "lever")
        self.assertIn("kubernetes", [skill.lower() for skill in jobs[0].skills])

    def test_jobs_are_deduplicated(self):
        jobs = [
            {
                "title": "Senior Python Engineer",
                "company": "Acme",
                "location": "Remote",
                "remote": True,
                "description": "Build Python APIs and use FastAPI.",
                "source": "greenhouse",
            },
            {
                "title": "Senior Python Engineer",
                "company": "Acme",
                "location": "Remote",
                "remote": True,
                "description": "Build Python APIs and use FastAPI.",
                "source": "lever",
            },
        ]

        deduped = deduplicate_jobs(jobs)
        self.assertEqual(len(deduped), 1)

    def test_external_url_is_preserved_for_job_review(self):
        payload = {
            "jobs": [{
                "title": "Senior Exchange Engineer",
                "company": "Northwind Health",
                "location": "Remote",
                "remote": True,
                "salary": 115000,
                "seniority": "senior",
                "skills": ["exchange", "microsoft 365", "identity"],
                "description": "Drive Exchange migration and Entra ID modernization.",
                "source": "greenhouse",
                "url": "https://example.com/jobs/exchange-engineer",
            }]
        }

        jobs = GreenhouseAdapter(payload).fetch_jobs()
        self.assertEqual(jobs[0].url, "https://example.com/jobs/exchange-engineer")

    def test_json_feed_can_be_pulled_and_normalized(self):
        payload = [
            {
                "title": "Senior Exchange Engineer",
                "company": "Northwind Health",
                "location": "Remote",
                "remote": True,
                "salary": 115000,
                "seniority": "senior",
                "skills": ["exchange", "microsoft 365", "entra id", "identity"],
                "description": "Lead Exchange and Entra ID modernization with PowerShell and identity migration work.",
                "source": "greenhouse",
            },
            {
                "title": "Identity Engineer",
                "company": "Blue Ridge Group",
                "location": "Boulder, CO",
                "remote": False,
                "salary": 108000,
                "seniority": "senior",
                "skills": ["identity", "microsoft 365", "active directory", "powershell"],
                "description": "Support identity governance and M365 security operations.",
                "source": "lever",
            },
        ]

        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as handle:
            json.dump(payload, handle)
            path = handle.name

        try:
            result = JobIngestionOrchestrator().pull_jobs_from_file(path)
            self.assertEqual(len(result.jobs), 2)
            self.assertEqual(result.jobs[0]["source"], "greenhouse")
            self.assertIn("exchange", result.jobs[0]["skills"])
        finally:
            os.remove(path)

    def test_scrape_source_jsons_from_directory(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            greenhouse = {
                "jobs": [{
                    "title": "Senior Exchange Engineer",
                    "company": "Northwind Health",
                    "location": "Remote",
                    "remote": True,
                    "salary": 115000,
                    "seniority": "senior",
                    "skills": ["exchange", "microsoft 365", "identity"],
                    "description": "Drive Exchange migration and Entra ID modernization.",
                    "source": "greenhouse",
                }]
            }
            lever = {
                "data": [{
                    "text": "Identity Engineer",
                    "categories": {"location": ["Boulder, CO"], "team": ["Security"]},
                    "description": "Manage identity and M365 operations.",
                    "hostedUrl": "https://example.com/leads/1",
                    "commitment": "Full-time",
                }]
            }

            with open(os.path.join(temp_dir, "greenhouse.json"), "w", encoding="utf-8") as handle:
                json.dump(greenhouse, handle)
            with open(os.path.join(temp_dir, "lever.json"), "w", encoding="utf-8") as handle:
                json.dump(lever, handle)

            result = JobIngestionOrchestrator().scrape_json_sources_from_directory(temp_dir)
            self.assertGreaterEqual(len(result.jobs), 2)
            self.assertTrue(any(job["source"] == "greenhouse" for job in result.jobs))
            self.assertTrue(any(job["source"] == "lever" for job in result.jobs))


if __name__ == "__main__":
    unittest.main()
