# iClass assignment agent

The demo reads one synthetic spam-filter assignment, plans and reviews the draft, renders a one-page PDF, and prints a simulated submission receipt.

## Set up and run offline

Use Python 3.10 or newer. Install ReportLab in a local virtual environment, then run the test suite and offline demo.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install reportlab==4.4.9
python -m unittest discover -s tests -v
python main.py
```

The offline run uses fixture planning, drafting, and review. It needs no browser, LM Studio, or API key. The output is `artifacts/demo-001.pdf`. Use `--output-dir PATH` to choose another directory.

## ChatGPT browser handoff

```sh
python main.py --chatgpt-handoff --output-dir artifacts/browser-demo
```

The CLI displays the prompt and opens ChatGPT. Start a new chat, send the prompt, and paste the plain-text reply into the CLI. Enter `END_DRAFT` on a line by itself. If review asks for changes, the CLI makes one more prompt with the feedback and the previous draft. Missing inputs pause the run, and a draft that renders to more than one page is rejected before a receipt is issued.

## Run on Kimi’s M4

Complete the Python setup above. In LM Studio, load the tested Qwen3.5-9B MLX 4-bit build with an 8K context and start its local server. See the [M4 setup notes](docs/local-qwen-m4.md) for the tested configuration. Run these commands from the same activated environment. If `lms ps` shows a different model ID, use that ID for `LMSTUDIO_MODEL`.

```sh
lms ps
export LMSTUDIO_MODEL='qwen/qwen3.5-9b'
python planner.py
python main.py --lm-studio --chatgpt-handoff --output-dir artifacts/m4-demo
```

The last command uses LM Studio for planning and review and your ChatGPT browser session for drafting. Verify that it prints `SIMULATED receipt for demo-001` and open `artifacts/m4-demo/demo-001.pdf` to check the page and text. For command-line verification on macOS, install Poppler with `brew install poppler` and run:

```sh
pdfinfo artifacts/m4-demo/demo-001.pdf
pdftotext artifacts/m4-demo/demo-001.pdf -
```

## Team handoff

Read [AGENTS.md](AGENTS.md) before starting. Branch from the shared baseline on `develop`.

| Owner | Branch | Interfaces |
| --- | --- | --- |
| Fais | `feat/iclass-monitor` | `monitor.discover_assignments(*, fixture_path=None, page=None, download_dir=None)` returns `list[Assignment]`. |
| Kimi | `feat/local-qwen` | `planner.plan_assignment(assignment, *, fixture_mode=True)` returns `Plan`. `planner.review_draft(assignment, plan, draft_text, *, fixture_mode=True)` returns `Review`. |
| Yehuda | `feat/draft-and-pdf` | `deliverable.draft_assignment(assignment, plan, supplied_inputs, revision_notes=(), *, fixture_mode=True)` returns text. `deliverable.draft_assignment_in_browser(assignment, plan, supplied_inputs, revision_notes=())` returns pasted text. `deliverable.render_pdf(draft_text, output_path, *, max_pages=None)` returns a `Path`. |
| Viri | Starter and integration | `main.run_demo(output_dir, approve=None, *, chatgpt_handoff=False, lm_studio=False)` returns a `Receipt` or `None` if approval is declined. `submit.submit_assignment(assignment, artifact_path)` simulates submission in the starter. |

`contracts.py` defines the shared records. Use ISO 8601 deadlines with an offset where available and `None` when unknown. Use `unknown` when the submission status is unavailable. Keep fixture mode runnable throughout integration.

## iClass discovery

Fais's watcher can report new assignments from an authenticated iClass session. Follow the instructions in `python monitor.py --help` and `python watch.py --help`. The drafting CLI uses only the synthetic assignment. SQLite and verified iClass submission are future milestones.
