"""Run the offline iClass starter demo."""

import argparse
from collections.abc import Callable
from pathlib import Path

from contracts import Assignment, Receipt
from deliverable import draft_assignment, render_pdf
from monitor import discover_assignments
from planner import plan_assignment, review_draft
from submit import submit_assignment

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "assignment_demo.json"


def run_demo(
    output_dir: Path, approve: Callable[[Assignment, Path], bool] | None = None
) -> Receipt | None:
    """Run the pipeline. Return None if approve refuses the submission."""
    assignment, = discover_assignments(fixture_path=FIXTURE)
    plan = plan_assignment(assignment, fixture_mode=True)
    if plan.missing_inputs:
        raise ValueError(f"Missing required inputs: {', '.join(plan.missing_inputs)}")
    if plan.deliverable_format != "pdf":
        raise ValueError(f"Unsupported deliverable format: {plan.deliverable_format}")

    draft = draft_assignment(assignment, plan, supplied_inputs={}, fixture_mode=True)
    review = review_draft(assignment, plan, draft, fixture_mode=True)
    if review.status != "ready":
        raise ValueError(f"Review status {review.status}: {', '.join(review.issues)}")

    artifact_path = render_pdf(draft, output_dir / f"{assignment.assignment_id}.pdf")
    if approve is not None and not approve(assignment, artifact_path):
        return None
    return submit_assignment(assignment, artifact_path)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=Path("artifacts"))
    args = parser.parse_args()
    receipt = run_demo(args.output_dir)

    print(f"{receipt.status.upper()} receipt for {receipt.assignment_id}")
    print(f"PDF: {receipt.artifact_path}")


if __name__ == "__main__":
    main()
