from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from main import FIXTURE
from monitor import discover_assignments
from watch import ask_permission, check_once


class WatchTests(TestCase):
    def test_refusal_does_not_submit_and_asks_again(self):
        with TemporaryDirectory() as tmp, patch("main.submit_assignment") as submit:
            for _ in range(2):
                self.assertEqual(check_once(Path(tmp), lambda *_: False), "declined")
        submit.assert_not_called()

    def test_approval_submits_only_once(self):
        with TemporaryDirectory() as tmp:
            self.assertEqual(check_once(Path(tmp), lambda *_: True), "simulated")
            self.assertEqual(check_once(Path(tmp), lambda *_: True), "nothing_new")

    def test_only_yes_allows_submission(self):
        assignment, = discover_assignments(fixture_path=FIXTURE)
        with patch("builtins.print"):
            for answer, expected in ((" YES ", True), ("y", False), ("", False), (EOFError, False)):
                with patch("builtins.input", side_effect=[answer]):
                    self.assertIs(ask_permission(assignment, Path("x.pdf")), expected)
