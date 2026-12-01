"""Yehuda owns drafting and PDF rendering."""

from collections.abc import Mapping, Sequence
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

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
    """Render reviewed plain text locally using the English demo font."""
    if not draft_text.strip():
        raise ValueError("Cannot render an empty draft.")
    # The built-in Helvetica font is sufficient for the English demo. Fail
    # explicitly instead of silently substituting unsupported glyphs.
    try:
        draft_text.encode("cp1252")
    except UnicodeEncodeError as exc:
        raise ValueError("PDF renderer requires text supported by the WinAnsi font.") from exc
    if any(ord(char) < 32 and char not in "\n\r\t" for char in draft_text):
        raise ValueError("PDF text contains unsupported control characters.")

    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

    style = ParagraphStyle("Draft", fontName="Helvetica", fontSize=11,
                           leading=15, splitLongWords=1)
    story = []
    for line in draft_text.strip().splitlines():
        if line.strip():
            story.append(Paragraph(escape(line.expandtabs()), style))
        else:
            story.append(Spacer(1, 9))

    buffer = BytesIO()
    document = SimpleDocTemplate(
        buffer, pagesize=A4, leftMargin=25 * mm, rightMargin=25 * mm,
        topMargin=25 * mm, bottomMargin=25 * mm,
    )
    document.build(story)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_bytes(buffer.getvalue())
    return output_path
