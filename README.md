# iClass assignment agent

This starter runs one synthetic assignment offline. It reads the spam-filter assignment fixture, creates a fixed plan, returns a canned draft, checks it with a fixture reviewer, copies the matching one-page PDF, and prints a simulated submission receipt.

## Run locally

Use Python 3.10 or newer. The starter demo and standard-library test run have no package dependencies.

```sh
python3 main.py
python3 -m unittest discover -s tests -v
```

The demo writes `artifacts/demo-001.pdf`. Use `--output-dir PATH` to choose another directory. If pytest is installed, `python3 -m pytest -q` runs the same tests.

## Team handoff

Read [AGENTS.md](AGENTS.md) before starting. Branch from the shared baseline on `main`.

| Owner | Branch | Interfaces |
| --- | --- | --- |
| Fais | `feat/iclass-monitor` | `monitor.discover_assignments(*, fixture_path=None, page=None, download_dir=None)` returns `list[Assignment]`. |
| Kimi | `feat/local-qwen` | `planner.plan_assignment(assignment, *, fixture_mode=True)` returns `Plan`. `planner.review_draft(assignment, plan, draft_text, *, fixture_mode=True)` returns `Review`. |
| Yehuda | `feat/draft-and-pdf` | `deliverable.draft_assignment(assignment, plan, supplied_inputs, revision_notes=(), *, fixture_mode=True)` returns text. `deliverable.render_pdf(draft_text, output_path)` returns a `Path`. |
| Viri | Starter and integration | `main.run_demo(output_dir)` returns `Receipt`. `submit.submit_assignment(assignment, artifact_path)` simulates submission in the starter. |

`contracts.py` defines the shared records. Use ISO 8601 deadlines with an offset where available and `None` when unknown. Use `unknown` when the submission status is unavailable. Keep fixture mode runnable throughout integration.

## Later milestones

The checked-in PDF is a fixture. Yehuda will replace the fixture copy with a renderer. Live browser capture, Qwen, cloud drafting, SQLite, and real submission and verification are later milestones. No login, API calls, or uploads occur in this starter.
