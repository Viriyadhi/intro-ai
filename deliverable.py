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
    if plan.assignment_id != assignment.assignment_id:
        raise ValueError("The plan belongs to another assignment.")

    missing = [name for name in plan.missing_inputs if not supplied_inputs.get(name, "").strip()]
    if missing:
        raise ValueError(f"Missing required inputs: {', '.join(missing)}")
    if not fixture_mode:
        raise NotImplementedError("The cloud drafting adapter is a later milestone.")

    return _draft_with_fake_provider(assignment, supplied_inputs, revision_notes)


def _draft_with_fake_provider(
    assignment: Assignment,
    supplied_inputs: Mapping[str, str],
    revision_notes: Sequence[str],
) -> str:
    """Generate deterministic text for the synthetic demo, without network access."""
    if assignment.assignment_id != "demo-001":
        raise ValueError("The fake drafting provider supports only the demo assignment.")

    draft = (FIXTURES / "draft_demo.txt").read_text(encoding="utf-8")
    notes = [note.strip().lower().replace("false-positive", "false positive").rstrip(".")
             for note in revision_notes if note.strip()]
    if any(note != "include a false positive example" for note in notes):
        raise ValueError("The fake provider supports only the demo false-positive revision.")
    if notes:
        draft = draft.rstrip() + (
            "\n\nAnother false positive is a genuine password reset email "
            "that is incorrectly sent to the spam folder.\n"
        )

    # Keep supplied evidence local and deterministic; do not invent missing facts.
    inputs = [f"{name}: {value.strip()}" for name, value in sorted(supplied_inputs.items())
              if value.strip()]
    if inputs:
        draft = draft.rstrip() + "\n\nSupplied information:\n" + "\n".join(inputs) + "\n"
    return draft


def render_pdf(draft_text: str, output_path: Path) -> Path:
    """Copy the checked-in PDF for the canned draft until the renderer is built."""
    expected_text = (FIXTURES / "draft_demo.txt").read_text(encoding="utf-8")
    if draft_text != expected_text:
        raise ValueError("The starter PDF fixture matches only the canned draft.")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    copyfile(FIXTURES / "draft_demo.pdf", output_path)
    return output_path
