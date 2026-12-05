"""Check for new assignments every hour and ask before submitting."""

import argparse
import json
import time
from datetime import datetime, timezone
from pathlib import Path

from contracts import Assignment
from main import FIXTURE, run_demo
from monitor import discover_assignments, discover_with_saved_login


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
    done = json.loads(state.read_text(encoding="utf-8")) if state.exists() else []

    # shortcut: one fixture assignment; loop over all once live discovery exists.
    assignment, = discover_assignments(fixture_path=FIXTURE)
    if assignment.submission_status == "submitted" or assignment.assignment_id in done:
        return "nothing_new"

    receipt = run_demo(output_dir, approve)
    if receipt is None:
        return "declined"  # not remembered, so the next check asks again

    state.write_text(json.dumps([*done, receipt.assignment_id]), encoding="utf-8")
    return receipt.status


def report_new(output_dir: Path, assignments: list[Assignment]) -> str:
    """Print open assignments not seen before. Live mode only reports; it never submits."""
    state = output_dir / "watch_seen.json"
    seen = json.loads(state.read_text(encoding="utf-8")) if state.exists() else []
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
    output_dir.mkdir(parents=True, exist_ok=True)
    state.write_text(json.dumps([*seen, *(item.assignment_id for item in new)]), encoding="utf-8")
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
        except Exception as error:
            if once:
                raise
            print(f"Check failed, will retry: {error}", flush=True)
        if once:
            return
        time.sleep(3600)


if __name__ == "__main__":
    main()
