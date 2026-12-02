"""Kimi owns local planning and review.

Both entry points send chat messages to a model client and turn its JSON reply
into the shared Plan and Review records. Python handles what it can check
itself (unreadable attachments, missing inputs, empty drafts) and validates
every model reply. Fixture mode uses an in-process fake client, so the demo
runs without LM Studio.
"""

import json
import re
from typing import Protocol

from contracts import Assignment, Plan, Review

Messages = list[dict[str, str]]

REVIEW_STATUSES = ("ready", "needs_revision", "needs_input")
MAX_SOURCE_CHARS = 12_000  # keeps planning prompts inside an 8K-token context

PLAN_SYSTEM_PROMPT = """\
You plan university assignments. The user message is a JSON assignment record \
from the LMS. Read the description and the attachment text, then reply with one \
JSON object and nothing else:

{"requirements": [string, ...], "deliverable_format": string or null, "missing_inputs": [string, ...]}

Rules:
- requirements: a checklist of short, checkable items taken only from the \
description and attachment text. One requirement per item. Do not invent requirements.
- deliverable_format: the file type to submit in lowercase, such as "pdf" or \
"docx". Use null if the record does not say.
- missing_inputs: facts only the student can supply that the record does not \
contain, such as their own participation details, data they collected, or \
personal experience. Use [] when the assignment can be done from the record alone.
- The deadline in the record is the LMS deadline. Do not change it or take a \
deadline from the description."""

REVIEW_SYSTEM_PROMPT = """\
You review a student's draft before submission. The user message is JSON with \
the assignment, its checklist of requirements, and the draft as plain text. \
Check the draft against every requirement and the assignment description. \
Reply with one JSON object and nothing else:

{"status": "ready" | "needs_revision" | "needs_input", "issues": [string, ...]}

Rules:
- ready: every requirement is met. issues must be [].
- needs_revision: the draft can be fixed by rewriting it. List one issue per \
unmet requirement.
- needs_input: the draft cannot be finished without facts from the student. \
Name each missing fact.
- Write each issue as one instruction a writer can follow, such as "Add one \
example of a legitimate email marked as spam (a false positive)." Do not list \
things the draft already does well."""


class ModelOutputError(ValueError):
    """The model reply could not be turned into a valid Plan or Review."""


class ModelClient(Protocol):
    """Synchronous chat client: takes OpenAI-style messages, returns reply text."""

    def complete(self, messages: Messages) -> str: ...


class FixtureModelClient:
    """Fake client with canned replies for the demo assignment. No network."""

    def __init__(self) -> None:
        self.calls: list[Messages] = []

    def complete(self, messages: Messages) -> str:
        self.calls.append(messages)
        system, payload = messages[0]["content"], json.loads(messages[-1]["content"])
        if system == PLAN_SYSTEM_PROMPT:
            if payload["assignment_id"] != "demo-001":
                raise ValueError("The fixture client knows only the demo assignment.")
            return json.dumps(
                {
                    "requirements": [
                        "Write in English",
                        "Use one page",
                        "Include a false-positive example",
                    ],
                    "deliverable_format": "pdf",
                    "missing_inputs": [],
                }
            )
        if system == REVIEW_SYSTEM_PROMPT:
            if "false positive" not in payload["draft_text"].lower():
                return json.dumps(
                    {
                        "status": "needs_revision",
                        # Same wording as the starter, which the handoff tests expect.
                        "issues": ["Include a false-positive example."],
                    }
                )
            return json.dumps({"status": "ready", "issues": []})
        raise ValueError("Unknown request.")


def plan_assignment(assignment: Assignment, *, fixture_mode: bool = True) -> Plan:
    """Return the checklist for the supplied assignment."""
    return _plan_with_client(assignment, _client_for(fixture_mode))


