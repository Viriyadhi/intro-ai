"""Kimi owns local planning and review.

Both entry points send chat messages to a model client and turn its JSON reply
into the shared Plan and Review records. Python handles what it can check
itself (unreadable attachments, missing inputs, empty drafts) and validates
every model reply. Fixture mode uses an in-process fake client, so the demo
runs without LM Studio.
"""

import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit
from typing import Protocol

from contracts import Assignment, Plan, Review

Messages = list[dict[str, str]]

REVIEW_STATUSES = ("ready", "needs_revision", "needs_input")
MAX_SOURCE_CHARS = 12_000  # Leave room for instructions and replies in the demo's 8K context.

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

    def complete(self, messages: Messages, *, max_tokens: int | None = None) -> str: ...


class FixtureModelClient:
    """Fake client with canned replies for the demo assignment. No network."""

    def __init__(self) -> None:
        self.calls: list[Messages] = []

    def complete(self, messages: Messages, *, max_tokens: int | None = None) -> str:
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
            draft = payload["draft_text"].lower()
            if not (
                re.search(r"\bfalse[\s-]+positive\b", draft)
                and re.search(r"\b(?:legitimate|genuine|real|valid|wanted|normal)\b", draft)
                and re.search(r"\b(?:spam|junk)\b", draft)
            ):
                return json.dumps(
                    {
                        "status": "needs_revision",
                        "issues": ["Include a false-positive example."],
                    }
                )
            return json.dumps({"status": "ready", "issues": []})
        raise ValueError("Unknown request.")


def plan_assignment(
    assignment: Assignment, *, fixture_mode: bool = True, client: ModelClient | None = None,
) -> Plan:
    """Return the checklist for the supplied assignment."""
    return _plan_with_client(assignment, client if client is not None else _client_for(fixture_mode))


def review_draft(
    assignment: Assignment, plan: Plan, draft_text: str, *, fixture_mode: bool = True,
    client: ModelClient | None = None,
) -> Review:
    """Return a review result with issues the caller can act on."""
    if plan.assignment_id != assignment.assignment_id:
        raise ValueError("The plan belongs to another assignment.")
    if plan.missing_inputs:
        return Review("needs_input", tuple(f"Provide {item}." for item in plan.missing_inputs))
    if not draft_text.strip():
        return Review("needs_revision", ("Paste the full draft text. The draft was empty.",))
    return _review_with_client(assignment, plan, draft_text,
                               client if client is not None else _client_for(fixture_mode))


