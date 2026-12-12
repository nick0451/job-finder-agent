import example_config  # noqa: F401  (must run before job_finder_agent reads settings)
import os
import unittest

from job_finder_agent.gui import filter_jobs_for_display, filter_review_queue, load_decision_log, save_decision_log
from job_finder_agent.models import UserProfile
from job_finder_agent.pipeline import build_job_cards, rank_jobs, sort_job_cards


class PipelineTests(unittest.TestCase):
    def test_rank_jobs_orders_best_match_first(self):
        profile = UserProfile(
            target_roles=["Python Engineer"],
            must_have_skills=["python", "fastapi", "postgres"],
            preferred_skills=["aws"],
            preferred_locations=["remote"],
            salary_floor=180000,
            seniority="senior",
        )

        jobs = [
            {
                "title": "Marketing Manager",
                "company": "Brand Co",
                "location": "New York, NY",
                "remote": False,
                "salary": 120000,
                "seniority": "mid",
                "skills": ["marketing", "seo", "copywriting"],
                "description": "Lead brand messaging and campaigns.",
                "source": "lever",
            },
            {
                "title": "Senior Python Engineer",
                "company": "Acme",
                "location": "Remote",
                "remote": True,
                "salary": 210000,
                "seniority": "senior",
                "skills": ["python", "fastapi", "postgres", "aws"],
                "description": "Build Python APIs and platform services.",
                "source": "greenhouse",
            },
        ]

        ranked = rank_jobs(jobs, profile)
        self.assertGreater(ranked[0].score, ranked[1].score)
        self.assertEqual(ranked[0].job.title, "Senior Python Engineer")

    def test_job_cards_generate_fit_summary_and_support_sort_by_pay(self):
        profile = UserProfile(
            target_roles=["Python Engineer"],
            must_have_skills=["python", "fastapi"],
            preferred_skills=["aws"],
            preferred_locations=["remote"],
            salary_floor=180000,
            seniority="senior",
        )

        jobs = [
            {
                "title": "Senior Python Engineer",
                "company": "Acme",
                "location": "Remote",
                "remote": True,
                "salary": 210000,
                "seniority": "senior",
                "skills": ["python", "fastapi", "aws"],
                "description": "Build Python APIs and platform services.",
                "source": "greenhouse",
            },
            {
                "title": "Senior Systems Engineer",
                "company": "Beta",
                "location": "Remote",
                "remote": True,
                "salary": 150000,
                "seniority": "senior",
                "skills": ["exchange", "microsoft 365", "entra id"],
                "description": "Manage Microsoft 365 and identity migrations.",
                "source": "lever",
            },
        ]

        ranked = rank_jobs(jobs, profile)
        cards = build_job_cards(ranked)
        self.assertEqual(cards[0].title, "Senior Python Engineer")
        self.assertIn("fit", cards[0].fit_summary.lower())
        self.assertIn("Senior Python Engineer", cards[0].detail_panel["title"])

        sorted_cards = sort_job_cards(cards, sort_by="pay")
        self.assertEqual(sorted_cards[0].salary, 210000)
        self.assertEqual(sorted_cards[1].salary, 150000)

    def test_soft_filters_keep_unknown_salary_and_local_jobs(self):
        jobs = [
            {"title": "Senior Exchange Engineer", "company": "Acme", "location": "Remote", "remote": True, "salary": None, "source": "greenhouse"},
            {"title": "Systems Engineer", "company": "Beta", "location": "Boulder, CO", "remote": False, "salary": 95000, "source": "lever"},
            {"title": "Cloud Engineer", "company": "Gamma", "location": "Denver, CO", "remote": False, "salary": 110000, "source": "linkedin"},
        ]

        filtered = filter_jobs_for_display(jobs, min_pay=105000, remote_only=False)
        self.assertEqual(len(filtered), 3)

        remote_only_filtered = filter_jobs_for_display(jobs, min_pay=105000, remote_only=True)
        self.assertEqual(len(remote_only_filtered), 1)
        self.assertEqual(remote_only_filtered[0]["title"], "Senior Exchange Engineer")

    def test_review_queue_supports_approved_only_and_rejected_state(self):
        queue = [
            {"title": "Senior Exchange Engineer", "company": "Acme", "location": "Remote", "source": "greenhouse", "status": "ready"},
            {"title": "Identity Engineer", "company": "Beta", "location": "Remote", "source": "linkedin", "status": "pending_approval"},
            {"title": "Systems Engineer", "company": "Gamma", "location": "Remote", "source": "greenhouse", "status": "approved"},
            {"title": "Cloud Engineer", "company": "Delta", "location": "Remote", "source": "greenhouse", "status": "rejected"},
        ]

        approved_only = filter_review_queue(queue, view="approved")
        self.assertEqual(len(approved_only), 1)
        self.assertEqual(approved_only[0]["title"], "Systems Engineer")

        rejected_only = filter_review_queue(queue, view="rejected")
        self.assertEqual(len(rejected_only), 1)
        self.assertEqual(rejected_only[0]["title"], "Cloud Engineer")

    def test_decision_log_persists_approved_and_rejected_jobs(self):
        path = "test_decisions.json"
        save_decision_log(path, {"approved": ["job a"], "rejected": ["job b"]})
        loaded = load_decision_log(path)
        self.assertEqual(loaded["approved"], ["job a"])
        self.assertEqual(loaded["rejected"], ["job b"])
        if os.path.exists(path):
            os.remove(path)

    def test_review_queue_and_decision_log_support_to_apply_and_audit_history(self):
        queue = [
            {"title": "Senior Exchange Engineer", "company": "Acme", "location": "Remote", "source": "greenhouse", "status": "to_apply"},
            {"title": "Identity Engineer", "company": "Beta", "location": "Remote", "source": "linkedin", "status": "approved"},
            {"title": "Cloud Engineer", "company": "Gamma", "location": "Remote", "source": "greenhouse", "status": "rejected"},
        ]

        to_apply_only = filter_review_queue(queue, view="to_apply")
        self.assertEqual(len(to_apply_only), 1)
        self.assertEqual(to_apply_only[0]["title"], "Senior Exchange Engineer")

        path = "test_decisions.json"
        save_decision_log(
            path,
            {
                "approved": ["job a"],
                "rejected": ["job b"],
                "to_apply": ["job c"],
                "audit": [{"job": "job a", "status": "approved", "timestamp": "2026-09-23T00:00:00Z"}],
            },
        )
        loaded = load_decision_log(path)
        self.assertEqual(loaded["to_apply"], ["job c"])
        self.assertEqual(loaded["audit"][0]["status"], "approved")
        if os.path.exists(path):
            os.remove(path)

    def test_review_queue_supports_worklist_batch_review(self):
        queue = [
            {"title": "Senior Exchange Engineer", "company": "Acme", "location": "Remote", "source": "greenhouse", "status": "to_apply"},
            {"title": "Identity Engineer", "company": "Beta", "location": "Remote", "source": "linkedin", "status": "approved"},
            {"title": "Cloud Engineer", "company": "Delta", "location": "Remote", "source": "greenhouse", "status": "rejected"},
            {"title": "Systems Engineer", "company": "Gamma", "location": "Remote", "source": "greenhouse", "status": "shortlist"},
        ]

        worklist = filter_review_queue(queue, view="worklist")
        self.assertEqual(len(worklist), 2)
        self.assertEqual({item["title"] for item in worklist}, {"Senior Exchange Engineer", "Systems Engineer"})

    def test_decision_log_persists_shortlist_jobs(self):
        path = "test_decisions.json"
        save_decision_log(path, {"approved": ["job a"], "rejected": ["job b"], "shortlist": ["job c"]})
        loaded = load_decision_log(path)
        self.assertEqual(loaded["shortlist"], ["job c"])
        if os.path.exists(path):
            os.remove(path)


if __name__ == "__main__":
    unittest.main()
