"""Shared records for the synchronous iClass pipeline."""

from dataclasses import dataclass
from pathlib import Path
from typing import Literal


@dataclass(frozen=True)
class Attachment:
    name: str
    local_path: str | None = None
    extracted_text: str | None = None


@dataclass(frozen=True)
class Assignment:
    assignment_id: str
    course: str
    title: str
    url: str
    deadline: str | None
    description: str
    assignment_type: str
    submission_status: Literal["submitted", "not_submitted", "unknown"]
    attachments: tuple[Attachment, ...]


@dataclass(frozen=True)
class Plan:
    assignment_id: str
    requirements: tuple[str, ...]
    deliverable_format: str | None
    missing_inputs: tuple[str, ...] = ()


@dataclass(frozen=True)
class Review:
    status: Literal["ready", "needs_revision", "needs_input"]
    issues: tuple[str, ...] = ()


@dataclass(frozen=True)
class Receipt:
    assignment_id: str
    artifact_path: Path
    status: Literal["simulated", "verified"]
