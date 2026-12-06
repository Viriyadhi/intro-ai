from contextlib import redirect_stdout
from dataclasses import replace
from io import StringIO
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from contracts import Attachment, Review
from main import FIXTURE, main, run_demo
from monitor import discover_assignments
from planner import FixtureModelClient, plan_assignment, review_draft


class DemoTests(TestCase):
    def test_fixture_produces_pdf_and_simulated_receipt_without_live_services(self):
        with TemporaryDirectory() as tmp, patch("deliverable.webbrowser.open") as opener, patch(
            "planner.LMStudioClient.from_env"
        ) as live_client:
            receipt = run_demo(Path(tmp))

            self.assertEqual(receipt.assignment_id, "demo-001")
            self.assertEqual(receipt.status, "simulated")
            self.assertEqual(receipt.artifact_path, Path(tmp) / "demo-001.pdf")
            pdf = receipt.artifact_path.read_bytes()
            self.assertTrue(pdf.startswith(b"%PDF-"))
            self.assertIn(b"/FontFile2", pdf)
            opener.assert_not_called()
            live_client.assert_not_called()

    def test_fake_review_reports_a_missing_false_positive_example(self):
        assignment, = discover_assignments(fixture_path=FIXTURE)
        plan = plan_assignment(assignment)

        review = review_draft(assignment, plan, "Spam filters detect unwanted emails.")

        self.assertEqual(review.status, "needs_revision")
        self.assertTrue(review.issues)

    @patch("deliverable.webbrowser.open", return_value=True)
    def test_handoff_captures_multiline_draft_and_offers_a_revision(self, opener):
        first_draft = "Spam filters detect unwanted emails."
        responses = [
            first_draft, "END_DRAFT", "A filter checks links.", "",
            "A false positive is a legitimate newsletter sent to spam.", ".done",
        ]
        output = StringIO()
        with TemporaryDirectory() as tmp:
            with patch("builtins.input", side_effect=responses), redirect_stdout(output):
                receipt = run_demo(Path(tmp), chatgpt_handoff=True)
            self.assertEqual(receipt.status, "simulated")
            self.assertTrue(receipt.artifact_path.read_bytes().startswith(b"%PDF-"))

        self.assertEqual(opener.call_count, 2)
        transcript = output.getvalue()
        self.assertIn("Write in English", transcript)
        self.assertIn('"revision_notes": [\n    "Include a false-positive example."', transcript)
        self.assertIn(f'"Previous draft": "{first_draft}"', transcript)

    @patch("deliverable.webbrowser.open", return_value=True)
    def test_handoff_stops_when_review_rejects_both_drafts(self, opener):
        responses = ["First draft", "END_DRAFT", "Second draft", "END_DRAFT"]
        with TemporaryDirectory() as tmp:
            with patch("builtins.input", side_effect=responses), redirect_stdout(StringIO()):
                with self.assertRaisesRegex(ValueError, "Review status needs_revision"):
                    run_demo(Path(tmp), chatgpt_handoff=True)
            self.assertEqual(list(Path(tmp).iterdir()), [])

        self.assertEqual(opener.call_count, 2)

    @patch("deliverable.webbrowser.open", return_value=True)
    def test_handoff_rejects_an_empty_paste(self, opener):
        with TemporaryDirectory() as tmp:
            with patch("builtins.input", return_value="END_DRAFT"), redirect_stdout(StringIO()):
                with self.assertRaisesRegex(ValueError, "Browser handoff returned an empty draft"):
                    run_demo(Path(tmp), chatgpt_handoff=True)
            self.assertEqual(list(Path(tmp).iterdir()), [])
        opener.assert_called_once_with("https://chatgpt.com/")

    def test_lm_studio_mode_uses_live_client_for_planning_and_review(self):
        client = FixtureModelClient()
        with TemporaryDirectory() as tmp, patch(
            "planner.LMStudioClient.from_env", return_value=client
        ) as from_env, patch("deliverable._draft_with_openai") as cloud_draft:
            receipt = run_demo(Path(tmp), lm_studio=True)

        self.assertEqual(receipt.status, "simulated")
        self.assertEqual(from_env.call_count, 2)
        self.assertEqual(len(client.calls), 2)
        cloud_draft.assert_not_called()

    def test_missing_plan_inputs_stop_before_opening_browser(self):
        assignment, = discover_assignments(fixture_path=FIXTURE)
        plan = replace(plan_assignment(assignment), missing_inputs=("student notes",))
        with TemporaryDirectory() as tmp, patch("main.plan_assignment", return_value=plan), patch(
            "main.draft_assignment_in_browser"
        ) as browser_draft:
            with self.assertRaisesRegex(ValueError, "Missing required inputs: student notes"):
                run_demo(Path(tmp), chatgpt_handoff=True)
            self.assertEqual(list(Path(tmp).iterdir()), [])
        browser_draft.assert_not_called()

    def test_reviewer_needs_input_pauses_without_revision_or_receipt(self):
        review = Review("needs_input", ("Provide student notes.",))
        with TemporaryDirectory() as tmp, patch(
            "main.draft_assignment_in_browser", return_value="Draft"
        ) as browser_draft, patch("main.review_draft", return_value=review):
            with self.assertRaisesRegex(ValueError, "needs_input: Provide student notes"):
                run_demo(Path(tmp), chatgpt_handoff=True)
            self.assertEqual(list(Path(tmp).iterdir()), [])
        browser_draft.assert_called_once()

    def test_overlong_draft_leaves_existing_pdf_and_never_reaches_approval(self):
        draft = "A false positive is legitimate mail marked as spam.\n\n" + (
            "Spam filters can look for suspicious links in a message. " * 15 + "\n\n"
        ) * 15
        with TemporaryDirectory() as tmp, patch(
            "main.draft_assignment_in_browser", return_value=draft
        ), patch("main.submit_assignment") as submit:
            output_dir = Path(tmp)
            existing_pdf = output_dir / "demo-001.pdf"
            existing_pdf.write_bytes(b"previous PDF")
            approve = Mock()
            with self.assertRaisesRegex(ValueError, "Maximum allowed: 1"):
                run_demo(output_dir, approve, chatgpt_handoff=True)
            approve.assert_not_called()
            self.assertEqual(existing_pdf.read_bytes(), b"previous PDF")
        submit.assert_not_called()


