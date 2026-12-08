# Unattended iClass pilot

Run the pilot in one terminal on macOS or Linux. With an instructor-approved test course configured, it polls every five minutes while the computer is awake, prepares reviewed PDFs and submits eligible assignments. Ctrl+C stops it.

## Offline rehearsal

Activate the project's Python environment with ReportLab installed. Run these commands from the repository.

```sh
rehearsal_dir=$(mktemp -d)
python unattended.py --rehearse --once --state-dir "$rehearsal_dir"
python unattended.py --rehearse --once --state-dir "$rehearsal_dir"
```

Both runs should print the same `SIMULATED` receipt and PDF filename. The `rehearsal` subdirectory contains one reviewed PDF and one SQLite state file. The fixture models run inside the process. The mock LMS forgets its history on restart, so an interrupted rehearsal with an unconfirmed upload stays flagged. Start a fresh rehearsal in a new temporary directory if needed.

## Run on the M4

Save the iClass login with `python monitor.py --login` and start the local LM Studio server with Qwen loaded. [Qwen setup](local-qwen-m4.md)

Use course-wide mode only when the instructor has approved automatic submission for **every eligible assignment in the test course**. The first poll includes assignments already open. Later polls pick up new assignments while the process runs.

In the activated environment, run:

```sh
export LMSTUDIO_MODEL='qwen/qwen3.5-9b'
python unattended.py
```

The first launch shows courses with assignments on your iClass To-Do list. Choose the instructor-approved test course by its number in the list. If the course is missing, ask the instructor to post a test assignment in it. The agent remembers your choice and continues checking the To-Do list for work in that course. Run the same command on later launches. Leave the terminal open and press Ctrl+C to stop.

If you previously saved the wrong course, run `python unattended.py --choose-course` to pick again. This keeps your existing PDFs and receipt history. For noninteractive setup, `ICLASS_APPROVED_COURSE_ID` overrides the saved selection for that run.

### Run for selected assignments

When approval covers only specific assignments, pass their activity IDs explicitly with `--approve`. Set `ASSIGNMENT_ID` below to an approved activity ID. This command prepares the PDF for that activity:

```sh
export LMSTUDIO_MODEL='qwen/qwen3.5-9b'
python unattended.py --approve "$ASSIGNMENT_ID"
```

To submit to the instructor-approved activity, add `--submit`. For the first live test, append `--once` and compare the printed `VERIFIED` reference and PDF filename with the assignment’s submission history.

```sh
python unattended.py --approve "$ASSIGNMENT_ID" --submit --once
```

Omit `--once` to keep monitoring and submitting for the approved IDs. When `ICLASS_APPROVED_COURSE_ID` is also set, explicit IDs are limited to that course, and `--approve` still needs `--submit` to upload.

The pilot handles individual assignments with complete instructions in iClass text, a PDF deliverable, an open submission status, and a known future deadline. The renderer supports WinAnsi text. Unavailable attachments, missing student evidence, a different deliverable format, or unresolved review feedback pause the affected assignment. The pilot can revise a draft once from Qwen's feedback. It revisits a paused assignment if its source instructions change. To poll once, append `--once`. To change the interval, use `--interval SECONDS`.

Qwen handles planning, drafting, and review through the local LM Studio server. The agent uses the same model and checklist throughout. If a model request fails, the terminal reports the failure and the next poll retries. The classroom demo uses the same local model.

## State and receipt checks

The default live directory is `~/.iclass-unattended/live`. Both live modes share this history. Reuse the same directory on every restart. The watcher can check a pending receipt for a known assignment in the approved course even after it disappears from discovery. Older records gain a course ID when rediscovery matches the saved source. To check an older pending receipt that disappeared before its course was recorded, use the original explicit-ID mode with the course variable unset. Keep the SQLite file together with its reviewed PDFs. The directory requires owner-only permissions and the process takes an exclusive lock on it. Moving or deleting the live state file loses the record of outstanding submissions.

Before uploading, the pilot rediscovers the assignment, checks the deadline and submission status, checks for changed instructions, verifies the PDF's saved digest, and records the attempt. A receipt requires a final submission history entry for the same assignment and exact generated filename, with a reference for that entry. The state file retains the PDF digest, receipt reference, and confirmation time. After an uncertain result the pilot checks history first, including on restart. It retries the same PDF once, only if the adapter confirms the first attempt did not land and the assignment is still open. An unclear result is reported for inspection.

The live adapter uses the saved student session to reserve an upload, transfer the PDF to an iClass upload URL on the same origin, and submit it to the approved activity. Existing drafts and submissions stop the upload. If iClass returns HTTP 429 or 5xx while reserving or transferring the PDF, the next poll retries preparation with the same PDF. An empty or unrecognized history after a final submission attempt stays flagged for inspection and upcoming polls recheck it without resubmitting.

The request sequence is based on an [independent Tamkang iClass client](https://github.com/GGQQmax/iclass-api-py/tree/50262d3/iclass_api_detail) and the [TronClass submission history shape](https://github.com/EviterLesRoses2/vibe-learning-in-zju/blob/main/zju-mcp.mjs). Automated tests simulate the server. Tamkang’s live upload destination and receipt still need an instructor-approved test run.
