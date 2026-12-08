"""Unattended pilot checks against a scripted model and an in-memory LMS."""

import json
import os
import sqlite3
from contextlib import ExitStack, closing, nullcontext, redirect_stderr, redirect_stdout
from dataclasses import replace
from datetime import timedelta
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

import unattended as pilot
from contracts import Attachment
from planner import PLAN_SYSTEM_PROMPT, REVIEW_SYSTEM_PROMPT


class TestLMS:
    simulated = False
    supports_upload = True

    def __init__(self):
        self.assignment = pilot.Rehearsal().assignment
        self.items = [self.assignment]
        self.uploads = []
        self.history_result = None

    def discover(self):
        return self.items

    def upload(self, assignment, pdf):
        self.uploads.append((assignment, pdf))
        self.history_result = pilot.History(assignment.assignment_id, "found", pdf.name, "entry-42")

    def history(self, assignment_id, filename):
        return self.history_result or pilot.History(assignment_id, "unknown")


class PilotTests(TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.root = Path(self.stack.enter_context(TemporaryDirectory()))
        self.stack.enter_context(redirect_stdout(StringIO()))
        self.stack.enter_context(patch.dict(os.environ, {"LMSTUDIO_MODEL": "qwen"}, clear=True))
        self.lms = TestLMS()
        self.item = self.lms.assignment
        self.id = self.item.assignment_id
        self.messages = []
        self.model = self.stack.enter_context(
            patch("planner.LMStudioClient.complete", side_effect=self.respond))

    def respond(self, messages):
        self.messages.append(messages)
        system = messages[0]["content"]
        if system == PLAN_SYSTEM_PROMPT:
            return json.dumps({"requirements": ["Explain a false positive"],
                               "deliverable_format": "pdf", "missing_inputs": []})
        if system == REVIEW_SYSTEM_PROMPT:
            return json.dumps({"status": "ready", "issues": []})
        return "<think>private reasoning</think>A legitimate email marked as spam."

    def run_poll(self, *, directory=None, approved=None, course_id=None):
        directory = directory or self.root
        if approved is None:
            approved = set() if course_id else {self.id}
        with pilot.open_state(directory) as db:
            return pilot.poll(db, directory, self.lms, approved, course_id=course_id)

    def activity(self, course_id, assignment_id):
        return replace(self.item, assignment_id=assignment_id,
                       url=f"{pilot.BASE}/course/{course_id}/learning-activity#/{assignment_id}")

    def test_course_discovers_current_and_later_work_and_limits_manual_ids(self):
        first = self.activity("12", "31")
        second = self.activity("12", "32")
        self.lms.items = [first, self.activity("120", "34"),
                          replace(first, assignment_id="35"),
                          replace(self.activity("12", "36"),
                                  url="https://other.test/course/12/learning-activity#/36")]
        self.assertEqual(set(self.run_poll(course_id="12")), {"31"})
        self.lms.items.append(second)
        self.assertEqual(self.run_poll(course_id="12", approved={"34"}), {})
        self.assertEqual(set(self.run_poll(course_id="12")), {"31", "32"})
        self.assertEqual([item for item, _ in self.lms.uploads], [first, second])
        self.assertEqual(self.model.call_count, 6)

    def test_course_rechecks_membership_before_upload(self):
        with patch.object(self.lms, "discover", side_effect=[
                [self.activity("12", "31")], [self.activity("13", "31")]]):
            self.assertIn("changed", self.run_poll(course_id="12")["31"])
        self.assertFalse(self.lms.uploads)

    def test_course_reconciles_disappeared_job_only_in_its_original_course(self):
        first = self.activity("12", "31")
        self.lms.items = [first]
        upload = self.lms.upload

        def interrupted(item, pdf):
            upload(item, pdf)
            raise KeyboardInterrupt

        with patch.object(self.lms, "upload", side_effect=interrupted), self.assertRaises(KeyboardInterrupt):
            self.run_poll(approved={"31"})
        with patch.object(self.lms, "history", wraps=self.lms.history) as history:
            self.lms.items = [self.activity("13", "31")]
            self.assertEqual(self.run_poll(course_id="12"), {})
            self.assertIn("different course", self.run_poll(course_id="13")["31"])
            self.lms.items = []
            self.assertEqual(self.run_poll(course_id="13"), {})
            history.assert_not_called()
            self.assertIn("VERIFIED", self.run_poll(course_id="12")["31"])
            self.assertIn("VERIFIED", self.run_poll(course_id="12")["31"])
            history.assert_called_once()
        self.assertEqual(len(self.lms.uploads), 1)

    def test_legacy_prepared_job_requires_current_evidence_to_join_course(self):
        self.lms.items = [self.activity("12", "31")]
        with patch.object(self.lms, "supports_upload", False):
            self.assertIn("REVIEWED", self.run_poll(approved={"31"})["31"])
        with closing(sqlite3.connect(self.root / "state.sqlite3")) as db, db:
            db.execute("ALTER TABLE jobs RENAME TO before_migration")
            db.execute("""CREATE TABLE jobs AS SELECT assignment_id, source, phase, detail, filename,
                sha256, attempts, receipt, confirmed_at FROM before_migration""")
            db.execute("CREATE UNIQUE INDEX job_id ON jobs(assignment_id)")
        self.lms.items = []
        self.assertEqual(self.run_poll(course_id="12"), {})
        self.lms.items = [self.activity("12", "31")]
        with patch.object(self.lms, "supports_upload", False):
            self.assertIn("REVIEWED", self.run_poll(course_id="12")["31"])
        self.lms.items = []
        self.assertIn("unavailable", self.run_poll(course_id="12")["31"])
        self.lms.items = [self.activity("12", "31")]
        self.assertIn("VERIFIED", self.run_poll(course_id="12")["31"])
        self.assertEqual(self.model.call_count, 3)

    def test_plain_command_polls_configured_course_until_interrupted(self):
        with patch.dict(os.environ, {"ICLASS_APPROVED_COURSE_ID": "12"}), patch(
                "sys.argv", ["unattended.py"]), patch.object(
                pilot, "open_state", return_value=nullcontext(None)), patch.object(
                pilot, "poll") as poll, patch.object(pilot.time, "sleep",
                                                     side_effect=[None, KeyboardInterrupt]):
            pilot.main()
        self.assertEqual(poll.call_count, 2)
        for call in poll.call_args_list:
            self.assertTrue(call.args[2].supports_upload)
            self.assertEqual(call.args[3], set())
            self.assertEqual(call.kwargs["course_id"], "12")

    def test_plain_command_needs_valid_course_and_manual_mode_stays_prepare_only(self):
        for env in [{}, {"ICLASS_APPROVED_COURSE_ID": "12,13"}, {"ICLASS_APPROVED_COURSE_ID": ""}]:
            with self.subTest(env=env), patch.dict(os.environ, env), patch("sys.argv", [
                    "unattended.py", "--state-dir", str(self.root)]), patch(
                    "sys.stdin.isatty", return_value=False), redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                pilot.main()
        with patch.dict(os.environ, {"ICLASS_APPROVED_COURSE_ID": "12"}), patch(
                "sys.argv", ["unattended.py", "--approve", "31", "--once"]), patch.object(
                pilot, "open_state", return_value=nullcontext(None)), patch.object(pilot, "poll") as poll:
            pilot.main()
        self.assertFalse(poll.call_args.args[2].supports_upload)
        self.assertEqual(poll.call_args.args[3], {"31"})
        self.assertEqual(poll.call_args.kwargs["course_id"], "12")

    def test_first_launch_selects_course_by_name_and_remembers_it(self):
        self.lms.items = [
            replace(self.activity("12", "31"), course="Approved test course"),
            replace(self.activity("12", "32"), course="Approved test course"),
            replace(self.activity("13", "33"), course="Other course"),
        ]
        argv = ["unattended.py", "--state-dir", str(self.root), "--once"]
        with patch("sys.argv", argv), patch("sys.stdin.isatty", return_value=True), patch(
                "builtins.input", return_value="1") as select, patch.object(
                pilot, "LiveIClass", return_value=self.lms), patch.object(
                self.lms, "discover", wraps=self.lms.discover) as discover, patch.object(pilot, "poll") as poll:
            pilot.main()
            pilot.main()
        select.assert_called_once()
        discover.assert_called_once()
        self.assertEqual([call.kwargs["course_id"] for call in poll.call_args_list], ["12", "12"])

    def test_cancelling_first_launch_does_not_start_polling_or_save_scope(self):
        self.lms.items = [self.activity("12", "31")]
        with patch("sys.argv", ["unattended.py", "--state-dir", str(self.root), "--once"]), patch(
                "sys.stdin.isatty", return_value=True), patch("builtins.input", return_value=""), patch.object(
                pilot, "LiveIClass", return_value=self.lms), patch.object(
                pilot, "poll") as poll, redirect_stderr(StringIO()), self.assertRaises(SystemExit):
            pilot.main()
        poll.assert_not_called()
        with pilot.open_state(self.root / "live") as db:
            self.assertIsNone(db.execute("SELECT value FROM settings").fetchone())

    def test_choose_course_replaces_selection_without_resetting_job_history(self):
        self.lms.items = [replace(self.activity("13", "33"), course="Current test course")]
        with pilot.open_state(self.root / "live") as db:
            db.execute("CREATE TABLE settings (name TEXT PRIMARY KEY, value TEXT NOT NULL)")
            db.execute("INSERT INTO settings VALUES ('approved_course', '12')")
            pilot.save(db, pilot.Job("31", "source", "verified", receipt="receipt-1", course_id="12"))
        with patch("sys.argv", ["unattended.py", "--state-dir", str(self.root), "--choose-course",
                               "--once"]), patch("sys.stdin.isatty", return_value=True), patch(
                "builtins.input", return_value="1"), patch.object(
                pilot, "LiveIClass", return_value=self.lms), patch.object(pilot, "poll") as poll:
            pilot.main()
        self.assertEqual(poll.call_args.kwargs["course_id"], "13")
        with pilot.open_state(self.root / "live") as db:
            self.assertEqual(pilot.approved_course(db, self.lms), "13")
            self.assertEqual(db.execute("SELECT receipt FROM jobs").fetchone()["receipt"], "receipt-1")

    def stored(self):
        with pilot.open_state(self.root) as db:
            return dict(db.execute("SELECT * FROM jobs WHERE assignment_id=?", (self.id,)).fetchone())

    def test_local_pipeline_reviews_only_final_text_and_verifies_once_across_restart(self):
        self.assertIn("VERIFIED", self.run_poll()[self.id])
        self.assertIn("VERIFIED", self.run_poll()[self.id])
        self.assertEqual(len(self.lms.uploads), 1)
        self.assertEqual(len(self.messages), 3)
        reviewed = json.loads(self.messages[-1][1]["content"])["draft_text"]
        self.assertEqual(reviewed, "A legitimate email marked as spam.")
        job = self.stored()
        self.assertEqual(job["receipt"], "entry-42")
        self.assertTrue(job["confirmed_at"])
        self.assertTrue((self.root / job["filename"]).read_bytes().startswith(b"%PDF"))

    def test_unattended_drafting_ignores_openai_credentials(self):
        with patch.dict(os.environ, {"OPENAI_API_KEY": "example", "OPENAI_MODEL": "model"}):
            self.assertIn("VERIFIED", self.run_poll()[self.id])
        self.assertEqual(len(self.messages), 3)
        self.assertEqual(self.messages[0][0]["content"], PLAN_SYSTEM_PROMPT)
        self.assertEqual(self.messages[-1][0]["content"], REVIEW_SYSTEM_PROMPT)

    def test_prior_prepared_draft_is_rebuilt_locally_before_upload(self):
        with pilot.open_state(self.root) as db:
            pilot.save(db, pilot.Job(self.id, "prior-drafting-source", "prepared", filename="old.pdf"))
        self.assertIn("VERIFIED", self.run_poll()[self.id])
        self.assertEqual(len(self.messages), 3)
        self.assertNotEqual(self.lms.uploads[0][1].name, "old.pdf")

    def test_local_failure_never_routes_to_cloud(self):
        self.model.side_effect = [self.respond([{"content": PLAN_SYSTEM_PROMPT}]),
                                  TimeoutError("Qwen timed out")]
        with patch.dict(os.environ, {"OPENAI_API_KEY": "example", "OPENAI_MODEL": "model"}):
            result = self.run_poll()
        self.assertIn("Qwen timed out", result[self.id])
        self.assertFalse(self.lms.uploads)

    def test_nonlocal_model_endpoint_is_rejected_before_disclosing_data(self):
        with patch.dict(os.environ, {"LMSTUDIO_BASE_URL": "https://example.org/v1"}):
            self.assertIn("loopback", self.run_poll()[self.id])
        self.model.assert_not_called()

    def test_revision_feedback_and_previous_draft_reach_the_next_request(self):
        normal = self.respond
        first_review = True

        def revise(messages):
            nonlocal first_review
            if messages[0]["content"] == REVIEW_SYSTEM_PROMPT and first_review:
                first_review = False
                return '{"status":"needs_revision","issues":["Fix the example"]}'
            return normal(messages)

        self.model.side_effect = revise
        self.run_poll()
        revised = json.loads(self.messages[2][1]["content"])
        self.assertEqual(revised["revision_notes"], ["Fix the example"])
        self.assertIn("legitimate email", revised["supplied_inputs"]["Previous draft"])

    def test_inputs_pause_only_the_affected_job_and_updated_instructions_resume(self):
        self.lms.items = [replace(self.item, attachments=(Attachment("rubric.pdf"),)),
                          replace(self.item, assignment_id="other")]
        result = self.run_poll(approved={self.id, "other"})
        self.assertIn("PAUSED", result[self.id])
        self.assertIn("VERIFIED", result["other"])
        self.assertEqual(self.model.call_count, 3)
        self.run_poll()
        self.assertEqual(self.model.call_count, 3)
        self.lms.items[0] = self.item
        self.assertIn("VERIFIED", self.run_poll()[self.id])

    def test_missing_personal_evidence_and_failed_review_never_submit(self):
        plan = self.respond([{"content": PLAN_SYSTEM_PROMPT}])
        plans_and_reviews = [
            [plan.replace('"missing_inputs": []', '"missing_inputs": ["participation evidence"]')],
            [plan, "draft", '{"status":"needs_input","issues":["Supply lab results"]}'],
            [plan, "draft", '{"status":"needs_revision","issues":["Fix example"]}',
             "revision", '{"status":"needs_revision","issues":["Fix example"]}'],
        ]
        for index, replies in enumerate(plans_and_reviews):
            with self.subTest(index=index):
                self.model.side_effect = replies
                result = self.run_poll(directory=self.root / str(index))
                self.assertIn("PAUSED", result[self.id])
        self.assertFalse(self.lms.uploads)

    def test_recheck_before_upload_blocks_stale_status_deadline_or_requirements(self):
        for index, edit in enumerate([
            {"submission_status": "submitted"}, {"submission_status": "unknown"},
            {"deadline": None}, {"deadline": "2040-01-01T12:00:00"},
            {"deadline": (pilot.utcnow() - timedelta(seconds=1)).isoformat()},
            {"description": "Changed instructions"}, {"assignment_type": "group"},
        ]):
            with self.subTest(edit=edit), patch.object(self.lms, "discover", side_effect=[
                    [self.item], [replace(self.item, **edit)]]):
                self.run_poll(directory=self.root / str(index))
        self.assertFalse(self.lms.uploads)

    def test_crash_after_upload_reconciles_success_even_if_assignment_disappears(self):
        upload = self.lms.upload

        def interrupted(item, pdf):
            upload(item, pdf)
            raise KeyboardInterrupt

        with patch.object(self.lms, "upload", side_effect=interrupted), self.assertRaises(KeyboardInterrupt):
            self.run_poll()
        self.assertEqual(self.stored()["phase"], "checking")
        self.lms.items = []
        self.assertIn("VERIFIED", self.run_poll()[self.id])
        self.assertEqual(len(self.lms.uploads), 1)

    def test_timeout_then_unclear_history_never_uploads_again_until_exact_match(self):
        with patch.object(self.lms, "upload", side_effect=TimeoutError), patch.object(
                self.lms, "history", side_effect=TimeoutError):
            self.run_poll()
        filename = self.stored()["filename"]
        with patch.object(self.lms, "upload") as upload:
            for evidence in [
                pilot.History(self.id, "unknown"), pilot.History("other", "found", filename, "id"),
                pilot.History(self.id, "found", filename + "x", "id"),
                pilot.History(self.id, "found", filename, ""),
            ]:
                self.lms.history_result = evidence
                self.assertIn("unclear", self.run_poll()[self.id])
            self.lms.history_result = pilot.History(self.id, "found", filename, "id")
            self.assertIn("VERIFIED", self.run_poll()[self.id])
            upload.assert_not_called()

    def test_confirmed_absence_only_retries_when_still_open_and_uses_same_pdf(self):
        self.lms.history_result = pilot.History(self.id, "absent")
        with patch.object(self.lms, "upload", side_effect=TimeoutError) as upload:
            self.run_poll()
            first = upload.call_args.args[1]
            self.lms.items = [replace(self.item, submission_status="submitted")]
            self.run_poll()
            self.assertEqual(upload.call_count, 1)
            self.lms.items = [self.item]
            self.run_poll()
            self.assertEqual(upload.call_args.args[1], first)
            self.run_poll()
            self.assertEqual(upload.call_count, 2)

    def test_edited_pdf_never_retried(self):
        self.lms.history_result = pilot.History(self.id, "absent")
        with patch.object(self.lms, "upload", side_effect=TimeoutError) as upload:
            self.run_poll()
            (self.root / self.stored()["filename"]).write_bytes(b"altered")
            self.assertIn("changed", self.run_poll()[self.id])
            self.assertEqual(upload.call_count, 1)

    def test_unapproved_or_already_submitted_assignments_are_skipped(self):
        self.lms.items = [replace(self.item, submission_status="submitted"),
                          replace(self.item, assignment_id="not-approved")]
        self.run_poll()
        self.model.assert_not_called()
        self.assertFalse(self.lms.uploads)

    def test_unknown_status_explains_why_each_assignment_is_skipped(self):
        for assignment_type, reason in [
            ("group", "Group assignment."),
            ("unknown", "did not confirm whether this is an individual assignment"),
            ("personal", "Will recheck on the next poll"),
        ]:
            with self.subTest(assignment_type=assignment_type):
                self.lms.items = [replace(self.item, assignment_type=assignment_type,
                                          submission_status="unknown")]
                self.assertIn(reason, self.run_poll()[self.id])
        self.model.assert_not_called()
        self.assertFalse(self.lms.uploads)

    def test_live_boundary_keeps_reviewed_artifact_without_attempt_or_receipt(self):
        self.lms = pilot.LiveIClass()
        with patch.object(self.lms, "discover", return_value=[self.item]), patch.object(
                self.lms, "upload") as upload:
            self.assertIn("Add --submit", self.run_poll()[self.id])
            self.run_poll()
            upload.assert_not_called()
        self.assertEqual(self.stored()["attempts"], 0)
        self.assertEqual(self.stored()["receipt"], "")
        self.assertEqual(self.model.call_count, 3)
        self.assertEqual(self.lms.history(self.id, "f.pdf").outcome, "unknown")

    def setup_live_upload(self):
        self.item = replace(self.item, assignment_id="123")
        self.id = self.item.assignment_id
        self.lms = pilot.LiveIClass(submit=True)
        self.page = Mock()
        self.entries = []
        self.stack.enter_context(patch.object(self.lms, "discover", return_value=[self.item]))
        self.stack.enter_context(patch.object(pilot, "saved_login_page",
                                             side_effect=lambda: nullcontext(self.page)))
        self.stack.enter_context(patch.object(pilot, "signed_in_user", return_value="42"))
        self.stack.enter_context(patch.object(pilot, "submission_history",
                                             side_effect=lambda *_: self.entries))
        self.stack.enter_context(patch.object(pilot, "_read_assignment", return_value=self.item))
        self.page.request.put.return_value.status = 200

    def test_live_adapter_submits_pdf_and_verifies_exact_history_after_timeout(self):
        self.setup_live_upload()

        def post(url, *, data, **kwargs):
            if url == f"{pilot.BASE}/api/uploads":
                self.filename = data["name"]
                response = Mock(status=201)
                response.json.return_value = {"id": 61, "name": self.filename,
                                              "upload_url": "/api/uploads/61/file"}
                return response
            self.assertEqual(url, f"{pilot.BASE}/api/course/activities/123/submissions")
            self.assertEqual(data["uploads"], [61])
            self.assertIs(data["is_draft"], False)
            self.entries.extend([
                {"id": 2, "is_draft": False, "uploads": [{"name": "another.pdf"}]},
                {"id": 3, "is_draft": True, "uploads": [{"name": self.filename}]},
                {"id": 4, "is_draft": False, "uploads": [{"name": self.filename}]},
            ])
            raise TimeoutError("lost acknowledgement")

        self.page.request.post.side_effect = post
        self.assertIn("VERIFIED", self.run_poll()[self.id])
        self.assertEqual(self.stored()["receipt"], "4")
        sent_file = self.page.request.put.call_args.kwargs["multipart"]["file"]
        self.assertEqual(sent_file["name"], self.filename)
        self.assertEqual(sent_file["buffer"], (self.root / self.filename).read_bytes())
        self.assertIn("VERIFIED", self.run_poll()[self.id])
        self.assertEqual(self.page.request.post.call_count, 2)

    def test_live_adapter_rechecks_deadline_and_avoids_retry_on_empty_history(self):
        self.setup_live_upload()

        def reserve(url, *, data, **kwargs):
            self.assertEqual(url, f"{pilot.BASE}/api/uploads")
            response = Mock(status=201)
            response.json.return_value = {"id": 61, "name": data["name"],
                                          "upload_url": "/api/uploads/61/file"}
            return response

        self.page.request.post.side_effect = reserve
        with patch.object(pilot, "_read_assignment", return_value=replace(
                self.item, deadline=(pilot.utcnow() - timedelta(minutes=1)).isoformat())):
            self.assertIn("no longer open", self.run_poll()[self.id])
        self.assertIn("outcome is unclear", self.run_poll()[self.id])
        self.assertEqual(self.page.request.post.call_count, 1)
        self.assertEqual(self.stored()["receipt"], "")

    def test_live_adapter_retries_transient_preparation_failures_with_same_pdf(self):
        self.setup_live_upload()
        filenames = []

        def post(url, *, data, **kwargs):
            if url == f"{pilot.BASE}/api/uploads":
                filenames.append(data["name"])
                if len(filenames) == 1:
                    return Mock(status=503)
                response = Mock(status=201)
                response.json.return_value = {"id": 61, "name": data["name"],
                                              "upload_url": "/api/uploads/61/file"}
                return response
            self.assertEqual(url, f"{pilot.BASE}/api/course/activities/123/submissions")
            self.entries.append({"id": 4, "is_draft": False, "uploads": [{"name": filenames[-1]}]})
            return Mock(status=201)

        self.page.request.post.side_effect = post
        self.page.request.put.side_effect = [Mock(status=503), Mock(status=200)]
        for stage in ("reserve the upload", "transfer the PDF"):
            self.assertIn(stage, self.run_poll()[self.id])
            self.assertEqual(self.stored()["phase"], "prepared")
            self.assertEqual(self.stored()["attempts"], 0)
            self.assertFalse(self.entries)
        self.assertIn("VERIFIED", self.run_poll()[self.id])
        self.assertEqual(len(set(filenames)), 1)
        self.assertEqual(len(filenames), 3)
        self.assertEqual(self.stored()["attempts"], 1)

    def test_state_lock_and_invalid_state_stop_processing(self):
        with pilot.open_state(self.root), self.assertRaisesRegex(RuntimeError, "Another"):
            self.run_poll()
        (self.root / "state.sqlite3").write_bytes(b"corrupted state")
        with self.assertRaises(sqlite3.DatabaseError):
            self.run_poll()
        self.model.assert_not_called()
        self.assertFalse(self.lms.uploads)

    def test_rehearsal_isolated_and_offline_across_invocations(self):
        for _ in range(2):
            self.lms = pilot.Rehearsal()
            result = self.run_poll(directory=self.root / "rehearsal")
            self.assertIn("SIMULATED", result[self.id])
        self.model.assert_not_called()
        self.assertFalse((self.root / "live").exists())
        self.assertEqual(len(list((self.root / "rehearsal").glob("*.pdf"))), 1)
