# Local Qwen on the M4 (planner.py)

Qwen makes the requirements checklist (`plan_assignment`) and reviews pasted draft text (`review_draft`). Both call LM Studio's OpenAI-compatible `POST /v1/chat/completions` when `fixture_mode=False`. Fixture mode uses a fake client and needs no LM Studio.

## Setup (16 GB M4)

1. In LM Studio, download Qwen3.5-9B. The M4 results below used the MLX 4-bit build (`qwen/qwen3.5-9b`). The GGUF Q4_K_M build named in the brief has not been tested.
2. Load it with an 8K context and keep one request at a time:
   - GUI: Developer tab → load the model → set Context Length to 8192 → toggle **Start server**.
   - CLI: `lms ls` (find the model), `lms load <model> --context-length=8192`, `lms server start`.
3. Find the model ID: `lms ps`, or open http://localhost:1234/v1/models.

## Settings

| Variable | Default | Meaning |
| --- | --- | --- |
| `LMSTUDIO_MODEL` | none (required) | Model ID from `lms ps` or `/v1/models` |
| `LMSTUDIO_BASE_URL` | `http://localhost:1234/v1` | LM Studio server |
| `LMSTUDIO_TIMEOUT` | `180` | Seconds to wait for one reply |
| `LMSTUDIO_JSON_SCHEMA` | `1` | `0` stops sending `response_format` (try this if structured output errors) |

## Smoke test

```sh
export LMSTUDIO_MODEL="<model id from lms ps>"
python3 planner.py
```

It runs one planning call and two review calls on the synthetic spam-filter fixture and prints the elapsed time for each. Expected: a plan with requirements and `pdf`, `ready` for `fixtures/draft_demo.txt`, and `needs_revision` for the same draft without its false-positive paragraph. Exit code 0 means all three matched.

Offline checks (no LM Studio): `python3 -m unittest discover -s tests -v` and `python3 main.py`.

## For Viri: using Qwen in the pipeline

- Signatures are unchanged: `plan_assignment(assignment, *, fixture_mode=True)` and `review_draft(assignment, plan, draft_text, *, fixture_mode=True)`.
- `main.py` still passes `fixture_mode=True`, so the offline demo and the ChatGPT handoff keep using the fake client. To use Qwen, pass `fixture_mode=False` to both calls and set `LMSTUDIO_MODEL`. That edit is in `main.py`, so it is yours to make.
- Errors: an unreachable server, an HTTP error, or an invalid model reply raises `planner.ModelOutputError`, a subclass of `ValueError`. The handoff CLI's existing `except ValueError` prints it and exits 1.
- Review behavior: missing inputs in the plan give `needs_input` with "Provide …" issues and no model call. An empty draft gives `needs_revision`. Otherwise Qwen decides, and each issue is one instruction that can go straight into the revision prompt.
- Unreadable attachments (no extracted text) become missing inputs, because the record does not say which attachments are required.

## Results

### Fake client and local HTTP stand-in (no LM Studio)

`python3 -m unittest discover -s tests -v`: 19 passed. These check prompts, validation, and the request format against a local stand-in server, not real Qwen.

### Kimi's 16 GB M4, 2026-12-03

- LM Studio model ID `qwen/qwen3.5-9b`, **MLX 4-bit** build (not the GGUF Q4_K_M named in the brief). One request at a time. Python 3.15.
- `python3 -m unittest discover -s tests`: 19 passed.
- `python3 planner.py`, all three validated:

| Call | Time | Result |
| --- | --- | --- |
| Plan | 3.5 s | 2 requirements, `pdf`, no missing inputs |
| Review full draft | 2.6 s | `ready` |
| Review draft without false positive | 1.6 s | `needs_revision`: "Include one example of a false positive." |

- Observed: with `response_format` json_schema, LM Studio returned `content: ""` and put the JSON answer in `reasoning_content` (43 reasoning tokens). The client falls back to `reasoning_content` when `content` is empty.
- Slowdown: none noticed by the operator. Memory pressure was not measured.
- iClass browser: not open during this run.
- Context length: 8192 (confirmed by the operator).

Second run, same setup, iClass open in the browser: all three validated.

| Call | Time | Result |
| --- | --- | --- |
| Plan | 3.5 s | same 2 requirements, `pdf`, no missing inputs |
| Review full draft | 1.4 s | `ready` |
| Review draft without false positive | 1.5 s | `needs_revision`: "Include one example of a false positive." |

No resource problems were reported for this run. Memory pressure was not measured.

### Not verified

- The GGUF Q4_K_M build.
- `main.py --chatgpt-handoff` with `fixture_mode=False` end to end on the M4.
- Qwen on any assignment other than the synthetic demo, including attachments and missing student input. These are covered only by fake-client tests.
- Memory pressure numbers.
