"""Poll instructor-approved iClass assignments from one terminal until Ctrl+C."""

import argparse
import fcntl
import hashlib
import json
import os
import re
import sqlite3
import sys
import time
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal, Protocol
from urllib.parse import urljoin, urlsplit
from uuid import uuid4

from contracts import Assignment
from deliverable import draft_and_review, render_pdf
from main import FIXTURE
from monitor import (
    BASE, _read_assignment, discover_assignments, discover_with_saved_login,
    saved_login_page, signed_in_user, submission_history,
)
from planner import LMStudioClient, plan_assignment


def utcnow():
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class History:
    assignment_id: str
    outcome: Literal["found", "absent", "unknown"]
    filename: str = ""
    reference: str = ""


class SubmissionAdapter(Protocol):
    simulated: bool
    supports_upload: bool

    def discover(self) -> list[Assignment]: ...

    def upload(self, assignment: Assignment, pdf: Path) -> None:
        """Recheck the open form and deadline before the final submit action."""
        ...

    def history(self, assignment_id: str, filename: str) -> History:
        """Return absent only when the prior attempt definitively did not land."""
        ...


class LiveSubmissionError(RuntimeError):
    """An iClass error that is safe to show without request URLs or credentials."""


class RetryableUploadPreparationError(LiveSubmissionError):
    """iClass returned a transient error before the final submission request."""


def check_upload_preparation(status: int, action: str) -> None:
    if 200 <= status < 300:
        return
    message = f"iClass could not {action} (HTTP {status})."
    if status == 429 or 500 <= status < 600:
        raise RetryableUploadPreparationError(message)
    raise LiveSubmissionError(message)


class LiveIClass:
    simulated = False

    def discover(self) -> list[Assignment]:
        return discover_with_saved_login(todo_only=True)

    def __init__(self, *, submit: bool = False):
        self.supports_upload = submit

    def history(self, assignment_id: str, filename: str) -> History:
        if not self.supports_upload:
            return History(assignment_id, "unknown")
        with saved_login_page() as page:
            user_id = signed_in_user(page)
            entries = submission_history(page, user_id, assignment_id)
        for entry in entries:
            reference = entry.get("id")
            uploads = entry.get("uploads")
            if (entry.get("is_draft") is False
                    and type(reference) in {int, str} and str(reference).strip()
                    and isinstance(uploads, list)
                    and any(isinstance(item, dict) and item.get("name") == filename
                            for item in uploads)):
                return History(assignment_id, "found", filename, str(reference))
        # An empty history can be stale after an uncertain write.
        return History(assignment_id, "unknown")

    def upload(self, assignment: Assignment, pdf: Path) -> None:
        if not self.supports_upload:
            raise RuntimeError("Live submission requires --submit.")
        assignment_id = assignment.assignment_id
        headers = {"Origin": BASE, "Referer": f"{BASE}/"}
        data = pdf.read_bytes()
        with saved_login_page() as page:
            user_id = signed_in_user(page)
            if submission_history(page, user_id, assignment_id):
                raise LiveSubmissionError("The assignment already has a submission or draft.")
            reservation = page.request.post(
                f"{BASE}/api/uploads", headers=headers, max_redirects=0,
                data={"name": pdf.name, "size": len(data), "parent_type": None, "parent_id": 0,
                      "is_scorm": False, "is_wmpkg": False, "source": "",
                      "is_marked_attachment": False, "embed_material_type": ""},
            )
            check_upload_preparation(reservation.status, "reserve the upload")
            if reservation.status != 201:
                raise LiveSubmissionError(f"iClass returned an unexpected upload reservation (HTTP {reservation.status}).")
            info = reservation.json()
            upload_id = info["id"]
            upload_url = urljoin(BASE, info["upload_url"])
            destination = urlsplit(upload_url)
            if (type(upload_id) is not int or upload_id <= 0 or info.get("name") != pdf.name
                    or (destination.scheme, destination.netloc) != ("https", urlsplit(BASE).netloc)):
                raise LiveSubmissionError("Unrecognized iClass upload reservation.")
            transfer = page.request.put(
                upload_url, headers=headers, max_redirects=0,
                multipart={"file": {"name": pdf.name, "mimeType": "application/pdf", "buffer": data}},
            )
            check_upload_preparation(transfer.status, "transfer the PDF")

            fresh = _read_assignment(page, user_id, assignment_id, {"course": assignment.course})
            if eligibility(fresh) or source_id(fresh) != source_id(assignment):
                raise LiveSubmissionError("The assignment changed or is no longer open.")
            if submission_history(page, user_id, assignment_id):
                raise LiveSubmissionError("The assignment already has a submission or draft.")
            result = page.request.post(
                f"{BASE}/api/course/activities/{assignment_id}/submissions",
                headers=headers, max_redirects=0,
                data={"comment": "", "uploads": [upload_id], "slides": [], "is_draft": False,
                      "mode": "normal", "other_resources": [], "uploads_in_rich_text": []},
            )
            if result.status != 201:
                raise LiveSubmissionError(f"iClass did not acknowledge submission (HTTP {result.status}).")


