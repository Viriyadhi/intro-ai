# OpenAI drafting setup (Milestone 3)

Cloud drafting uses the synchronous OpenAI Python SDK (`responses.create`). Install the
SDK in the project's virtual environment after dependency agreement:

```sh
python -m pip install 'openai>=1.66,<3'
python -c 'from importlib.metadata import version; print(version("openai"))'
```

Keep the existing ReportLab setup for PDF rendering. No SDK is needed for fake drafting.
Set `OPENAI_API_KEY` in the local shell or a secret manager, never in source code, Git,
or chat. Configure `OPENAI_MODEL` to an API model your project can access and
`OPENAI_TIMEOUT_SECONDS` to a positive number (default 30). Do not enable verbose SDK
or HTTP transport logging; do not log request bodies or exceptions with local variables.
The SDK retry count is zero: Viri controls retries. Timeout is the SDK request timeout,
not a strict wall-clock deadline. Output is capped at 1,200 tokens; incomplete output
is rejected rather than used for submission.

Only call cloud drafting on explicitly permitted, sanitized assignment text and supplied
inputs. There is no shared attachment authorization field, so raw attachment text,
attachment names and paths, URLs, course, assignment IDs, deadlines and submission status
are excluded. Supply approved excerpts through `supplied_inputs` instead. The private-text
check is a limited backstop, not a guarantee that arbitrary text contains no secrets.
The request uses `store=False`; that does not guarantee zero provider retention.

Offline checks (no key needed):

```sh
python -m unittest discover -s tests -p test_openai_drafting.py -v
python -m unittest discover -s tests -v
python main.py
```

Optional live smoke test, only after a key and model are configured. Uses the synthetic
fixture, makes one potentially billable API request, and never submits or uploads anything.
It does not print the draft or key.

```sh
python - <<'PY'
import json
from contracts import Assignment, Attachment
from deliverable import FIXTURES, draft_assignment
from planner import plan_assignment

data = json.loads((FIXTURES / "assignment_demo.json").read_text(encoding="utf-8"))
data["attachments"] = tuple(Attachment(**a) for a in data["attachments"])
assignment = Assignment(**data)
draft = draft_assignment(assignment, plan_assignment(assignment), {}, fixture_mode=False)
print("Synthetic cloud draft received:", bool(draft.strip()))
PY
```

The current starter pipeline still defaults to fixture mode. Viri owns switching the
pipeline to live mode and handling review/retry decisions. The PDF renderer still uses
WinAnsi-compatible text; multilingual output is not yet supported by it.
