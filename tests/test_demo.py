from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from main import CHATGPT_URL, FIXTURE, run_demo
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


    @patch("main.webbrowser.open", return_value=False)
    def test_handoff_captures_multiline_draft_and_offers_a_revision(self, open_browser):
        draft = (FIXTURE.parent / "draft_demo.txt").read_text(encoding="utf-8")
        responses = ["Spam filters detect unwanted emails.", ".done", *draft.splitlines(), ".done"]
        output = StringIO()
        with TemporaryDirectory() as tmp:
            with patch("builtins.input", side_effect=responses), redirect_stdout(output):
                receipt = run_demo(Path(tmp), chatgpt_handoff=True)
            self.assertEqual(receipt.status, "simulated")
            self.assertTrue(receipt.artifact_path.read_bytes().startswith(b"%PDF-"))

        self.assertEqual(open_browser.call_count, 2)
        open_browser.assert_called_with(CHATGPT_URL, new=2)
        transcript = output.getvalue()
        self.assertIn("Write in English", transcript)
        self.assertIn("Open https://chatgpt.com/ manually", transcript)
        self.assertIn("Review feedback:\n- Include a false-positive example.", transcript)
        self.assertIn("Previous draft:\nSpam filters detect unwanted emails.", transcript)

    @patch("main.webbrowser.open", return_value=True)
    def test_handoff_stops_when_review_rejects_both_drafts(self, open_browser):
        responses = ["First draft", ".done", "Second draft", ".done"]
        with TemporaryDirectory() as tmp:
            with patch("builtins.input", side_effect=responses), redirect_stdout(StringIO()):
                with self.assertRaisesRegex(ValueError, "Review status needs_revision"):
                    run_demo(Path(tmp), chatgpt_handoff=True)
            self.assertEqual(list(Path(tmp).iterdir()), [])

        self.assertEqual(open_browser.call_count, 2)

    @patch("main.webbrowser.open", return_value=True)
    def test_handoff_rejects_an_empty_paste(self, open_browser):
        with TemporaryDirectory() as tmp:
            with patch("builtins.input", return_value=".done"), redirect_stdout(StringIO()):
                with self.assertRaisesRegex(ValueError, "No draft text was pasted"):
                    run_demo(Path(tmp), chatgpt_handoff=True)
            self.assertEqual(list(Path(tmp).iterdir()), [])
        open_browser.assert_called_once_with(CHATGPT_URL, new=2)