class Rehearsal:
    simulated = True
    supports_upload = True

    def __init__(self):
        assignment, = discover_assignments(fixture_path=FIXTURE)
        self.assignment = replace(assignment, deadline=(utcnow() + timedelta(days=1)).isoformat())
        self.received = {}

    def discover(self):
        return [self.assignment]

    def upload(self, assignment, pdf):
        if assignment != self.assignment or eligibility(assignment):
            raise ValueError("The rehearsal assignment is no longer open.")
        self.received[assignment.assignment_id] = pdf.name
        self.assignment = replace(assignment, submission_status="submitted")

    def history(self, assignment_id, filename):
        received = self.received.get(assignment_id)
        if received == filename:
            return History(assignment_id, "found", received, "fixture-history-1")
        # A new process has no authoritative copy of the simulated server's history.
        return History(assignment_id, "unknown")


@dataclass(frozen=True)
class Job:
    assignment_id: str
    source: str
    phase: str
    detail: str = ""
    filename: str = ""
    sha256: str = ""
    attempts: int = 0
    receipt: str = ""
    confirmed_at: str = ""
    course_id: str = ""


@contextmanager
def open_state(directory):
    directory.mkdir(parents=True, mode=0o700, exist_ok=True)
    if directory.stat().st_mode & 0o077:
        raise ValueError(f"State directory must be private. Set permissions to 700 on {directory}.")
    lock = os.open(directory, os.O_RDONLY)
    try:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("Another unattended process is using this state directory.") from None
        with closing(sqlite3.connect(directory / "state.sqlite3")) as db:
            db.row_factory = sqlite3.Row
            db.execute("""CREATE TABLE IF NOT EXISTS jobs (
                assignment_id TEXT PRIMARY KEY, source TEXT NOT NULL, phase TEXT NOT NULL
                    CHECK (phase IN ('paused','prepared','checking','simulated','verified')),
                detail TEXT NOT NULL, filename TEXT NOT NULL, sha256 TEXT NOT NULL,
                attempts INTEGER NOT NULL, receipt TEXT NOT NULL, confirmed_at TEXT NOT NULL,
                course_id TEXT NOT NULL DEFAULT ''
            )""")
            if "course_id" not in {row["name"] for row in db.execute("PRAGMA table_info(jobs)")}:
                db.execute("ALTER TABLE jobs ADD COLUMN course_id TEXT NOT NULL DEFAULT ''")
            yield db
    finally:
        os.close(lock)


def save(db, job):
    with db:
        db.execute("""INSERT OR REPLACE INTO jobs
            (assignment_id,source,phase,detail,filename,sha256,attempts,receipt,confirmed_at,course_id)
            VALUES (:assignment_id,:source,:phase,:detail,:filename,:sha256,:attempts,:receipt,:confirmed_at,:course_id)""",
                   asdict(job))


def assignment_course_id(item):
    match = re.fullmatch(re.escape(BASE) + r"/course/([0-9]+)/learning-activity#/([0-9]+)", item.url)
    if match and match[2] == item.assignment_id:
        return match[1]
    return ""


def approved_course(db, adapter, *, choose_again=False):
    db.execute("CREATE TABLE IF NOT EXISTS settings (name TEXT PRIMARY KEY, value TEXT NOT NULL)")
    saved = db.execute("SELECT value FROM settings WHERE name='approved_course'").fetchone()
    if saved and not choose_again:
        return saved["value"]
    if not sys.stdin.isatty():
        raise ValueError("First-time setup needs a terminal. Run python unattended.py there to choose the test course.")

    courses = {}
    for item in adapter.discover():
        course_id = assignment_course_id(item)
        if course_id:
            courses[course_id] = item.course
    if not courses:
        raise ValueError("No courses with assignments on your iClass To-Do list. Ask the instructor to post a test assignment.")

    options = sorted(courses, key=lambda course_id: (courses[course_id].casefold(), course_id))
    print("Choose the test course your instructor approved for automatic submission.")
    for number, course_id in enumerate(options, 1):
        print(f"{number}. {courses[course_id]} (course {course_id})")
    try:
        choice = int(input("Course number (Enter to cancel): "))
    except (EOFError, ValueError):
        raise ValueError("Course setup cancelled. No submissions were made.") from None
    if not 1 <= choice <= len(options):
        raise ValueError("Choose a number from the list. No submissions were made.")
    course_id = options[choice - 1]
    with db:
        db.execute("INSERT OR REPLACE INTO settings VALUES ('approved_course', ?)", (course_id,))
    return course_id


