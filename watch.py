"""Check for new assignments every hour and ask before submitting."""

import argparse
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile

from contracts import Assignment
from main import FIXTURE, run_demo
from monitor import discover_assignments, discover_with_saved_login


class WatchStateError(RuntimeError):
    """Stored assignment IDs need operator recovery."""


def _read_ids(path: Path) -> list[str]:
    try:
        ids = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(ids, list) and all(isinstance(item, str) for item in ids):
            return ids
    except FileNotFoundError:
        return []
    except (json.JSONDecodeError, UnicodeDecodeError):
        pass
    raise WatchStateError(
        f"Invalid watcher state in {path}. Restore a valid backup or move the file aside "
        "to start with empty history."
    )


def _write_ids(path: Path, ids: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    file = NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False)
    temporary = Path(file.name)
    try:
        with file:
            json.dump(ids, file)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def ask_permission(assignment: Assignment, artifact_path: Path) -> bool:
    """Allow submission only when the operator types yes."""
    print(f"{assignment.title} (deadline: {assignment.deadline or 'unknown'})\n{artifact_path}")
    try:
        # shortcut: waiting for an answer pauses hourly checks; revisit for unattended runs.
        return input("Allow submission? (yes/no): ").strip().lower() == "yes"
    except EOFError:
        return False


def check_once(output_dir: Path, approve=ask_permission) -> str:
    """Return 'nothing_new', 'declined' or the receipt status."""
    state = output_dir / "watch_state.json"
    done = _read_ids(state)

    # shortcut: one fixture assignment; loop over all once live discovery exists.
    assignment, = discover_assignments(fixture_path=FIXTURE)
    if assignment.submission_status == "submitted" or assignment.assignment_id in done:
        return "nothing_new"

    receipt = run_demo(output_dir, approve)
    if receipt is None:
        return "declined"  # not remembered, so the next check asks again

    _write_ids(state, [*done, receipt.assignment_id])
    return receipt.status


def report_new(output_dir: Path, assignments: list[Assignment]) -> str:
    """Print open assignments not seen before. Live mode only reports; it never submits."""
    state = output_dir / "watch_seen.json"
    seen = _read_ids(state)
    now = datetime.now(timezone.utc)
    new = [
        item
        for item in assignments
        if item.assignment_id not in seen
        and item.submission_status != "submitted"
        and (item.deadline is None or datetime.fromisoformat(item.deadline) > now)
    ]
    for item in new:
        print(
            f"NEW [{item.course}] {item.title}\n"
            f"  deadline: {item.deadline or 'unknown'}, status: {item.submission_status}\n"
            f"  {item.url}"
        )
    if not new:
        return "nothing_new"
    _write_ids(state, [*seen, *(item.assignment_id for item in new)])
    return f"{len(new)} new"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true", help="check one time and exit")
    parser.add_argument("--live", action="store_true", help="report new iClass assignments")
    args = parser.parse_args()
    once = args.once
    output_dir = Path("artifacts")

    while True:
        try:
            if args.live:
                result = report_new(output_dir, discover_with_saved_login())
            else:
                result = check_once(output_dir)
            print(f"{time.strftime('%H:%M')} {result}", flush=True)
        except WatchStateError as error:
            parser.exit(1, f"{error}\n")
        except Exception as error:
            if once:
                raise
            print(f"Check failed, will retry: {error}", flush=True)
        if once:
            return
        time.sleep(3600)


if __name__ == "__main__":
    main()
