"""Offline tests for the fake drafting adapter."""

import json
from dataclasses import replace
from unittest import TestCase
from unittest.mock import patch

from contracts import Assignment, Attachment
from deliverable import FIXTURES, draft_assignment
from planner import plan_assignment, review_draft


class DraftAssignmentTests(TestCase):
    def setUp(self):
        data = json.loads((FIXTURES / "assignment_demo.json").read_text(encoding="utf-8"))
        data["attachments"] = tuple(Attachment(**item) for item in data["attachments"])
        self.assignment = Assignment(**data)
        self.plan = plan_assignment(self.assignment)

    def test_demo_is_deterministic_without_api_keys(self):
        expected = (FIXTURES / "draft_demo.txt").read_text(encoding="utf-8")
        with patch.dict("os.environ", {}, clear=True):
            first = draft_assignment(self.assignment, self.plan, {})
            second = draft_assignment(self.assignment, self.plan, {})
        self.assertEqual(first, expected)
        self.assertEqual(second, first)
        self.assertEqual(review_draft(self.assignment, self.plan, first).status, "ready")

    def test_missing_or_blank_input_stops_before_provider(self):
        plan = replace(self.plan, missing_inputs=("student_example", "source"))
        with patch("deliverable._draft_with_fake_provider") as provider:
            with self.assertRaisesRegex(ValueError, "Missing required inputs: student_example, source"):
                draft_assignment(self.assignment, plan, {"student_example": "  "})
            provider.assert_not_called()

    def test_supplied_inputs_are_included_in_stable_order(self):
        plan = replace(self.plan, missing_inputs=("student_example",))
        inputs = {"student_example": "A synthetic example.", "source": "Class notes"}
        draft = draft_assignment(self.assignment, plan, inputs)
        self.assertIn("student_example: A synthetic example.", draft)
        self.assertIn("source: Class notes", draft)
        self.assertEqual(draft, draft_assignment(self.assignment, plan, dict(reversed(list(inputs.items())))))

    def test_review_feedback_produces_revised_text(self):
        review = review_draft(self.assignment, self.plan, "Spam filters detect unwanted emails.")
        self.assertEqual(review.status, "needs_revision")
        original = draft_assignment(self.assignment, self.plan, {})
        revised = draft_assignment(self.assignment, self.plan, {}, review.issues)
        self.assertNotEqual(revised, original)
        self.assertIn("genuine password reset email", revised)
        self.assertEqual(review_draft(self.assignment, self.plan, revised).status, "ready")

    def test_revision_and_supplied_inputs_can_be_combined(self):
        plan = replace(self.plan, missing_inputs=("student_example",))
        draft = draft_assignment(self.assignment, plan, {"student_example": "Synthetic example"},
                                 ("Include a false-positive example.",))
        self.assertIn("genuine password reset email", draft)
        self.assertIn("student_example: Synthetic example", draft)

    def test_unsupported_review_is_reported(self):
        with self.assertRaisesRegex(ValueError, "supports only the demo false-positive revision"):
            draft_assignment(self.assignment, self.plan, {}, ("Rewrite in French.",))

    def test_wrong_plan_stops_before_provider(self):
        with patch("deliverable._draft_with_fake_provider") as provider:
            with self.assertRaisesRegex(ValueError, "plan belongs to another assignment"):
                draft_assignment(self.assignment, replace(self.plan, assignment_id="other"), {})
            provider.assert_not_called()

    def test_non_fixture_mode_requires_configuration(self):
        with patch.dict("os.environ", {}, clear=True):
            with self.assertRaisesRegex(ValueError, "OPENAI_API_KEY and OPENAI_MODEL"):
                draft_assignment(self.assignment, self.plan, {}, fixture_mode=False)

    def test_other_assignment_is_not_supported(self):
        with self.assertRaisesRegex(ValueError, "supports only the demo assignment"):
            draft_assignment(replace(self.assignment, assignment_id="other"),
                             replace(self.plan, assignment_id="other"), {})