def eligibility(item):
    if item is None:
        return "Assignment unavailable from discovery."
    if item.assignment_type == "group":
        return "Group assignment. Automatic submission supports individual assignments only."
    if item.assignment_type != "personal":
        return "iClass did not confirm whether this is an individual assignment."
    if item.submission_status == "unknown":
        return "iClass did not confirm the submission status. Will recheck on the next poll."
    if item.submission_status != "not_submitted":
        return f"Submission status is {item.submission_status}."
    try:
        deadline = datetime.fromisoformat(item.deadline.replace("Z", "+00:00"))
        if deadline.utcoffset() is None:
            raise ValueError
    except (AttributeError, TypeError, ValueError):
        return "A deadline with a time zone is required."
    if deadline <= utcnow():
        return "The deadline has passed."
    return ""


def source_id(item):
    # Rebuild drafts prepared before the unattended mode switched to local-only drafting.
    fields = ["local-qwen", item.course, item.url, item.title, item.description, item.assignment_type,
              [asdict(attachment) for attachment in item.attachments]]
    return hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()


class NeedsInput(ValueError):
    pass


def reviewed_draft(item, *, simulated):
    if item.attachments or not item.description.strip():
        raise NeedsInput("Provide full instructions in iClass text for this pilot.")
    client = None if simulated else LMStudioClient.from_env(local_only=True)
    plan = plan_assignment(item, fixture_mode=simulated, client=client)
    if plan.missing_inputs:
        raise NeedsInput(", ".join(plan.missing_inputs))
    if plan.deliverable_format != "pdf":
        raise NeedsInput("The assignment must specify PDF as its deliverable.")

    draft, review = draft_and_review(item, plan, client=client)
    if review.status != "ready":
        raise NeedsInput(f"{review.status}: {', '.join(review.issues)}")
    return draft


def process(db, directory, adapter, assignment_id, item):
    row = db.execute("SELECT * FROM jobs WHERE assignment_id=?", (assignment_id,)).fetchone()
    job = Job(**dict(row)) if row else None
    if job and job.course_id and item and assignment_course_id(item) != job.course_id:
        return "The saved assignment belongs to a different course. Inspect its history."
    if job and not job.course_id and item and job.source == source_id(item):
        course_id = assignment_course_id(item)
        if course_id:
            job = replace(job, course_id=course_id)
            save(db, job)
    if job and job.phase in {"verified", "simulated"}:
        return f"{job.phase.upper()} {job.filename} ({job.receipt})"

    def reconcile(detail=""):
        history = adapter.history(assignment_id, job.filename)
        if history.assignment_id == assignment_id:
            if (history.outcome == "found" and history.filename == job.filename
                    and history.reference.strip()):
                phase = "simulated" if adapter.simulated else "verified"
                save(db, replace(job, phase=phase, receipt=history.reference,
                                 confirmed_at=utcnow().isoformat()))
                return f"{phase.upper()} {job.filename} ({history.reference})"
            if history.outcome == "absent":
                return ""
        return f"{detail}Check iClass history for {job.filename}. Upload outcome is unclear."

    if job and job.phase == "checking":
        result = reconcile()
        if result:
            return result
        if job.attempts >= 2:
            return "Two attempts confirmed absent. Inspect the assignment before further action."

    reason = eligibility(item)
    if reason:
        return reason
    source = source_id(item)
    if job and job.phase == "checking" and job.source != source:
        return "Assignment instructions changed after an upload attempt. Inspect the assignment."
    if job and job.source == source and job.phase == "paused":
        return f"PAUSED {job.detail}"
    if not job or job.source != source:
        try:
            draft = reviewed_draft(item, simulated=adapter.simulated)
            filename = f"reviewed-{uuid4().hex}.pdf"
            try:
                pdf = render_pdf(draft, directory / filename)
            except ValueError as error:
                raise NeedsInput(str(error)) from error
        except NeedsInput as error:
            save(db, Job(assignment_id, source, "paused", detail=str(error),
                         course_id=assignment_course_id(item)))
            return f"PAUSED {error}"
        job = Job(assignment_id, source, "prepared", filename=pdf.name,
                  sha256=hashlib.sha256(pdf.read_bytes()).hexdigest(),
                  course_id=assignment_course_id(item))
        save(db, job)
    if not adapter.supports_upload:
        return f"REVIEWED {job.filename}. Add --submit to enable live submission."
    pdf = directory / job.filename
    if not pdf.is_file() or hashlib.sha256(pdf.read_bytes()).hexdigest() != job.sha256:
        return "Reviewed PDF is missing or changed. Restore it before submitting."
    fresh = next((a for a in adapter.discover() if a.assignment_id == assignment_id), None)
    reason = eligibility(fresh)
    if reason:
        return reason
    if source_id(fresh) != job.source:
        return "Assignment instructions changed. Recheck on the next poll."

    prepared = replace(job, phase="prepared")
    job = replace(job, phase="checking", attempts=job.attempts + 1)
    save(db, job)  # Commit before the first action that can reach the submission form.
    detail = ""
    try:
        adapter.upload(fresh, pdf)
    except RetryableUploadPreparationError as error:
        save(db, prepared)
        return f"{error} Will retry on the next poll."
    except LiveSubmissionError as error:
        detail = f"{error} "
    except Exception:
        # A timeout can happen after the LMS has accepted the submission.
        pass
    return reconcile(detail) or "Upload absent from completed history. Recheck before retrying."


