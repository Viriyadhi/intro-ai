from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from main import FIXTURE, run_demo
from monitor import discover_assignments
from planner import plan_assignment, review_draft


class StarterDemoTests(TestCase):
    def test_fixture_produces_pdf_and_simulated_receipt(self):
        with TemporaryDirectory() as tmp:
            receipt = run_demo(Path(tmp))

            self.assertEqual(receipt.assignment_id, "demo-001")
            self.assertEqual(receipt.status, "simulated")
            self.assertEqual(receipt.artifact_path, Path(tmp) / "demo-001.pdf")
            self.assertTrue(receipt.artifact_path.read_bytes().startswith(b"%PDF-"))

    def test_fake_review_reports_a_missing_false_positive_example(self):
        assignment, = discover_assignments(fixture_path=FIXTURE)
        plan = plan_assignment(assignment)

        review = review_draft(assignment, plan, "Spam filters detect unwanted emails.")

        self.assertEqual(review.status, "needs_revision")
        self.assertTrue(review.issues)
