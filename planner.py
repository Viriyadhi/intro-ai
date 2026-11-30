"""Kimi owns local planning and review."""

from contracts import Assignment, Plan, Review


def plan_assignment(assignment: Assignment, *, fixture_mode: bool = True) -> Plan:
    """Return the checklist for the supplied assignment."""
    if not fixture_mode:
        raise NotImplementedError("The LM Studio client is a later milestone.")
    if assignment.assignment_id != "demo-001":
        raise ValueError("The starter planner expects the demo assignment.")

    return Plan(
        assignment_id=assignment.assignment_id,
        requirements=("Write in English", "Use one page", "Include a false-positive example"),
        deliverable_format="pdf",
    )


def review_draft(
    assignment: Assignment, plan: Plan, draft_text: str, *, fixture_mode: bool = True
) -> Review:
    """Return a review result with issues the caller can act on."""
    if not fixture_mode:
        raise NotImplementedError("The LM Studio client is a later milestone.")
    if plan.assignment_id != assignment.assignment_id:
        raise ValueError("The plan belongs to another assignment.")
    if plan.missing_inputs:
        return Review(status="needs_input", issues=plan.missing_inputs)
    if "false positive" not in draft_text.lower():
        return Review(status="needs_revision", issues=("Include a false-positive example.",))
    return Review(status="ready")
