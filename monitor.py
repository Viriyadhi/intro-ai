"""Fais owns assignment discovery."""

import argparse
import json
import re
import warnings
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import TYPE_CHECKING

from contracts import Assignment, Attachment

if TYPE_CHECKING:
    from playwright.sync_api import Page

BASE = "https://iclass.tku.edu.tw"
HOME = f"{BASE}/user/index#/"
STATE_FILE = Path.home() / ".iclass_state.json"  # session cookies: keep outside the repo
TAIWAN = timezone(timedelta(hours=8))


def discover_assignments(
    *,
    fixture_path: Path | None = None,
    page: "Page | None" = None,
    download_dir: Path | None = None,
) -> list[Assignment]:
    """Use either the fixture path or an authenticated page and download directory."""
    if fixture_path is None:
        if page is None:
            raise ValueError("Live discovery needs a logged-in page.")
        # Live discovery lists attachment names without downloading files.
        return _discover_live(page)
    if page is not None or download_dir is not None:
        raise ValueError("Fixture discovery takes only fixture_path.")

    record = json.loads(fixture_path.read_text(encoding="utf-8"))
    record["attachments"] = tuple(Attachment(**item) for item in record["attachments"])
    return [Assignment(**record)]


def signed_in_user(page: "Page") -> str:
    try:
        with page.expect_request(re.compile(r"/ntf/users/\d+/notifications")) as seen:
            page.goto(HOME)
        return re.search(r"/ntf/users/(\d+)/", seen.value.url).group(1)
    except Exception as error:
        raise RuntimeError("Could not open iClass. Run: python monitor.py --login") from error


def _notification_homework(page: "Page", user_id: str) -> dict[str, dict]:
    found: dict[str, dict] = {}
    offset, total = 0, 1
    while offset < total:
        batch = _get(
            page,
            f"/ntf/users/{user_id}/notifications?offset={offset}&limit=100"
            "&removed=only_mobile&additionalFields=total_count",
        )
        for item in batch["notifications"]:
            if item["type"].startswith("homework"):
                payload = item["payload"]
                found[str(payload["homework_id"])] = {"course": payload["course_name"]}
        if not batch["notifications"]:
            break
        offset += len(batch["notifications"])
        total = batch["total_count"]
    return found


def _discover_live(page: "Page", *, todo_only: bool = False) -> list[Assignment]:
    """Read homework details from iClass (GET only)."""
    user_id = signed_in_user(page)
    found = {} if todo_only else _notification_homework(page, user_id)
    for todo in _get(page, "/api/todos")["todo_list"]:
        if todo["type"] == "homework":
            found[str(todo["id"])] = {"course": todo["course_name"], "end_time": todo.get("end_time")}

    assignments = []
    for activity_id, ref in found.items():
        try:
            assignments.append(_read_assignment(page, user_id, activity_id, ref))
        except Exception as error:  # one unreadable assignment must not hide the others
            warnings.warn(f"Skipped assignment {activity_id}: {error}")
    return assignments


def _get(page: "Page", path: str) -> dict:
    response = page.request.get(BASE + path)
    if not response.ok:
        raise RuntimeError(f"iClass returned HTTP {response.status}")
    return response.json()


def submission_history(page: "Page", user_id: str, activity_id: str) -> list[dict]:
    submissions = _get(page, f"/api/activities/{activity_id}/students/{user_id}/submission_list")["list"]
    if not isinstance(submissions, list) or not all(isinstance(row, dict) for row in submissions):
        raise ValueError("Unrecognized iClass submission history.")
    return submissions


def _read_assignment(page: "Page", user_id: str, activity_id: str, ref: dict) -> Assignment:
    detail = _get(page, f"/api/activities/{activity_id}")
    end = detail.get("end_time")
    if end and ref.get("end_time") and ref["end_time"] != end:
        warnings.warn(
            f"Deadline disagreement for {activity_id}: to-do {ref['end_time']}, detail {end}"
        )
    by_group = detail.get("submit_by_group")
    assignment_type = "group" if by_group is True else "personal" if by_group is False else "unknown"

    status = "unknown"
    # Group submission status requires a group ID.
    if assignment_type == "personal":
        try:
            submissions = submission_history(page, user_id, activity_id)
            if any(item.get("is_draft") is False for item in submissions):
                status = "submitted"
            elif all(item.get("is_draft") is True for item in submissions):
                status = "not_submitted"
            else:
                raise ValueError("iClass history did not identify draft or final submissions.")
        except Exception as error:
            warnings.warn(f"Submission status unknown for {activity_id}: {error}")

    return Assignment(
        assignment_id=activity_id,
        course=ref["course"],
        title=detail["title"],
        url=f"{BASE}/course/{detail['course_id']}/learning-activity#/{activity_id}",
        deadline=_taiwan_time(end or ref.get("end_time")),
        description=_plain_text((detail.get("data") or {}).get("description") or ""),
        assignment_type=assignment_type,
        submission_status=status,
        attachments=tuple(Attachment(name=item["name"]) for item in detail.get("uploads") or ()),
    )


def _taiwan_time(value: str | None) -> str | None:
    if not value:
        return None
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(TAIWAN).isoformat()


def _plain_text(html: str) -> str:
    parts: list[str] = []
    parser = HTMLParser()
    parser.handle_data = parts.append

    def break_line(tag: str, *_) -> None:
        if tag in {"p", "br", "div", "li", "tr", "td", "h1", "h2", "h3"}:
            parts.append(" ")

    parser.handle_starttag = parser.handle_endtag = break_line
    parser.feed(html)
    parser.close()
    return " ".join("".join(parts).split())


def login() -> None:
    """Open a browser for the student to sign in, then save the session."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=False)
        context = browser.new_context()
        context.new_page().goto(HOME)
        input("Sign in in the browser. When your iClass home page appears, press Enter here. ")
        STATE_FILE.touch(mode=0o600)
        context.storage_state(path=STATE_FILE)
        browser.close()
    print(f"Session saved to {STATE_FILE}")


@contextmanager
def saved_login_page():
    if not STATE_FILE.exists():
        raise RuntimeError("No saved session. Run: python monitor.py --login")
    try:
        from playwright.sync_api import sync_playwright
    except ModuleNotFoundError as exc:
        raise RuntimeError("Install Playwright with python -m pip install playwright.") from exc
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            yield browser.new_context(storage_state=STATE_FILE).new_page()
        finally:
            browser.close()


def discover_with_saved_login(*, todo_only: bool = False) -> list[Assignment]:
    with saved_login_page() as page:
        return _discover_live(page, todo_only=todo_only)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Save an iClass session for read-only discovery.")
    parser.add_argument("--login", action="store_true", help="Open Chromium to sign in to iClass.")
    if not parser.parse_args().login:
        parser.error("specify --login to save a session")
    login()
