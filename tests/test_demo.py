import json
import sys
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from contracts import Attachment
from main import FIXTURE, main, run_demo
from monitor import discover_assignments
from planner import PLAN_SYSTEM_PROMPT, REVIEW_SYSTEM_PROMPT, plan_assignment, review_draft

PDF_PLAN = '{"requirements":["Use one page"],"deliverable_format":"pdf","missing_inputs":[]}'
READY = '{"status":"ready","issues":[]}'
REVISE = '{"status":"needs_revision","issues":["Include an example."]}'
GOOD_DRAFT = "A false positive is a legitimate newsletter sent to spam."


class DemoTests(TestCase):
    def test_fixture_produces_pdf_and_simulated_receipt_without_live_services(self):
        with TemporaryDirectory() as tmp, patch("planner.LMStudioClient.from_env") as live_client:
            receipt = run_demo(Path(tmp))
            self.assertEqual(receipt.assignment_id, "demo-001")
            self.assertEqual(receipt.status, "simulated")
            self.assertEqual(receipt.artifact_path, Path(tmp) / "demo-001.pdf")
            pdf = receipt.artifact_path.read_bytes()
            self.assertTrue(pdf.startswith(b"%PDF-"))
            self.assertIn(b"/FontFile2", pdf)
            live_client.assert_not_called()

    def test_fake_review_reports_a_missing_false_positive_example(self):
        assignment, = discover_assignments(fixture_path=FIXTURE)
        plan = plan_assignment(assignment)
        result = review_draft(assignment, plan, "Spam filters detect unwanted emails.")
        self.assertEqual(result.status, "needs_revision")
        self.assertTrue(result.issues)

    @patch("planner.LMStudioClient.from_env")
    def test_same_local_client_plans_drafts_revises_and_reviews_without_manual_input(self, from_env):
        complete = from_env.return_value.complete
        first_draft = "Spam filters sort unwanted mail."
        complete.side_effect = [PDF_PLAN, first_draft, REVISE, GOOD_DRAFT, READY]
        with TemporaryDirectory() as tmp, patch("builtins.input") as operator_input, redirect_stdout(
            StringIO()
        ) as output:
            receipt = run_demo(Path(tmp), lm_studio=True)
            self.assertEqual(receipt.status, "simulated")
            self.assertTrue(receipt.artifact_path.is_file())
            operator_input.assert_not_called()

        from_env.assert_called_once_with(local_only=True)
        messages = [call.args[0] for call in complete.call_args_list]
        self.assertEqual(len(messages), 5)
        self.assertEqual(messages[0][0]["content"], PLAN_SYSTEM_PROMPT)
        self.assertEqual(messages[2][0]["content"], REVIEW_SYSTEM_PROMPT)
        self.assertEqual([call.kwargs for call in complete.call_args_list],
                         [{}, {"max_tokens": 768}, {}, {"max_tokens": 768}, {}])
        self.assertEqual(output.getvalue().splitlines()[-4:], [
            "Drafting with local Qwen...",
            "Reviewing draft with local Qwen...",
            "Revising with local Qwen...",
            "Reviewing revised draft with local Qwen...",
        ])
        revised = json.loads(messages[3][-1]["content"])
        self.assertEqual(revised["revision_notes"], ["Include an example."])
        self.assertEqual(revised["supplied_inputs"]["Previous draft"], first_draft)
        self.assertEqual(json.loads(messages[4][-1]["content"])["draft_text"], GOOD_DRAFT)

    @patch("planner.LMStudioClient.from_env")
    def test_no_receipt_after_two_rejected_drafts(self, from_env):
        complete = from_env.return_value.complete
        complete.side_effect = [PDF_PLAN, "First draft", REVISE, "Second draft", REVISE]
        with TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError, "Review status needs_revision"):
                run_demo(Path(tmp), lm_studio=True)
            self.assertEqual(list(Path(tmp).iterdir()), [])
        self.assertEqual(complete.call_count, 5)

    @patch("planner.LMStudioClient.from_env")
    def test_empty_local_draft_does_not_create_pdf(self, from_env):
        from_env.return_value.complete.side_effect = [PDF_PLAN, " "]
        with TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError, "complete plain-text draft"):
                run_demo(Path(tmp), lm_studio=True)
            self.assertEqual(list(Path(tmp).iterdir()), [])

    @patch("planner.LMStudioClient.from_env")
    def test_missing_plan_inputs_stop_before_drafting(self, from_env):
        complete = from_env.return_value.complete
        complete.return_value = (
            '{"requirements":["Use one page"],"deliverable_format":"pdf","missing_inputs":["student notes"]}'
        )
        with TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError, "Missing required inputs: student notes"):
                run_demo(Path(tmp), lm_studio=True)
            self.assertEqual(list(Path(tmp).iterdir()), [])
        complete.assert_called_once()

    @patch("planner.LMStudioClient.from_env")
    def test_reviewer_needs_input_pauses_without_revision_or_receipt(self, from_env):
        complete = from_env.return_value.complete
        complete.side_effect = [PDF_PLAN, GOOD_DRAFT,
                                '{"status":"needs_input","issues":["Provide student notes."]}']
        with TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError, "needs_input: Provide student notes"):
                run_demo(Path(tmp), lm_studio=True)
            self.assertEqual(list(Path(tmp).iterdir()), [])
        self.assertEqual(complete.call_count, 3)

    @patch("planner.LMStudioClient.from_env")
    def test_overlong_draft_leaves_existing_pdf_and_never_reaches_approval(self, from_env):
        long_draft = (("Spam filters can look for suspicious links in a message. " * 15 + "\n\n") * 15)
        from_env.return_value.complete.side_effect = [PDF_PLAN, long_draft, READY]
        with TemporaryDirectory() as tmp, patch("main.submit_assignment") as submit:
            output_dir = Path(tmp)
            existing_pdf = output_dir / "demo-001.pdf"
            existing_pdf.write_bytes(b"previous PDF")
            approve = Mock()
            with self.assertRaisesRegex(ValueError, "Maximum allowed: 1"):
                run_demo(output_dir, approve, lm_studio=True)
            approve.assert_not_called()
            submit.assert_not_called()
            self.assertEqual(existing_pdf.read_bytes(), b"previous PDF")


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

    def test_iclass_cli_uses_qwen_after_assignment_selection(self):
        with patch("main.discover_with_saved_login", return_value=[
            replace(self.assignment, assignment_id="43", title="Already submitted", submission_status="submitted"),
            replace(self.assignment, assignment_id="44", title="Past deadline", deadline="2000-01-01T00:00:00+08:00"),
            self.assignment,
        ]), patch("planner.LMStudioClient.from_env") as live_client, patch(
            "builtins.input", return_value="1"
        ) as select_assignment, patch("main.submit_assignment") as submit, patch.object(
            sys, "argv", ["main.py", "--iclass"]
        ), redirect_stdout(StringIO()) as output:
            complete = live_client.return_value.complete
            complete.side_effect = [
                '{"requirements":["Explain how a rain gauge works","Use two paragraphs"],'
                '"deliverable_format":null,"missing_inputs":[]}',
                "A rain gauge collects rain in a container.",
                READY,
            ]
            main()

        transcript = output.getvalue()
        self.assertIn("Sample iClass homework", transcript)
        self.assertIn("Use two paragraphs", transcript)
        self.assertIn("Drafting with local Qwen...", transcript)
        self.assertIn("Reviewing draft with local Qwen...", transcript)
        self.assertIn("Reviewed draft for Sample iClass homework", transcript)
        self.assertNotIn("Already submitted", transcript)
        self.assertNotIn("Past deadline", transcript)
        select_assignment.assert_called_once()
        self.assertEqual(complete.call_count, 3)
        self.assertEqual(complete.call_args_list[1].kwargs, {"max_tokens": 1200})
        requests = [json.loads(call.args[0][-1]["content"]) for call in complete.call_args_list]
        self.assertEqual(requests[0]["assignment_id"], "42")
        self.assertEqual(requests[1]["description"], self.assignment.description)
        self.assertIn("A rain gauge collects rain", requests[2]["draft_text"])
        submit.assert_not_called()

    def test_iclass_attachment_without_text_pauses_before_drafting(self):
        assignment = replace(self.assignment, attachments=(Attachment("instructions.pdf"),))
        with patch("main.discover_with_saved_login", return_value=[assignment]), patch(
            "planner.LMStudioClient.from_env"
        ) as live_client, patch("builtins.input", return_value="1"), patch.object(
            sys, "argv", ["main.py", "--iclass"]
        ), redirect_stdout(StringIO()), redirect_stderr(StringIO()) as error:
            complete = live_client.return_value.complete
            complete.return_value = (
                '{"requirements":["Write a response"],"deliverable_format":null,"missing_inputs":[]}'
            )
            with self.assertRaises(SystemExit) as raised:
                main()

        self.assertEqual(raised.exception.code, 1)
        self.assertIn("readable text for the attachment instructions.pdf", error.getvalue())
        complete.assert_called_once()