class IClassDemoTests(TestCase):
    def setUp(self):
        assignment, = discover_assignments(fixture_path=FIXTURE)
        self.assignment = replace(
            assignment,
            assignment_id="42",
            title="Sample iClass homework",
            description="Explain how a rain gauge works in two paragraphs.",
            deadline=None,
        )

    def test_iclass_cli_plans_selected_assignment_and_uses_browser_handoff(self):
        with patch("main.discover_with_saved_login", return_value=[
            replace(self.assignment, assignment_id="43", title="Already submitted", submission_status="submitted"),
            replace(self.assignment, assignment_id="44", title="Past deadline", deadline="2000-01-01T00:00:00+08:00"),
            self.assignment,
        ]), patch("planner.LMStudioClient.from_env") as live_client, patch(
            "deliverable.webbrowser.open", return_value=True
        ) as browser, patch("builtins.input", side_effect=[
            "1", "A rain gauge collects rain in a container.", "END_DRAFT"
        ]), patch("main.submit_assignment") as submit, patch.object(
            sys, "argv", ["main.py", "--iclass"]
        ), redirect_stdout(StringIO()) as output:
            live_client.return_value.complete.side_effect = [
                '{"requirements":["Explain how a rain gauge works","Use two paragraphs"],'
                '"deliverable_format":null,"missing_inputs":[]}',
                '{"status":"ready","issues":[]}',
            ]
            main()

        transcript = output.getvalue()
        self.assertIn("1. Introduction to Artificial Intelligence / Sample iClass homework", transcript)
        self.assertIn("Explain how a rain gauge works in two paragraphs.", transcript)
        self.assertIn("Use two paragraphs", transcript)
        self.assertIn("Reviewed draft for Sample iClass homework", transcript)
        self.assertNotIn("Already submitted", transcript)
        self.assertNotIn("Past deadline", transcript)
        self.assertNotIn("receipt", transcript)
        live_client.return_value.complete.assert_called()
        self.assertEqual(live_client.return_value.complete.call_count, 2)
        requests = live_client.return_value.complete.call_args_list
        self.assertIn('"assignment_id": "42"', requests[0].args[0][-1]["content"])
        self.assertIn("A rain gauge collects rain", requests[1].args[0][-1]["content"])
        browser.assert_called_once_with("https://chatgpt.com/")
        submit.assert_not_called()

    def test_iclass_attachment_without_text_pauses_before_browser(self):
        assignment = replace(self.assignment, attachments=(Attachment("instructions.pdf"),))
        with patch("main.discover_with_saved_login", return_value=[assignment]), patch(
            "planner.LMStudioClient.from_env"
        ) as live_client, patch("deliverable.webbrowser.open") as browser, patch(
            "builtins.input", return_value="1"
        ), patch.object(sys, "argv", ["main.py", "--iclass"]), redirect_stdout(StringIO()):
            live_client.return_value.complete.return_value = (
                '{"requirements":["Write a response"],"deliverable_format":null,"missing_inputs":[]}'
            )
            with patch("main.argparse.ArgumentParser.exit", side_effect=SystemExit(1)) as exit_cli:
                with self.assertRaises(SystemExit):
                    main()

        self.assertIn("readable text for the attachment instructions.pdf", exit_cli.call_args.args[1])
        browser.assert_not_called()
