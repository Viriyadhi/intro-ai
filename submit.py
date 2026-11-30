"""Viri owns the submission and receipt step."""

from pathlib import Path

from contracts import Assignment, Receipt


def submit_assignment(assignment: Assignment, artifact_path: Path) -> Receipt:
    """Record a simulated receipt for the fixture demo."""
    if assignment.assignment_id != "demo-001":
        raise ValueError("The starter submitter expects the demo assignment.")
    if not artifact_path.is_file():
        raise FileNotFoundError(artifact_path)

    return Receipt(assignment.assignment_id, artifact_path, status="simulated")
