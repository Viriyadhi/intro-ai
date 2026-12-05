"""Run the iClass demo offline or with a manual ChatGPT drafting handoff."""

import argparse
import webbrowser
from collections.abc import Callable
from pathlib import Path

from contracts import Assignment, Plan, Receipt
from deliverable import draft_assignment, render_pdf
from monitor import discover_assignments
from planner import plan_assignment, review_draft
from submit import submit_assignment

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "assignment_demo.json"
CHATGPT_URL = "https://chatgpt.com/"


def _draft_prompt(assignment: Assignment, plan: Plan) -> str:
    requirements = "\n".join(f"- {requirement}" for requirement in plan.requirements)
    return (
        "Write a draft that follows the assignment instructions and checklist below. "
        "Return only the draft in plain text, with no Markdown formatting. "
        "Use only the information provided for any facts about the student.\n\n"
        f"Assignment: {assignment.title}\n"
        f"Instructions:\n{assignment.description}\n\n"
        f"Checklist:\n{requirements}"
    )


def _request_chatgpt_draft(prompt: str) -> str:
    print("\nCopy this prompt into a new ChatGPT chat and send it:\n", flush=True)
    print(prompt, flush=True)
    try:
        opened = webbrowser.open(CHATGPT_URL, new=2)
    except (OSError, webbrowser.Error):
        opened = False
    if not opened:
        print(f"Open {CHATGPT_URL} manually to continue.")

    print("\nPaste the reply, then enter .done on a line by itself.", flush=True)
    lines = []
    try:
        while (line := input()) != ".done":
            lines.append(line)
    except EOFError as exc:
        raise ValueError("Draft input ended before .done.") from exc

    draft = "\n".join(lines).strip()
    if not draft:
        raise ValueError("No draft text was pasted.")
    return draft + "\n"


def run_demo(
    output_dir: Path,
    approve: Callable[[Assignment, Path], bool] | None = None,
    *,
    chatgpt_handoff: bool = False,
) -> Receipt | None:
    """Run the demo and return no receipt if the approval callback declines."""
    assignment, = discover_assignments(fixture_path=FIXTURE)
    plan = plan_assignment(assignment, fixture_mode=True)
    if plan.missing_inputs:
        raise ValueError(f"Missing required inputs: {', '.join(plan.missing_inputs)}")
    if plan.deliverable_format != "pdf":
        raise ValueError(f"Unsupported deliverable format: {plan.deliverable_format}")

    if chatgpt_handoff:
        prompt = _draft_prompt(assignment, plan)
        draft = _request_chatgpt_draft(prompt)
    else:
        draft = draft_assignment(assignment, plan, supplied_inputs={}, fixture_mode=True)

    review = review_draft(assignment, plan, draft, fixture_mode=True)
    if chatgpt_handoff and review.status == "needs_revision":
        issues = "\n".join(f"- {issue}" for issue in review.issues)
        revision_prompt = f"{prompt}\n\nReview feedback:\n{issues}\n\nPrevious draft:\n{draft}"
        draft = _request_chatgpt_draft(revision_prompt)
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
    parser.add_argument(
        "--chatgpt-handoff",
        action="store_true",
        help="Open ChatGPT and accept pasted draft text for the synthetic assignment.",
    )
    args = parser.parse_args()
    try:
        receipt = run_demo(args.output_dir, chatgpt_handoff=args.chatgpt_handoff)
    except ValueError as exc:
        parser.exit(1, f"{exc}\n")

    if receipt is None:
        return

    print(f"{receipt.status.upper()} receipt for {receipt.assignment_id}")
    print(f"PDF: {receipt.artifact_path}")


if __name__ == "__main__":
    main()
