"""Live discovery against a fake page with made-up data."""

from contextlib import contextmanager, nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from monitor import BASE, discover_assignments
from unattended import LiveIClass
from watch import report_new


def notification(activity_id):
    return {
        "type": "homework_opened_for_submission",
        "payload": {"homework_id": activity_id, "course_name": "Fake course"},
    }


def activity(by_group):
    return {
        "title": "Fake homework",
        "course_id": 7,
        "end_time": "2099-12-07T05:00:00Z",
        "submit_by_group": by_group,
        "data": {"description": "<p>Write&nbsp;one <b>page</b>.</p>"},
        "uploads": [{"name": "brief.docx"}],
    }


class FakePage:
    def __init__(self):
        pages = [[notification(1), notification(1)], [notification(2), {"type": "other"}]]
        self.routes = {
            f"/ntf/users/5/notifications?offset={offset}&limit=100"
            "&removed=only_mobile&additionalFields=total_count": {
                "notifications": batch,
                "total_count": 4,
            }
            for offset, batch in zip((0, 2), pages)
        }
        self.routes["/api/todos"] = {"todo_list": []}
        self.routes["/api/activities/1"] = activity(False)
        self.routes["/api/activities/2"] = activity(True)
        self.routes["/api/activities/1/students/5/submission_list"] = {"list": [{"is_draft": True}]}
        self.request = SimpleNamespace(get=self.get)

    def get(self, url):
        body = self.routes[url.removeprefix(BASE)]
        return SimpleNamespace(ok=True, status=200, json=lambda: body)

    @contextmanager
    def expect_request(self, pattern):
        yield SimpleNamespace(value=SimpleNamespace(url=f"{BASE}/ntf/users/5/notifications"))

    def goto(self, url):
        pass


class LiveDiscoveryTests(TestCase):
    def test_unattended_reads_only_todo_homework(self):
        page = FakePage()
        page.routes["/api/todos"]["todo_list"] = [
            {"type": "homework", "id": 1, "course_name": "Current course"},
            {"type": "quiz", "id": 9, "course_name": "Quiz-only course"},
        ]
        with patch("monitor.saved_login_page", return_value=nullcontext(page)), patch.object(
                page.request, "get", wraps=page.get) as get:
            item, = LiveIClass().discover()
        self.assertEqual((item.assignment_id, item.course), ("1", "Current course"))
        self.assertEqual([call.args[0].removeprefix(BASE) for call in get.call_args_list], [
            "/api/todos", "/api/activities/1", "/api/activities/1/students/5/submission_list",
        ])

    def test_reads_all_pages_and_removes_duplicates(self):
        first, second = discover_assignments(page=FakePage())

        self.assertEqual((first.assignment_id, second.assignment_id), ("1", "2"))
        self.assertEqual(first.deadline, "2099-12-07T13:00:00+08:00")
        self.assertEqual(first.description, "Write one page.")
        self.assertEqual(first.submission_status, "not_submitted")
        self.assertEqual((second.assignment_type, second.submission_status), ("group", "unknown"))
        self.assertEqual(first.attachments[0].name, "brief.docx")

    def test_unreadable_individual_history_keeps_status_unknown(self):
        page = FakePage()
        history_path = "/api/activities/1/students/5/submission_list"
        page.routes[history_path] = {"list": [{"id": 22}]}
        with self.assertWarnsRegex(UserWarning, "did not identify draft or final"):
            first, _ = discover_assignments(page=page)
        self.assertEqual((first.assignment_type, first.submission_status), ("personal", "unknown"))

        def get(url):
            if url == BASE + history_path:
                return SimpleNamespace(ok=False, status=403)
            return page.get(url)

        with patch.object(page.request, "get", side_effect=get), self.assertWarnsRegex(
                UserWarning, "Submission status unknown for 1: iClass returned HTTP 403"):
            first, _ = discover_assignments(page=page)
        self.assertEqual(first.submission_status, "unknown")

    def test_todo_deadline_fills_missing_detail_and_mixed_ids_are_deduplicated(self):
        page = FakePage()
        page.routes["/api/todos"]["todo_list"] = [{
            "type": "homework", "id": "1", "course_name": "Fake course",
            "end_time": "2000-01-01T05:00:00Z",
        }]
        page.routes["/api/activities/1"].pop("end_time")
        first, second = discover_assignments(page=page)
        self.assertEqual((first.assignment_id, second.assignment_id), ("1", "2"))
        self.assertEqual(first.deadline, "2000-01-01T13:00:00+08:00")
        with TemporaryDirectory() as tmp, patch("builtins.print") as display:
            self.assertEqual(report_new(Path(tmp), [first]), "nothing_new")
            display.assert_not_called()

    def test_reports_each_new_assignment_once(self):
        assignments = discover_assignments(page=FakePage())
        with TemporaryDirectory() as tmp, patch("builtins.print"):
            self.assertEqual(report_new(Path(tmp), assignments), "2 new")
            self.assertEqual(report_new(Path(tmp), assignments), "nothing_new")