def review_draft(
    assignment: Assignment, plan: Plan, draft_text: str, *, fixture_mode: bool = True
) -> Review:
    """Return a review result with issues the caller can act on."""
    if plan.assignment_id != assignment.assignment_id:
        raise ValueError("The plan belongs to another assignment.")
    if plan.missing_inputs:
        return Review("needs_input", tuple(f"Provide {item}." for item in plan.missing_inputs))
    if not draft_text.strip():
        return Review("needs_revision", ("Paste the full draft text. The draft was empty.",))
    return _review_with_client(assignment, plan, draft_text, _client_for(fixture_mode))


def _client_for(fixture_mode: bool) -> ModelClient:
    if not fixture_mode:
        raise NotImplementedError("The LM Studio client is a later milestone.")
    return FixtureModelClient()


def _plan_with_client(assignment: Assignment, client: ModelClient) -> Plan:
    unreadable = tuple(
        f"readable text for the attachment {a.name}"
        for a in assignment.attachments
        if not (a.extracted_text or "").strip()
    )
    reply = _parse_reply(client.complete(_plan_messages(assignment)))

    requirements = _string_list(reply, "requirements")
    if not requirements:
        raise ModelOutputError("Model reply listed no requirements.")
    deliverable_format = reply.get("deliverable_format")
    if deliverable_format is not None:
        if not isinstance(deliverable_format, str) or not deliverable_format.strip():
            raise ModelOutputError("Model reply has an invalid deliverable_format.")
        deliverable_format = deliverable_format.strip().lower().lstrip(".")

    return Plan(
        assignment_id=assignment.assignment_id,
        requirements=requirements,
        deliverable_format=deliverable_format,
        missing_inputs=unreadable + _string_list(reply, "missing_inputs"),
    )


def _review_with_client(
    assignment: Assignment, plan: Plan, draft_text: str, client: ModelClient
) -> Review:
    payload = {
        "title": assignment.title,
        "description": assignment.description,
        "requirements": list(plan.requirements),
        "draft_text": draft_text,
    }
    reply = _parse_reply(client.complete(_messages(REVIEW_SYSTEM_PROMPT, payload)))

    status = reply.get("status")
    if status not in REVIEW_STATUSES:
        raise ModelOutputError(f"Model returned an unknown review status: {status!r}")
    issues = _string_list(reply, "issues")
    if status == "ready" and issues:
        raise ModelOutputError("Model marked the draft ready but listed issues.")
    if status != "ready" and not issues:
        raise ModelOutputError(f"Model returned {status} without any issues.")
    return Review(status=status, issues=issues)


def _plan_messages(assignment: Assignment) -> Messages:
    budget = MAX_SOURCE_CHARS
    attachments = []
    for a in assignment.attachments:
        text = (a.extracted_text or "").strip()
        if not text:
            continue  # reported as a missing input by Python, not sent to the model
        if len(text) > budget:
            text = text[:budget] + "\n[truncated]"
        budget = max(0, budget - len(text))
        attachments.append({"name": a.name, "text": text})

    payload = {
        "assignment_id": assignment.assignment_id,
        "course": assignment.course,
        "title": assignment.title,
        "assignment_type": assignment.assignment_type,
        "lms_deadline": assignment.deadline,
        "description": assignment.description,
        "attachments": attachments,
    }
    return _messages(PLAN_SYSTEM_PROMPT, payload)


def _messages(system: str, payload: dict) -> Messages:
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False, indent=2)},
    ]


def _parse_reply(text: str) -> dict:
    """Parse one JSON object, allowing a <think> block or a ```json fence around it."""
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()
    fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", text, flags=re.DOTALL)
    if fenced:
        text = fenced.group(1)
    try:
        reply = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ModelOutputError("Model reply was not valid JSON.") from exc
    if not isinstance(reply, dict):
        raise ModelOutputError("Model reply was not a JSON object.")
    return reply


def _string_list(reply: dict, key: str) -> tuple[str, ...]:
    value = reply.get(key, [])
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ModelOutputError(f"Model reply field {key} must be a list of strings.")
    return tuple(item.strip() for item in value if item.strip())
