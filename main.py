"""Run the iClass demo with offline fixtures or local Qwen."""

import argparse
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

from contracts import Assignment, Plan, Receipt
from deliverable import draft_and_review, render_pdf
from monitor import discover_assignments, discover_with_saved_login
from planner import LMStudioClient, ModelClient, plan_assignment
from submit import submit_assignment

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "assignment_demo.json"


def run_demo(
    output_dir: Path,
    approve: Callable[[Assignment, Path], bool] | None = None,
    *,
    lm_studio: bool = False,
) -> Receipt | None:
    """Run the demo and return no receipt if the approval callback declines."""
    (assignment,) = discover_assignments(fixture_path=FIXTURE)
    client = LMStudioClient.from_env(local_only=True) if lm_studio else None
    if client is not None:
        print(f"Planning with local Qwen for {assignment.title}...", flush=True)
    plan = _make_plan(assignment, client=client)
    if plan.deliverable_format != "pdf":
        raise ValueError(f"Unsupported deliverable format: {plan.deliverable_format}")
    draft = _reviewed_text(assignment, plan, client=client, draft_max_tokens=768)
    artifact_path = render_pdf(
        draft, output_dir / f"{assignment.assignment_id}.pdf", max_pages=1
    )
    if approve is not None and not approve(assignment, artifact_path):
        return None
    return submit_assignment(assignment, artifact_path)


def _make_plan(assignment: Assignment, *, client: ModelClient | None) -> Plan:
    plan = plan_assignment(assignment, client=client)
    if plan.missing_inputs:
        raise ValueError(f"Missing required inputs: {', '.join(plan.missing_inputs)}")
    return plan


def _reviewed_text(
    assignment: Assignment,
    plan: Plan,
    *,
    client: ModelClient | None,
    draft_max_tokens: int,
) -> str:
    def report_progress(message: str) -> None:
        print(message, flush=True)

    if client is not None:
        print("Qwen's checklist:")
        for requirement in plan.requirements:
            print(f"- {requirement}")
    draft, review = draft_and_review(
        assignment,
        plan,
        client=client,
        draft_max_tokens=draft_max_tokens,
        report_progress=report_progress if client is not None else None,
    )
    if review.status != "ready":
        raise ValueError(f"Review status {review.status}: {', '.join(review.issues)}")
    return draft


def _choose_iclass_assignment() -> Assignment:
    now = datetime.now(timezone.utc)
    eligible = [
        item
        for item in discover_with_saved_login()
        if item.submission_status != "submitted"
        and (item.deadline is None or datetime.fromisoformat(item.deadline) > now)
    ]
    if not eligible:
        raise ValueError("No open iClass assignments found.")
    for index, item in enumerate(eligible, 1):
        print(f"{index}. {item.course} / {item.title}")
        print(
            f"   Deadline: {item.deadline or 'unknown'}, status: {item.submission_status}"
        )
    try:
        choice = int(input("Choose an assignment by number: "))
    except (EOFError, ValueError) as exc:
        raise ValueError("Enter an assignment number from the list.") from exc
    if not 1 <= choice <= len(eligible):
        raise ValueError("Enter an assignment number from the list.")
    return eligible[choice - 1]


def run_iclass_demo() -> None:
    assignment = _choose_iclass_assignment()
    print(f"Planning with LM Studio for {assignment.title}...", flush=True)
    client = LMStudioClient.from_env(local_only=True)
    plan = _make_plan(assignment, client=client)
    draft = _reviewed_text(assignment, plan, client=client, draft_max_tokens=1200)
    print(f"\nReviewed draft for {assignment.title}\n")
    print(draft)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("artifacts"),
        help="PDF output directory for the fixture demo.",
    )
    parser.add_argument(
        "--iclass",
        action="store_true",
        help="Choose a real iClass assignment and use local Qwen to draft and review.",
    )
    parser.add_argument(
        "--lm-studio",
        "--lmstudio",
        action="store_true",
        help="Use local Qwen for planning, drafting, and review.",
    )
    args = parser.parse_args()
    try:
        if args.iclass:
            run_iclass_demo()
            return
        receipt = run_demo(args.output_dir, lm_studio=args.lm_studio)
    except (RuntimeError, ValueError) as exc:
        parser.exit(1, f"{exc}\n")

    if receipt is None:
        return

    print(f"{receipt.status.upper()} receipt for {receipt.assignment_id}")
    print(f"PDF: {receipt.artifact_path}")


if __name__ == "__main__":
    main()