PLAN_SCHEMA = {
    "type": "object",
    "properties": {
        "requirements": {"type": "array", "items": {"type": "string"}},
        "deliverable_format": {"type": ["string", "null"]},
        "missing_inputs": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["requirements", "deliverable_format", "missing_inputs"],
}
REVIEW_SCHEMA = {
    "type": "object",
    "properties": {
        "status": {"type": "string", "enum": list(REVIEW_STATUSES)},
        "issues": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["status", "issues"],
}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class LMStudioClient:
    """Calls LM Studio's OpenAI-compatible POST /v1/chat/completions, one request at a time.

    Settings come from environment variables:
      LMSTUDIO_BASE_URL  default http://localhost:1234/v1
      LMSTUDIO_MODEL     model ID as listed by GET /v1/models or `lms ps` (required)
      LMSTUDIO_TIMEOUT   seconds to wait for one reply, default 180
      LMSTUDIO_JSON_SCHEMA  set to 0 to stop sending response_format
    """

    def __init__(
        self, base_url: str, model: str, timeout: float = 180, json_schema: bool = True
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = timeout
        self.json_schema = json_schema
        self._open = urllib.request.urlopen

    @classmethod
    def from_env(cls, *, local_only: bool = False) -> "LMStudioClient":
        model = os.environ.get("LMSTUDIO_MODEL", "").strip()
        if not model:
            raise ValueError(
                "Set LMSTUDIO_MODEL to the model ID from `lms ps` or "
                "http://localhost:1234/v1/models."
            )
        client = cls(
            base_url=os.environ.get("LMSTUDIO_BASE_URL", "http://localhost:1234/v1"),
            model=model,
            timeout=float(os.environ.get("LMSTUDIO_TIMEOUT", "180")),
            json_schema=os.environ.get("LMSTUDIO_JSON_SCHEMA", "1") != "0",
        )

        if local_only:
            url = urlsplit(client.base_url)
            if (url.scheme not in {"http", "https"}
                    or url.hostname not in {"localhost", "127.0.0.1", "::1"}):
                raise ValueError("Unattended Qwen needs a loopback LMSTUDIO_BASE_URL.")
            # The unattended local route must stay on this machine even with a system proxy.
            client._open = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect()).open
        return client

    def complete(self, messages: Messages, *, max_tokens: int | None = None) -> str:
        body: dict = {"model": self.model, "messages": messages, "temperature": 0, "stream": False}
        if max_tokens is not None:
            body["max_tokens"] = max_tokens
        schema = {PLAN_SYSTEM_PROMPT: PLAN_SCHEMA, REVIEW_SYSTEM_PROMPT: REVIEW_SCHEMA}.get(
            messages[0]["content"]
        )
        if self.json_schema and schema:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "reply", "strict": True, "schema": schema},
            }
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with self._open(request, timeout=self.timeout) as response:
                data = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            with exc:
                detail = exc.read().decode("utf-8", "replace")[:500]
            raise ModelOutputError(f"LM Studio returned HTTP {exc.code}: {detail}") from exc
        except TimeoutError as exc:
            raise ModelOutputError(f"LM Studio did not finish the reply within {self.timeout:g}s.") from exc
        except urllib.error.URLError as exc:
            raise ModelOutputError(
                f"Could not reach LM Studio at {self.base_url} within {self.timeout:g}s: {exc}"
            ) from exc
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ModelOutputError("LM Studio reply was not valid UTF-8 JSON.") from exc
        try:
            choice = data["choices"][0]
            message = choice["message"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ModelOutputError("LM Studio reply had no message.") from exc
        if max_tokens is not None and choice.get("finish_reason") == "length":
            raise ModelOutputError(
                f"Qwen reached the draft limit ({max_tokens} tokens). "
                "Turn off Enable Thinking in LM Studio and rerun the demo."
            )
        if not isinstance(message, dict):
            raise ModelOutputError("LM Studio reply message was not an object.")
        content = message.get("content")
        if content is None:
            content = ""
        if not isinstance(content, str):
            raise ModelOutputError("LM Studio reply content was not text.")
        # LM Studio on the M4 can return structured Qwen replies in reasoning_content.
        if schema and not content.strip() and isinstance(message.get("reasoning_content"), str):
            content = message["reasoning_content"]
        return content


def _client_for(fixture_mode: bool) -> ModelClient:
    return FixtureModelClient() if fixture_mode else LMStudioClient.from_env(local_only=True)


def _smoke_test() -> int:
    """Run one planning call and two review calls against LM Studio and print timings."""
    from pathlib import Path

    from monitor import discover_assignments

    root = Path(__file__).resolve().parent
    assignment, = discover_assignments(fixture_path=root / "fixtures" / "assignment_demo.json")
    good_draft = (root / "fixtures" / "draft_demo.txt").read_text(encoding="utf-8")
    weak_draft = good_draft.split("A false positive")[0].strip() + "\n"
    try:
        client = LMStudioClient.from_env(local_only=True)
    except ValueError as exc:
        print(f"FAIL  setup: {exc}")
        return 1
    print(f"LM Studio: {client.base_url}  model: {client.model}  timeout: {client.timeout:g}s")

    failures = 0
    start = time.perf_counter()
    try:
        plan = _plan_with_client(assignment, client)
    except ValueError as exc:
        print(f"FAIL  plan after {time.perf_counter() - start:.1f}s: {exc}")
        return 1
    print(f"OK    plan in {time.perf_counter() - start:.1f}s\n      {plan}")

    for name, draft, expected in [
        ("review full draft", good_draft, "ready"),
        ("review draft without false positive", weak_draft, "needs_revision"),
    ]:
        start = time.perf_counter()
        try:
            review = _review_with_client(assignment, plan, draft, client)
        except ValueError as exc:
            failures += 1
            print(f"FAIL  {name} after {time.perf_counter() - start:.1f}s: {exc}")
            continue
        mark = "OK  " if review.status == expected else "DIFF"
        failures += review.status != expected
        print(f"{mark}  {name} in {time.perf_counter() - start:.1f}s (expected {expected})")
        print(f"      {review}")
    return 1 if failures else 0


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
    if "deliverable_format" not in reply:
        raise ModelOutputError("Model reply is missing deliverable_format.")
    deliverable_format = reply["deliverable_format"]
    if deliverable_format is not None:
        if not isinstance(deliverable_format, str) or not deliverable_format.strip():
            raise ModelOutputError("Model reply has an invalid deliverable_format.")
        deliverable_format = deliverable_format.strip().lower().lstrip(".")
        if not deliverable_format:
            raise ModelOutputError("Model reply has an invalid deliverable_format.")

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
        raise ModelOutputError(f"Model reply was not valid JSON. Reply began: {text[:300]!r}") from exc
    if not isinstance(reply, dict):
        raise ModelOutputError("Model reply was not a JSON object.")
    return reply


def _string_list(reply: dict, key: str) -> tuple[str, ...]:
    if key not in reply:
        raise ModelOutputError(f"Model reply is missing {key}.")
    value = reply[key]
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ModelOutputError(f"Model reply field {key} must be a list of strings.")
    return tuple(item.strip() for item in value if item.strip())


if __name__ == "__main__":
    sys.exit(_smoke_test())
