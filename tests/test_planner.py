import json
from dataclasses import replace
from pathlib import Path
from unittest import TestCase

from contracts import Attachment, Plan, Review
from main import FIXTURE
from monitor import discover_assignments
from planner import (
    PLAN_SYSTEM_PROMPT,
    REVIEW_SYSTEM_PROMPT,
    FixtureModelClient,
    ModelOutputError,
    _plan_with_client,
    _review_with_client,
    plan_assignment,
    review_draft,
)

DRAFT = (Path(__file__).resolve().parent.parent / "fixtures" / "draft_demo.txt").read_text(
    encoding="utf-8"
)
DRAFT_WITHOUT_EXAMPLE = "Spam filters check senders, links, and message patterns to sort email."


class ScriptedClient:
    """Fake client that returns the given replies in order and records requests."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = []

    def complete(self, messages):
        self.calls.append(messages)
        return self.replies.pop(0)


def plan_reply(requirements=("Write in English",), fmt="pdf", missing=()):
    return json.dumps(
        {"requirements": list(requirements), "deliverable_format": fmt, "missing_inputs": list(missing)}
    )


class FakeClientPlannerTests(TestCase):
    def setUp(self):
        self.assignment, = discover_assignments(fixture_path=FIXTURE)

    def test_demo_assignment_yields_a_plan(self):
        plan = plan_assignment(self.assignment)

        self.assertIsInstance(plan, Plan)
        self.assertEqual(plan.assignment_id, "demo-001")
        self.assertEqual(plan.deliverable_format, "pdf")
        self.assertIn("Include a false-positive example", plan.requirements)
        self.assertEqual(plan.missing_inputs, ())

    def test_demo_draft_review_is_ready(self):
        plan = plan_assignment(self.assignment)

        review = review_draft(self.assignment, plan, DRAFT)

        self.assertIsInstance(review, Review)
        self.assertEqual(review, Review("ready"))

    def test_draft_missing_false_positive_example_needs_revision(self):
        plan = plan_assignment(self.assignment)

        review = review_draft(self.assignment, plan, DRAFT_WITHOUT_EXAMPLE)

        self.assertEqual(review.status, "needs_revision")
        self.assertEqual(review.issues, ("Include a false-positive example.",))

    def test_live_mode_is_not_wired_yet(self):
        with self.assertRaises(NotImplementedError):
            plan_assignment(self.assignment, fixture_mode=False)


class PlanningPromptTests(TestCase):
    def setUp(self):
        self.assignment, = discover_assignments(fixture_path=FIXTURE)

    def test_prompt_uses_record_deadline_description_and_readable_attachments(self):
        assignment = replace(
            self.assignment,
            attachments=(
                Attachment("rubric.docx", "/tmp/rubric.docx", "Rubric: cite one source."),
                Attachment("scan.pdf", "/tmp/scan.pdf", None),
            ),
        )
        client = ScriptedClient(plan_reply())

        _plan_with_client(assignment, client)

        system, user = client.calls[0]
        payload = json.loads(user["content"])
        self.assertEqual(system["content"], PLAN_SYSTEM_PROMPT)
        self.assertEqual(payload["lms_deadline"], "2026-12-07T13:00:00+08:00")
        self.assertEqual(payload["description"], assignment.description)
        self.assertEqual(
            payload["attachments"], [{"name": "rubric.docx", "text": "Rubric: cite one source."}]
        )

    def test_unreadable_attachment_becomes_missing_input(self):
        assignment = replace(
            self.assignment, attachments=(Attachment("instructions.pdf", "/tmp/i.pdf", "  "),)
        )

        plan = _plan_with_client(assignment, ScriptedClient(plan_reply()))

        self.assertEqual(
            plan.missing_inputs, ("readable text for the attachment instructions.pdf",)
        )

    def test_missing_student_input_reaches_review_as_needs_input(self):
        reflection = replace(
            self.assignment,
            title="Team Development reflection",
            description="Reflect on your actual participation in the team project.",
        )
        client = ScriptedClient(
            plan_reply(("Describe your own contributions",), missing=("your participation details",))
        )

        plan = _plan_with_client(reflection, client)
        review = review_draft(reflection, plan, "Any draft")

        self.assertEqual(plan.missing_inputs, ("your participation details",))
        self.assertEqual(review, Review("needs_input", ("Provide your participation details.",)))
        self.assertEqual(len(client.calls), 1)  # review did not call the model

    def test_format_is_normalised_and_fenced_or_thinking_replies_parse(self):
        reply = "<think>checking</think>\n```json\n" + plan_reply(fmt=".PDF") + "\n```"

        plan = _plan_with_client(self.assignment, ScriptedClient(reply))

        self.assertEqual(plan.deliverable_format, "pdf")

    def test_malformed_plan_replies_are_rejected(self):
        bad_replies = [
            "Sure! Here is the plan: write one page.",
            "[]",
            json.dumps({"requirements": [], "deliverable_format": "pdf"}),
            json.dumps({"requirements": "Write in English", "deliverable_format": "pdf"}),
            json.dumps({"requirements": ["Write"], "deliverable_format": 7}),
            json.dumps({"requirements": ["Write"], "missing_inputs": [None]}),
        ]
        for reply in bad_replies:
            with self.subTest(reply=reply), self.assertRaises(ModelOutputError):
                _plan_with_client(self.assignment, ScriptedClient(reply))


class ReviewValidationTests(TestCase):
    def setUp(self):
        self.assignment, = discover_assignments(fixture_path=FIXTURE)
        self.plan = plan_assignment(self.assignment)

    def test_review_prompt_carries_checklist_and_plain_text_draft(self):
        client = ScriptedClient(json.dumps({"status": "ready", "issues": []}))

        _review_with_client(self.assignment, self.plan, DRAFT, client)

        system, user = client.calls[0]
        payload = json.loads(user["content"])
        self.assertEqual(system["content"], REVIEW_SYSTEM_PROMPT)
        self.assertEqual(payload["requirements"], list(self.plan.requirements))
        self.assertEqual(payload["draft_text"], DRAFT)

    def test_empty_draft_needs_revision_without_a_model_call(self):
        review = review_draft(self.assignment, self.plan, "  \n")

        self.assertEqual(review.status, "needs_revision")

    def test_each_status_returns_a_review(self):
        for status, issues in [
            ("ready", []),
            ("needs_revision", ["Add a false-positive example."]),
            ("needs_input", ["Provide the dataset you collected."]),
        ]:
            reply = json.dumps({"status": status, "issues": issues})
            with self.subTest(status=status):
                review = _review_with_client(
                    self.assignment, self.plan, DRAFT, ScriptedClient(reply)
                )
                self.assertEqual(review, Review(status, tuple(issues)))

    def test_malformed_review_replies_are_rejected(self):
        bad_replies = [
            "",
            "Looks good to me!",
            json.dumps({"status": "approved", "issues": []}),
            json.dumps({"status": "needs_revision", "issues": []}),
            json.dumps({"status": "ready", "issues": ["Fix the title."]}),
            json.dumps({"status": "needs_input", "issues": "Add data."}),
        ]
        for reply in bad_replies:
            with self.subTest(reply=reply), self.assertRaises(ModelOutputError):
                _review_with_client(self.assignment, self.plan, DRAFT, ScriptedClient(reply))
