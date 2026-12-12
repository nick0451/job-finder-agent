import example_config  # noqa: F401  (must run before job_finder_agent reads settings)
import unittest

from job_finder_agent.models import JobPosting, UserProfile
from job_finder_agent.scoring import score_job


class ScoringTests(unittest.TestCase):
    def test_strong_match_scores_high(self):
        profile = UserProfile(
            target_roles=["Python Engineer", "Backend Engineer"],
            must_have_skills=["python", "fastapi", "postgres"],
            preferred_skills=["aws", "docker", "kubernetes"],
            preferred_locations=["remote", "usa"],
            salary_floor=180000,
            seniority="senior",
        )

        job = JobPosting(
            title="Senior Python Engineer",
            company="Acme Labs",
            location="Remote",
            remote=True,
            salary=210000,
            seniority="senior",
            skills=["python", "fastapi", "postgres", "aws", "docker"],
            description="Build backend services in Python and cloud-native systems.",
            source="greenhouse",
        )

        result = score_job(job, profile)

        self.assertGreater(result.score, 80)
        self.assertIn("python", result.reasons[0].lower())

    def test_weak_match_scores_low(self):
        profile = UserProfile(
            target_roles=["Python Engineer"],
            must_have_skills=["python", "fastapi", "postgres"],
            preferred_skills=["aws"],
            preferred_locations=["remote"],
            salary_floor=180000,
            seniority="senior",
        )

        job = JobPosting(
            title="Marketing Manager",
            company="Brand Co",
            location="New York, NY",
            remote=False,
            salary=120000,
            seniority="mid",
            skills=["marketing", "seo", "copywriting"],
            description="Own campaigns and brand strategy.",
            source="lever",
        )

        result = score_job(job, profile)

        self.assertLess(result.score, 40)
        self.assertGreater(len(result.reasons), 0)


if __name__ == "__main__":
    unittest.main()
