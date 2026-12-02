# iClass Assignment Monitoring and Submission Agent

Introduction to AI group project for Tamkang University's iClass (TronClass). The project brief calls for monitoring new assignments, interpreting instructions, generating or coordinating responses, and submitting deliverables before the deadline.

## Architecture

Use a synchronous Python CLI. Viri's `main.py` coordinates the workflow and uses SQLite for status and receipts. Playwright reads iClass and handles submission. The first local model to test is Qwen3.5-9B Q4_K_M via LM Studio on Kimi's 16 GB M4 Mac. Qwen produces a requirements checklist and reviews draft text. For the demo, the CLI displays a prompt and opens ChatGPT in the browser. The operator starts a new chat, sends the prompt, and pastes the response back into the CLI. The prompt uses the assignment instructions, Qwen checklist, permitted source text, and any review feedback. This handoff needs no cloud API key. Keep the offline fixture demo runnable without opening a browser. Python renders the reviewed text into a PDF. The first demo uses one assignment and one deliverable.

Workflow: discover → plan → draft → review → render → submit → verify. If input is missing, report what is needed and pause that assignment. When review requests a revision, include its issues and the previous draft in the next prompt. Viri's pipeline controls the retry and submission decisions.

Use ordinary Python modules and pytest. Keep the initial CLI small. Add a framework or dependency only when a concrete task needs it.

## Ownership

| Owner | Branch | Scope | Handoff |
| --- | --- | --- | --- |
| Fais | `feat/iclass-monitor` | `monitor.py`, read-only iClass discovery and extraction | Assignment records |
| Kimi | `feat/local-qwen` | `planner.py`, Qwen client, planning and review, M4 model setup | Plan and Review |
| Yehuda | `feat/draft-and-pdf` | `deliverable.py`, drafting prompt and PDF generation | Draft text and rendered PDF path |
| Viri | Starter PR and integration branch | Shared types, sample fixture, `main.py`, SQLite, `submit.py`, integration and demo | One runnable CLI and verified or simulated receipt |

Viri's starter PR defines the exact synchronous function signatures, types, dependencies, and test commands. Read the implementation and README before editing. Raise proposed contract changes with Viri and identify affected callers. If the starter code is missing, report what is missing. Fixture-based milestones can continue once the relevant interface is agreed.

Expected handoff shapes:

- **Assignment** carries assignment ID, course, title, URL, deadline with an offset when known, description, assignment type, submission status, and attachments. Attachments can include name, local path, and extracted text. Preserve unknown values.
- **Plan** carries assignment ID, requirements, deliverable format, and missing inputs.
- **Review** carries a status of `ready`, `needs_revision`, or `needs_input`, plus actionable issues. Qwen reviews the pasted draft as plain text. Write each issue as one concrete change, so the CLI can copy the issues into the revision prompt unchanged.
- **Deliverable** passes draft text to review. Rendering returns the finished PDF path when called.
- **Receipt** records the submission outcome and whether it came from a mock or live environment.

## iClass evidence

- Home → Activity Stream shows publish and reminder entries for the same assignment. Deduplicate by verified stable assignment ID or assignment URL. Verify how pagination works in the browser.
- Submission Content contains Activity Time, assignment type, and sometimes a description or downloadable attachments. The agent project detail page and to-do list showed December 7 at 13:00, while a stream reminder showed December 1 at 11:10. For the prototype, prefer the detail page and report the disagreement.
- Math for ML's In-class exercise 11 mml showed a DOCX attachment and a submitted status. The recorded manual upload went through My Submission → Submit → Add File → Confirm → final Submit. Submission History recorded it at 16:07 Taiwan time on November 30, 2026. Use this as a reference for read and write flows. Verify actual browser locators independently.
- The Team Development reflection asks for actual participation details. If they're missing, report the missing input. Use only evidence supplied by the student.

## Work in milestones

1. Read this file, the README, the shared types, and the demo fixture. Inspect your module and its callers before writing code.
2. Work only on the milestone requested and only in your assigned scope. Use the smallest change that can be run and checked.
3. Use observed markup, fixture data, or verified documentation. Mark live selectors, API behavior, and model behavior as unverified until tested. When an interface or requirement is unclear, state the decision needed and continue independent work.
4. Run the relevant module checks and the shared fixture demo when available. Report what changed, what passed, what remains unverified, and the proposed commit message. Wait for your teammate to ask for the next milestone.
5. Keep credentials, cookies, private LMS content, and live data outside Git. Use sanitized fixtures. Send only the text and source material permitted for drafting. Keep fixture runs independent of account access. Use a mock LMS or an authorized test assignment for submission smoke tests.

## Merge workflow

- Viri merges the starter PR first, with `fixtures/assignment_demo.json` for the synthetic spam-filter assignment and a runnable fixture pipeline.
- Each owner branches from that baseline, opens a draft PR, and records test commands and outcomes. Keep adapters replaceable with fakes.
- Bring each PR up to date with `develop` and rerun its module tests and the full fixture demo before merging. The demo should produce a readable PDF and a labeled simulated receipt without live services.
- On Kimi's M4, run the merged workflow from a clean checkout using the agreed live or test services. Check discovery, Qwen planning, the ChatGPT browser handoff, Qwen review, PDF generation, and the submission receipt. Confirm the receipt corresponds to the current attempt before reporting success. Recheck submission history before retrying an uncertain submission. Report any unavailable service or untested step explicitly.
