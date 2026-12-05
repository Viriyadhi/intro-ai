"""Run the iClass demo offline or with a manual ChatGPT drafting handoff."""

import argparse
from collections.abc import Callable
from pathlib import Path

from contracts import Assignment, Receipt
from deliverable import draft_assignment, draft_assignment_in_browser, render_pdf
from monitor import discover_assignments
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
    plan = plan_assignment(assignment, fixture_mode=not lm_studio)
    if plan.missing_inputs:
        raise ValueError(f"Missing required inputs: {', '.join(plan.missing_inputs)}")
    if plan.deliverable_format != "pdf":
        raise ValueError(f"Unsupported deliverable format: {plan.deliverable_format}")

    if chatgpt_handoff:
        draft = draft_assignment_in_browser(assignment, plan, supplied_inputs={})
    else:
        draft = draft_assignment(assignment, plan, supplied_inputs={}, fixture_mode=True)

    review = review_draft(assignment, plan, draft, fixture_mode=not lm_studio)
    if chatgpt_handoff and review.status == "needs_revision":
        draft = draft_assignment_in_browser(
            assignment, plan, supplied_inputs={"Previous draft": draft},
            revision_notes=review.issues,
        )
        review = review_draft(assignment, plan, draft, fixture_mode=not lm_studio)
    if review.status != "ready":
        raise ValueError(f"Review status {review.status}: {', '.join(review.issues)}")

    artifact_path = render_pdf(draft, output_dir / f"{assignment.assignment_id}.pdf", max_pages=1)
    if approve is not None and not approve(assignment, artifact_path):
        return None
    return submit_assignment(assignment, artifact_path)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=Path("artifacts"))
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
