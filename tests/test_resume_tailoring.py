import example_config  # noqa: F401  (must run before job_finder_agent reads settings)
import os
import tempfile
import unittest
import zipfile

from job_finder_agent.resume_tailoring import (
    build_applicant_profile,
    build_conversation_profile,
    build_resume_profile,
    tailor_resume_to_job,
)


class ResumeTailoringTests(unittest.TestCase):
    def test_profile_extracts_keySignals_from_resume(self):
        xml = '''
        <w:p><w:r><w:t>Jordan Example</w:t></w:r></w:p>
        <w:p><w:r><w:t>Senior Software Engineer</w:t></w:r></w:p>
        <w:p><w:r><w:t>Python | FastAPI | PostgreSQL | AWS | Docker</w:t></w:r></w:p>
        <w:p><w:r><w:t>Built APIs and platform products for fintech and SaaS startups.</w:t></w:r></w:p>
        '''

        with tempfile.NamedTemporaryFile(suffix=".docx", delete=False) as handle:
            path = handle.name

        try:
            with zipfile.ZipFile(path, "w") as zf:
                zf.writestr("[Content_Types].xml", "<Types></Types>")
                zf.writestr("word/document.xml", f"<w:document xmlns:w='http://schemas.openxmlformats.org/wordprocessingml/2006/main'>{xml}</w:document>")

            profile = build_resume_profile(path)
            self.assertIn("python", profile.skills)
            self.assertIn("fastapi", profile.skills)
            self.assertIn("senior software engineer", profile.title.lower())
            self.assertGreater(len(profile.experience_summary), 0)
        finally:
            os.remove(path)

    def test_tailor_resume_to_job_highlights_relevant_strengths(self):
        profile = {
            "title": "Senior Software Engineer",
            "skills": ["python", "fastapi", "postgres", "aws", "docker"],
            "experience_summary": "Built distributed backend systems for SaaS and fintech products.",
            "focus_areas": ["backend", "api", "cloud"],
        }

        tailored = tailor_resume_to_job(
            profile,
            {
                "title": "Senior Python Engineer",
                "skills": ["python", "fastapi", "postgres", "aws"],
                "description": "Need strong Python backend engineer with API and cloud experience.",
            },
            approved_by_user=True,
        )

        self.assertIn("python", tailored["highlighted_skills"])
        self.assertIn("fastapi", tailored["highlighted_skills"])
        self.assertIn("Backend", tailored["summary"])

    def test_build_conversation_profile_collects_preferences_and_requires_approval(self):
        profile = build_conversation_profile(
            "I am targeting remote hybrid M365 and identity roles. I want $110k and am open to Boulder, CO or remote.",
            resume_profile={
                "title": "Senior Systems Engineer",
                "skills": ["exchange", "microsoft 365", "entra id", "identity", "windows server"],
                "focus_areas": ["identity", "systems", "virtualization"],
            },
        )

        self.assertIn("remote", profile["preferred_locations"])
        self.assertEqual(110000, profile["salary_floor"])
        self.assertIn("systems engineer", " ".join(profile["target_roles"]).lower())
        self.assertTrue(profile["approval_required"])

    def test_tailor_resume_to_job_requires_explicit_human_approval(self):
        profile = {
            "title": "Senior Systems Engineer",
            "skills": ["exchange", "microsoft 365", "active directory", "powershell"],
            "experience_summary": "Hybrid Exchange and identity modernization work.",
            "focus_areas": ["identity", "systems"],
        }

        result = tailor_resume_to_job(
            profile,
            {
                "title": "Senior Exchange Engineer",
                "skills": ["exchange", "microsoft 365", "identity", "powershell"],
                "description": "Drive Exchange and Entra ID migration work across hybrid environments.",
            },
            approved_by_user=False,
        )

        self.assertFalse(result["approved"])
        self.assertTrue(result["approval_required"])
        self.assertTrue(result["requires_human_approval"])
        self.assertEqual(result["status"], "awaiting_human_approval")
        self.assertIn("approval", result["summary"].lower())

    def test_profile_extracts_systems_engineering_keywords_from_realistic_resume(self):
        xml = '''
        <w:p><w:r><w:t>Jordan Example</w:t></w:r></w:p>
        <w:p><w:r><w:t>Senior Systems Engineer</w:t></w:r></w:p>
        <w:p><w:r><w:t>Exchange | Entra ID | Microsoft 365 | Windows Server | Hyper-V | Proxmox | Cisco</w:t></w:r></w:p>
        <w:p><w:r><w:t>Led Exchange and Entra ID migrations across hybrid cloud and virtualization environments.</w:t></w:r></w:p>
        '''

        with tempfile.NamedTemporaryFile(suffix=".docx", delete=False) as handle:
            path = handle.name

        try:
            with zipfile.ZipFile(path, "w") as zf:
                zf.writestr("[Content_Types].xml", "<Types></Types>")
                zf.writestr("word/document.xml", f"<w:document xmlns:w='http://schemas.openxmlformats.org/wordprocessingml/2006/main'>{xml}</w:document>")

            profile = build_resume_profile(path)
            self.assertIn("systems engineer", profile.title.lower())
            self.assertIn("exchange", profile.skills)
            self.assertIn("entra id", profile.skills)
            self.assertIn("windows server", profile.skills)
            self.assertIn("virtualization", profile.focus_areas)
        finally:
            os.remove(path)

    def test_build_applicant_profile_infers_target_role_and_approval_gate(self):
        xml = '''
        <w:p><w:r><w:t>Jordan Example</w:t></w:r></w:p>
        <w:p><w:r><w:t>Senior Systems Engineer</w:t></w:r></w:p>
        <w:p><w:r><w:t>Exchange | Entra ID | Microsoft 365 | Windows Server | Hyper-V | Proxmox</w:t></w:r></w:p>
        <w:p><w:r><w:t>Focused on identity, hybrid cloud, and secure platform modernization.</w:t></w:r></w:p>
        '''

        with tempfile.NamedTemporaryFile(suffix=".docx", delete=False) as handle:
            path = handle.name

        try:
            with zipfile.ZipFile(path, "w") as zf:
                zf.writestr("[Content_Types].xml", "<Types></Types>")
                zf.writestr("word/document.xml", f"<w:document xmlns:w='http://schemas.openxmlformats.org/wordprocessingml/2006/main'>{xml}</w:document>")

            profile = build_applicant_profile(
                path,
                conversation_notes="I want senior identity and hybrid cloud roles, ideally remote or Colorado; salary floor around $170k.",
            )
            self.assertIn("systems engineer", " ".join(profile["target_roles"]).lower())
            self.assertIn("exchange", profile["must_have_skills"])
            self.assertIn("remote", [loc.lower() for loc in profile["preferred_locations"]])
            self.assertTrue(profile["approval_required"])
            self.assertEqual(profile["seniority"], "senior")
        finally:
            os.remove(path)


if __name__ == "__main__":
    unittest.main()
