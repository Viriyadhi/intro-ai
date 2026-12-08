# iClass assignment agent

The demo reads one synthetic spam-filter assignment, plans and reviews the draft, renders a one-page PDF, and prints a simulated submission receipt.

## Set up and run offline

Use Python 3.10 or newer. Install ReportLab in a local virtual environment, then run the test suite and offline demo.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
python main.py
```

The offline run uses fixture planning, drafting, and review. It needs no browser, LM Studio, or API key. The output is `artifacts/demo-001.pdf`. Use `--output-dir PATH` to choose another directory.

## Run on Kimi’s M4

Complete the Python setup above. In LM Studio, load the tested Qwen3.5-9B MLX 4-bit build with an 8K context and start its local server. See the [M4 setup notes](docs/local-qwen-m4.md) for the tested configuration.

To launch from Finder, double-click [demo.command](demo.command). Choose **Full demo** to check iClass, review a real assignment, and run the sample PDF demo, or **Sample PDF only** for the shorter run. The full demo uses the saved iClass session described below and a temporary watcher history. The launcher opens the sample PDF after a successful run.

To run the model check and sample demo separately, use the activated environment. If `lms ps` shows a different model ID, set `LMSTUDIO_MODEL` to that ID.

```sh
lms ps
export LMSTUDIO_MODEL='qwen/qwen3.5-9b'
python planner.py
python main.py --lm-studio --output-dir artifacts/m4-demo
```

The last command uses local Qwen for planning, drafting, and review. The terminal shows each stage, including a revision if needed. Both demo modes cap draft generation and stop if the model returns a truncated draft. Turn off **Enable Thinking** for the Qwen model in LM Studio if reasoning consumes the draft budget. Verify that the dummy demo prints `SIMULATED receipt for demo-001` and open `artifacts/m4-demo/demo-001.pdf` to check the page and text. For command-line verification on macOS, install Poppler with `brew install poppler` and run:

```sh
pdfinfo artifacts/m4-demo/demo-001.pdf
pdftotext artifacts/m4-demo/demo-001.pdf -
```

## Team handoff

Read [AGENTS.md](AGENTS.md) before starting. Branch from the shared baseline on `develop`.

| Owner | Interfaces |
| --- | --- |
| Fais | `monitor.discover_assignments(*, fixture_path=None, page=None, download_dir=None)` returns `list[Assignment]`. The `download_dir` parameter is reserved for attachment downloads. |
| Kimi | `planner.plan_assignment(assignment, *, fixture_mode=True)` returns `Plan`. `planner.review_draft(assignment, plan, draft_text, *, fixture_mode=True)` returns `Review`. |
| Yehuda | `deliverable.draft_and_review(assignment, plan, *, client=None)` returns the draft and review. `deliverable.render_pdf(draft_text, output_path, *, max_pages=None)` returns a `Path`. |
| Viri | `main.run_demo(output_dir, approve=None, *, lm_studio=False)` returns a `Receipt` or `None` if approval is declined. `submit.submit_assignment(assignment, artifact_path)` simulates submission. |

`contracts.py` defines the shared records. Use ISO 8601 deadlines with an offset where available and `None` when unknown. Use `unknown` when the submission status is unavailable. Keep fixture mode runnable throughout integration.

## iClass discovery

To check iClass once using the read-only watcher, install Playwright in the activated environment and save a session:

```sh
python -m pip install playwright
python -m playwright install chromium
python monitor.py --login
python watch.py --live --once
```

If the watcher reports an invalid history file, restore a valid backup or move the file aside before restarting. Starting with empty history can repeat earlier alerts or approval prompts. For an end-to-end classroom demo with a real assignment, start LM Studio as described above, then run:

```sh
python main.py --iclass
```

Choose an open assignment by number. Choose one whose full instructions are written in iClass. The monitor captures attachment names only, so the CLI pauses when attachment text is unavailable. Qwen plans, drafts, and reviews locally, then the CLI prints the reviewed text. This mode stops at the reviewed text. The synthetic demo produces the PDF and simulated receipt.

Run `python unattended.py` and choose the instructor-approved test course on first launch. The agent remembers the course and checks the iClass To-Do list every five minutes for eligible assignments in it until Ctrl+C. Individual activity approvals and the offline rehearsal are also available. [Unattended setup and commands](docs/unattended.md)
