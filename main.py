"""Run the iClass demo offline or with a manual ChatGPT drafting handoff."""

import argparse
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

from contracts import Assignment, Plan, Receipt
from deliverable import draft_assignment, draft_assignment_in_browser, render_pdf
from monitor import discover_assignments, discover_with_saved_login
from planner import plan_assignment, review_draft
from submit import submit_assignment

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "assignment_demo.json"


def run_demo(
    output_dir: Path,
    approve: Callable[[Assignment, Path], bool] | None = None,
    *,
    chatgpt_handoff: bool = False,
    lm_studio: bool = False,
) -> Receipt | None:
    """Run the demo and return no receipt if the approval callback declines."""
    assignment, = discover_assignments(fixture_path=FIXTURE)
    plan = _make_plan(assignment, fixture_mode=not lm_studio)
    if plan.deliverable_format != "pdf":
        raise ValueError(f"Unsupported deliverable format: {plan.deliverable_format}")
    draft = _draft_and_review(
        assignment, plan, chatgpt_handoff=chatgpt_handoff, fixture_mode=not lm_studio
    )
    artifact_path = render_pdf(draft, output_dir / f"{assignment.assignment_id}.pdf", max_pages=1)
    if approve is not None and not approve(assignment, artifact_path):
        return None
    return submit_assignment(assignment, artifact_path)


def _make_plan(assignment: Assignment, *, fixture_mode: bool) -> Plan:
    plan = plan_assignment(assignment, fixture_mode=fixture_mode)
    if plan.missing_inputs:
        raise ValueError(f"Missing required inputs: {', '.join(plan.missing_inputs)}")
    return plan


def _draft_and_review(
    assignment: Assignment, plan: Plan, *, chatgpt_handoff: bool, fixture_mode: bool
) -> str:
    if chatgpt_handoff:
        draft = draft_assignment_in_browser(assignment, plan, supplied_inputs={})
    else:
        draft = draft_assignment(assignment, plan, supplied_inputs={}, fixture_mode=True)

    review = review_draft(assignment, plan, draft, fixture_mode=fixture_mode)
    if chatgpt_handoff and review.status == "needs_revision":
        draft = draft_assignment_in_browser(
            assignment, plan, supplied_inputs={"Previous draft": draft},
            revision_notes=review.issues,
        )
        review = review_draft(assignment, plan, draft, fixture_mode=fixture_mode)
    if review.status != "ready":
        raise ValueError(f"Review status {review.status}: {', '.join(review.issues)}")
    return draft


def _choose_iclass_assignment() -> Assignment:
    now = datetime.now(timezone.utc)
    eligible = [
        item for item in discover_with_saved_login()
        if item.submission_status != "submitted"
        and (item.deadline is None or datetime.fromisoformat(item.deadline) > now)
    ]
    if not eligible:
        raise ValueError("No open iClass assignments found.")
    for index, item in enumerate(eligible, 1):
        print(f"{index}. {item.course} / {item.title}")
        print(f"   Deadline: {item.deadline or 'unknown'}, status: {item.submission_status}")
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
    plan = _make_plan(assignment, fixture_mode=False)
    print("Qwen's checklist:")
    for requirement in plan.requirements:
        print(f"- {requirement}")
    draft = _draft_and_review(assignment, plan, chatgpt_handoff=True, fixture_mode=False)
    print(f"\nReviewed draft for {assignment.title}\n")
    print(draft)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output-dir", type=Path, default=Path("artifacts"),
        help="PDF output directory for the fixture demo.",
    )
    parser.add_argument(
        "--iclass", action="store_true",
        help="Choose a real iClass assignment, plan with LM Studio, and draft with ChatGPT.",
    )
    parser.add_argument(
        "--chatgpt-handoff",
        action="store_true",
        help="Open ChatGPT and accept pasted draft text for the synthetic assignment.",
    )
    parser.add_argument(
        "--lm-studio",
        action="store_true",
        help="Use LM Studio for planning and review.",
    )
    args = parser.parse_args()
    try:
        if args.iclass:
            run_iclass_demo()
            return
        receipt = run_demo(
            args.output_dir, chatgpt_handoff=args.chatgpt_handoff, lm_studio=args.lm_studio
        )
    except (RuntimeError, ValueError) as exc:
        parser.exit(1, f"{exc}\n")

    if receipt is None:
        return

    print(f"{receipt.status.upper()} receipt for {receipt.assignment_id}")
    print(f"PDF: {receipt.artifact_path}")


if __name__ == "__main__":
    main()