def poll(db, directory, adapter, approved, *, course_id=None):
    assignments = {item.assignment_id: item for item in adapter.discover()}
    if course_id:
        scoped = {item.assignment_id for item in assignments.values()
                  if assignment_course_id(item) == course_id}
        # A submission can disappear from the feed before its receipt is visible.
        tracked = db.execute("""SELECT assignment_id FROM jobs WHERE course_id=?
                                AND phase IN ('prepared','checking','verified')""", (course_id,))
        scoped.update(row["assignment_id"] for row in tracked if row["assignment_id"] not in assignments)
        approved = approved & scoped if approved else scoped
    results = {}
    for assignment_id in sorted(approved):
        try:
            results[assignment_id] = process(db, directory, adapter, assignment_id,
                                             assignments.get(assignment_id))
        except sqlite3.Error:
            raise
        except Exception as error:
            results[assignment_id] = f"Check failed: {error}"
        print(f"{assignment_id}: {results[assignment_id]}", flush=True)
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--approve", action="append", default=[], metavar="ID",
                        help="an instructor-approved individual iClass test assignment (repeatable)")
    parser.add_argument("--submit", action="store_true", help="submit reviewed PDFs to real iClass")
    parser.add_argument("--choose-course", action="store_true", help="replace the saved test course")
    parser.add_argument("--rehearse", action="store_true", help="use synthetic data and a mock LMS")
    parser.add_argument("--once", action="store_true", help="perform one poll and exit")
    parser.add_argument("--interval", type=int, default=300, metavar="SECONDS")
    parser.add_argument("--state-dir", type=Path, default=Path.home() / ".iclass-unattended",
                        help="parent directory for separate live and rehearsal records")
    args = parser.parse_args()
    course_id = None
    if args.interval < 1:
        parser.error("--interval must be positive")
    if args.choose_course and (args.rehearse or args.approve):
        parser.error("--choose-course is for automatic live mode")
    if args.rehearse:
        if args.approve or args.submit:
            parser.error("--rehearse uses only its own synthetic assignment and local fixtures")
        approved, adapter = {"demo-001"}, Rehearsal()
    else:
        course_id = None if args.choose_course else os.environ.get("ICLASS_APPROVED_COURSE_ID")
        if course_id is not None and not re.fullmatch(r"[0-9]+", course_id):
            parser.error("ICLASS_APPROVED_COURSE_ID must be a numeric iClass course ID")
        approved = set(args.approve)
        if any(not value.strip() for value in approved):
            parser.error("--approve requires an activity ID")
        if args.submit and not all(value.isascii() and value.isdecimal() for value in approved):
            parser.error("--submit requires numeric iClass activity IDs")
        adapter = LiveIClass(submit=args.submit or not approved)
    directory = args.state_dir / ("rehearsal" if adapter.simulated else "live")
    print(f"State and reviewed PDFs: {directory}", flush=True)
    try:
        with open_state(directory) as db:
            if not adapter.simulated and not approved and not course_id:
                course_id = approved_course(db, adapter, choose_again=args.choose_course)
            if course_id:
                action = "Live submission enabled" if adapter.supports_upload else "Prepare PDFs only"
                print(f"{action} for approved iClass course {course_id}.", flush=True)
            while True:
                try:
                    poll(db, directory, adapter, approved, course_id=course_id)
                except sqlite3.Error:
                    raise
                except Exception as error:
                    if args.once:
                        raise
                    print(f"Poll failed: {error}", flush=True)
                if args.once:
                    break
                time.sleep(args.interval)
    except KeyboardInterrupt:
        print("Stopped.")
    except (OSError, RuntimeError, ValueError, sqlite3.Error) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
