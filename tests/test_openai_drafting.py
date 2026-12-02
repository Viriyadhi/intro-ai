"""Offline tests for the OpenAI drafting adapter using a fake SDK."""

import json
from dataclasses import replace
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, MagicMock, patch

from contracts import Assignment, Attachment
from deliverable import FIXTURES, draft_assignment
from planner import plan_assignment


class FakeAPIError(Exception):
    pass


class FakeTimeout(FakeAPIError):
    pass


class OpenAIDraftingTests(TestCase):
    def setUp(self):
        data = json.loads((FIXTURES / "assignment_demo.json").read_text(encoding="utf-8"))
        data["attachments"] = (Attachment("private.pdf", "/Users/test/private.pdf", "private raw attachment"),)
        self.assignment = Assignment(**data)
        self.plan = plan_assignment(self.assignment)
        self.client = MagicMock()
        self.client.__enter__.return_value = self.client
        self.create = self.client.responses.create
        self.create.return_value = SimpleNamespace(status="completed", output_text="  Synthetic draft.  ")
        self.sdk = SimpleNamespace(OpenAI=Mock(return_value=self.client),
                                   APIError=FakeAPIError, APITimeoutError=FakeTimeout)
        for p in (patch.dict("sys.modules", {"openai": self.sdk}),
                  patch.dict("os.environ", {"OPENAI_API_KEY": "synthetic-key",
                                             "OPENAI_MODEL": "synthetic-model",
                                             "OPENAI_TIMEOUT_SECONDS": "12.5"}, clear=True)):
            p.start()
            self.addCleanup(p.stop)

    def draft(self, inputs=None, notes=(), plan=None):
        return draft_assignment(self.assignment, plan or self.plan, inputs or {}, notes,
                                fixture_mode=False)

    def test_request_contains_only_drafting_fields(self):
        self.assertEqual(self.draft({"example": "A newsletter"}, ("Include a false positive.",)),
                         "Synthetic draft.")
        self.sdk.OpenAI.assert_called_once_with(api_key="synthetic-key", base_url="https://api.openai.com/v1",
                                              timeout=12.5, max_retries=0)
        self.create.assert_called_once()
        kwargs = self.create.call_args.kwargs
        self.assertEqual(kwargs["model"], "synthetic-model")
        self.assertFalse(kwargs["store"])
        self.assertEqual(kwargs["max_output_tokens"], 1200)
        self.assertEqual(json.loads(kwargs["input"]), {
            "title": self.assignment.title, "description": self.assignment.description,
            "requirements": list(self.plan.requirements), "deliverable_format": "pdf",
            "supplied_inputs": {"example": "A newsletter"},
            "revision_notes": ["Include a false positive."],
        })
        for private in ("synthetic-key", self.assignment.url, "private.pdf", "private raw attachment"):
            self.assertNotIn(private, kwargs["input"])
        self.client.__exit__.assert_called_once()

    def test_missing_inputs_stop_before_cloud(self):
        plan = replace(self.plan, missing_inputs=("experience",))
        with self.assertRaisesRegex(ValueError, "Missing required inputs"):
            self.draft(plan=plan)
        self.sdk.OpenAI.assert_not_called()
        self.assertEqual(self.draft({"experience": "Supplied evidence"}, plan=plan), "Synthetic draft.")

    def test_invalid_timeout_stops_before_cloud(self):
        for value in ("0", "-1", "nan", "inf", "not a number"):
            with self.subTest(value=value), patch.dict("os.environ", {"OPENAI_TIMEOUT_SECONDS": value}):
                with self.assertRaisesRegex(ValueError, "positive finite"):
                    self.draft()
        self.sdk.OpenAI.assert_not_called()

    def test_timeout_is_sanitized_and_not_retried(self):
        self.create.side_effect = FakeTimeout("private payload /Users/test/private.pdf")
        with self.assertRaisesRegex(TimeoutError, "^OpenAI drafting request timed out\\.$"):
            self.draft()
        self.create.assert_called_once()

    def test_api_error_is_sanitized(self):
        self.create.side_effect = FakeAPIError("private response body")
        with self.assertRaisesRegex(RuntimeError, "^OpenAI drafting request failed\\.$"):
            self.draft()
        self.create.assert_called_once()

    def test_empty_response_rejected(self):
        for text in ("", " \n", None):
            with self.subTest(text=text):
                self.create.return_value.output_text = text
                with self.assertRaisesRegex(ValueError, "empty draft"):
                    self.draft()

    def test_incomplete_response_rejected(self):
        self.create.return_value.status = "incomplete"
        with self.assertRaisesRegex(RuntimeError, "did not complete"):
            self.draft()

    def test_private_text_rejected_before_cloud(self):
        for value in ("synthetic-key", "/Users/test/private.pdf", "Cookie: private", self.assignment.url,
                      "sk-fake123456789", "C:\\Users\\test\\secret.txt"):
            with self.subTest(value=value):
                with self.assertRaisesRegex(ValueError, "potentially private data"):
                    self.draft({"evidence": value})
        self.sdk.OpenAI.assert_not_called()

    def test_verbose_sdk_logging_rejected(self):
        with patch.dict("os.environ", {"OPENAI_LOG": "debug"}):
            with self.assertRaisesRegex(ValueError, "Disable verbose"):
                self.draft()
        self.sdk.OpenAI.assert_not_called()

    def test_fixture_mode_never_constructs_sdk(self):
        self.assertEqual(draft_assignment(self.assignment, self.plan, {}),
                         (FIXTURES / "draft_demo.txt").read_text(encoding="utf-8"))
        self.sdk.OpenAI.assert_not_called()
