"""Yehuda owns drafting and PDF rendering."""

from collections.abc import Mapping, Sequence
from pathlib import Path
from shutil import copyfile

from contracts import Assignment, Plan

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def draft_assignment(
    assignment: Assignment,
    plan: Plan,
    supplied_inputs: Mapping[str, str],
    revision_notes: Sequence[str] = (),
    *,
    fixture_mode: bool = True,
) -> str:
    """Return draft text for local review."""
    if not fixture_mode:
        raise NotImplementedError("The cloud drafting adapter is a later milestone.")
    if assignment.assignment_id != "demo-001" or plan.assignment_id != assignment.assignment_id:
        raise ValueError("The starter draft requires a plan for the demo assignment.")

    missing = [name for name in plan.missing_inputs if not supplied_inputs.get(name, "").strip()]
    if missing:
        raise ValueError(f"Missing required inputs: {', '.join(missing)}")
    if revision_notes:
        raise ValueError("The starter draft fixture has no revision variant.")

    return (FIXTURES / "draft_demo.txt").read_text(encoding="utf-8")


def render_pdf(draft_text: str, output_path: Path) -> Path:
    """Copy the checked-in PDF for the canned draft until the renderer is built."""
    expected_text = (FIXTURES / "draft_demo.txt").read_text(encoding="utf-8")
    if draft_text != expected_text:
        raise ValueError("The starter PDF fixture matches only the canned draft.")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    copyfile(FIXTURES / "draft_demo.pdf", output_path)
    return output_path
