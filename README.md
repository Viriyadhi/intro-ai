# iClass assignment agent

This starter runs one synthetic assignment offline. It reads the spam-filter assignment fixture, creates a fixed plan, returns a canned draft, checks it with a fixture reviewer, copies the matching one-page PDF, and prints a simulated submission receipt.

## Run locally

Use Python 3.10 or newer. The starter demo and standard-library test run have no package dependencies.

```sh
python3 main.py
python3 -m unittest discover -s tests -v
```

The demo writes `artifacts/demo-001.pdf`. Use `--output-dir PATH` to choose another directory. If pytest is installed, `python3 -m pytest -q` runs the same tests.

## Try the ChatGPT browser handoff

Run `python3 main.py --chatgpt-handoff`. The CLI prints the prompt for the synthetic spam-filter assignment and opens ChatGPT. Start a new chat, send the prompt, and paste the reply into the CLI. Enter `.done` on a line by itself. If the fixture reviewer requests a revision, the CLI offers one retry with its feedback.

This path uses your ChatGPT session and a simulated iClass receipt. Planning and review still use fixture logic. Arbitrary pasted drafts require Yehuda's PDF renderer. With the starter PDF fixture, only the exact text in `fixtures/draft_demo.txt` renders successfully.

## Team handoff

Read [AGENTS.md](AGENTS.md) before starting. Branch from the shared baseline on `develop`.

| Owner | Branch | Interfaces |
| --- | --- | --- |
| Fais | `feat/iclass-monitor` | `monitor.discover_assignments(*, fixture_path=None, page=None, download_dir=None)` returns `list[Assignment]`. |
| Kimi | `feat/local-qwen` | `planner.plan_assignment(assignment, *, fixture_mode=True)` returns `Plan`. `planner.review_draft(assignment, plan, draft_text, *, fixture_mode=True)` returns `Review`. |
| Yehuda | `feat/draft-and-pdf` | `deliverable.draft_assignment(assignment, plan, supplied_inputs, revision_notes=(), *, fixture_mode=True)` returns text. `deliverable.render_pdf(draft_text, output_path)` returns a `Path`. |
| Viri | Starter and integration | `main.run_demo(output_dir)` returns `Receipt`. `submit.submit_assignment(assignment, artifact_path)` simulates submission in the starter. |

`contracts.py` defines the shared records. Use ISO 8601 deadlines with an offset where available and `None` when unknown. Use `unknown` when the submission status is unavailable. Keep fixture mode runnable throughout integration.

## Later milestones

The checked-in PDF is a fixture. Yehuda will replace the fixture copy with a renderer. Live iClass discovery, Qwen, SQLite, and verified iClass submission are later milestones. The offline demo needs no browser or API key.
