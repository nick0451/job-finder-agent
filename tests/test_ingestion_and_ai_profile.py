import example_config  # noqa: F401  (must run before job_finder_agent reads settings)
import unittest

from job_finder_agent.ai_profile_rules import build_ai_profile_rules, build_profile_prompt
from job_finder_agent.ingestion import JobIngestionOrchestrator
from job_finder_agent.models import UserProfile


class IngestionAndAIProfileTests(unittest.TestCase):
    def test_registry_prioritizes_primary_sources(self):
        orchestrator = JobIngestionOrchestrator()
        sources = [source.name for source in orchestrator.registry.enabled_sources()]
        self.assertIn("greenhouse", sources)
        self.assertIn("lever", sources)
        self.assertIn("linkedin", sources)

    def test_ai_profile_prompt_is_constrained(self):
        rules = build_ai_profile_rules()
        prompt = build_profile_prompt(
            {"title": "Senior Software Engineer", "skills": ["python", "fastapi"], "focus_areas": ["backend", "api"]},
            {"title": "Senior Python Engineer", "skills": ["python", "fastapi", "postgres"], "description": "Build APIs in Python and cloud systems."},
        )
        self.assertIn("Do not invent credentials", prompt)
        self.assertIn("python backend engineering", prompt.lower())
        self.assertIn("Senior Python Engineer", prompt)

    def test_review_queue_flags_approval_required_sources(self):
        orchestrator = JobIngestionOrchestrator()
        queue = orchestrator.build_review_queue([
            {"title": "Senior M365 Engineer", "company": "Northwind", "location": "Remote", "source": "greenhouse"},
            {"title": "Platform Engineer", "company": "Apex", "location": "Remote", "source": "linkedin"},
        ])

        self.assertEqual(queue[0]["status"], "ready")
        self.assertTrue(queue[1]["approval_required"])
        self.assertEqual(queue[1]["status"], "pending_approval")


if __name__ == "__main__":
    unittest.main()
