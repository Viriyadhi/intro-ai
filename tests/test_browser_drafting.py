"""Offline tests of the operator-driven browser handoff."""
import json
from dataclasses import replace
from unittest import TestCase
from unittest.mock import patch

from contracts import Assignment, Attachment
from deliverable import FIXTURES, draft_assignment, draft_assignment_in_browser
from planner import plan_assignment


class BrowserDraftingTests(TestCase):
    def setUp(self):
        data = json.loads((FIXTURES / "assignment_demo.json").read_text(encoding="utf-8"))
        data["attachments"] = (Attachment("private.pdf", "/Users/test/private.pdf", "raw private text"),)
        self.assignment = Assignment(**data)
        self.plan = plan_assignment(self.assignment)

    def test_multiline_reply_and_prompt_without_key(self):
        with patch.dict("os.environ", {}, clear=True), \
                patch("deliverable.webbrowser.open", return_value=True) as opener, \
                patch("builtins.input", side_effect=["First paragraph.", "", "Second paragraph.", "END_DRAFT"]), \
                patch("builtins.print") as display:
            draft = draft_assignment_in_browser(self.assignment, self.plan,
                {"source": "Approved excerpt"}, ("Add a false positive.",))
        self.assertEqual(draft, "First paragraph.\n\nSecond paragraph.")
        opener.assert_called_once_with("https://chatgpt.com/")
        prompt = display.call_args_list[1].args[0]
        for text in (self.assignment.description, *self.plan.requirements, "Approved excerpt", "Add a false positive."):
            self.assertIn(text, prompt)
        for text in (self.assignment.url, "private.pdf", "raw private text", self.assignment.assignment_id):
            self.assertNotIn(text, prompt)

    def test_missing_input_and_wrong_plan_stop_before_display_or_browser(self):
        for plan in (replace(self.plan, missing_inputs=("experience",)), replace(self.plan, assignment_id="wrong")):
            with patch("deliverable.webbrowser.open") as opener, patch("builtins.print") as display:
                with self.assertRaises(ValueError):
                    draft_assignment_in_browser(self.assignment, plan, {"experience": " "})
                opener.assert_not_called()
                display.assert_not_called()

    def test_private_input_rejected_before_display(self):
        with patch("deliverable.webbrowser.open") as opener, patch("builtins.print") as display:
            with self.assertRaisesRegex(ValueError, "potentially private"):
                draft_assignment_in_browser(self.assignment, self.plan, {"source": "/Users/test/private.pdf"})
            opener.assert_not_called()
            display.assert_not_called()

    def test_browser_failure_does_not_read_input(self):
        with patch("deliverable.webbrowser.open", return_value=False), patch("builtins.print"), patch("builtins.input") as read:
            with self.assertRaisesRegex(RuntimeError, "Could not open"):
                draft_assignment_in_browser(self.assignment, self.plan, {})
            read.assert_not_called()

    def test_empty_and_cancelled_reply_rejected(self):
        for replies, error in (([" ", "END_DRAFT"], ValueError), (["partial", EOFError()], RuntimeError)):
            with patch("deliverable.webbrowser.open", return_value=True), patch("builtins.print"), patch("builtins.input", side_effect=replies):
                with self.assertRaises(error):
                    draft_assignment_in_browser(self.assignment, self.plan, {})

    def test_fixture_does_not_open_browser(self):
        with patch("deliverable.webbrowser.open") as opener:
            draft_assignment(self.assignment, self.plan, {})
        opener.assert_not_called()
