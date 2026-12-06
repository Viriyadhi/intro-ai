from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from main import FIXTURE
from monitor import discover_assignments
from watch import WatchStateError, _write_ids, ask_permission, check_once, report_new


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

    def test_bad_state_pauses_without_changing_the_file(self):
        assignment, = discover_assignments(fixture_path=FIXTURE)
        for filename, run in (
            ("watch_state.json", lambda output: check_once(output, lambda *_: True)),
            ("watch_seen.json", lambda output: report_new(output, [assignment])),
        ):
            for body in ('["unclosed', '{"ids": []}'):
                with self.subTest(filename=filename, body=body), TemporaryDirectory() as tmp:
                    state = Path(tmp) / filename
                    state.write_text(body, encoding="utf-8")
                    with self.assertRaisesRegex(WatchStateError, "Restore a valid backup"):
                        run(Path(tmp))
                    self.assertEqual(state.read_text(encoding="utf-8"), body)
                    self.assertEqual(list(Path(tmp).iterdir()), [state])

    def test_failed_state_replace_preserves_last_valid_file(self):
        with TemporaryDirectory() as tmp:
            state = Path(tmp) / "watch_state.json"
            _write_ids(state, ["prior"])
            with patch("watch.Path.replace", side_effect=OSError("write failed")):
                with self.assertRaisesRegex(OSError, "write failed"):
                    _write_ids(state, ["new"])
            self.assertEqual(state.read_text(encoding="utf-8"), '["prior"]')
            self.assertEqual(list(Path(tmp).iterdir()), [state])
