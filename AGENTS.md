# iClass Assignment Monitoring and Submission Agent

Introduction to AI group project for Tamkang University's iClass (TronClass). The project brief calls for monitoring new assignments, interpreting instructions, generating or coordinating responses, and submitting deliverables before the deadline.

## Architecture

The synchronous CLI in `main.py` coordinates planning, drafting, and review. Playwright reads iClass, and the watcher stores its history in JSON. Qwen produces the checklist and reviews draft text through LM Studio. The M4 rehearsal used the Qwen3.5-9B MLX 4-bit build.

For browser drafting, the CLI prints a prompt and opens ChatGPT. The operator sends the prompt and pastes the reply. If input is missing, pause and report what is needed. If review requests a revision, include its issues and the previous draft in the next prompt.

The live iClass demo ends with reviewed text. The offline fixture demo renders a PDF and issues a simulated receipt without browser or model access. SQLite and verified iClass submission are future work. Run the suite with `python -m unittest discover -s tests`.

## Ownership

| Owner | Scope | Handoff |
| --- | --- | --- |
| Fais | `monitor.py`, read-only iClass discovery and extraction | Assignment records |
| Kimi | `planner.py`, Qwen client, planning and review, M4 model setup | Plan and Review |
| Yehuda | `deliverable.py`, drafting prompt and PDF generation | Draft text and rendered PDF path |
| Viri | Shared types, sample fixture, `main.py`, `submit.py`, integration and demo | CLI and simulated receipt |

Read the implementation and README before editing. Raise proposed contract changes with Viri and identify affected callers.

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

- Bring each PR up to date with `develop` and rerun the module tests and offline fixture demo before merging. Check the PDF and simulated receipt.
- For an M4 rehearsal, verify live discovery and the ChatGPT handoff with an approved assignment. Run the fixture demo separately to verify PDF rendering and the simulated receipt. Record the commit, test commands, and results.
