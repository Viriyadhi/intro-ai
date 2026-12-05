# Browser drafting demo (proposed Viri handoff)

No API key or OpenAI SDK is needed for browser drafting. A browser session with
ChatGPT access and an operator are needed. Never send unapproved LMS content.
The shared prompt builder accepts approved excerpts in `supplied_inputs`; raw
attachments and private record metadata are not included. Review displayed text
before copying it. The privacy check is a limited safeguard, not a guarantee.

Proposed additive interface (confirm with Viri before integrating main.py):

```python
from deliverable import draft_assignment_in_browser, render_pdf

draft = draft_assignment_in_browser(assignment, plan, supplied_inputs, revision_notes)
# Viri calls Qwen review, handles missing inputs and revision/retry decisions.
# Only when review is ready:
artifact_path = render_pdf(draft, output_path)
```

The CLI displays the prompt, opens https://chatgpt.com/, and waits for the
operator to start a new chat, send the prompt and paste the reply. Finish with
`END_DRAFT` on a line by itself. Blank replies, EOF, cancellation and browser
failure are errors, not successful drafts. On revision call the same function
with review issues; if necessary supply the previous approved draft as an
explicit input. Resolve missing-input plans with Kimi/Viri before review.

The existing `draft_assignment(..., fixture_mode=True)` stays offline; False
still selects the optional OpenAI API adapter. PDF rendering is unchanged.
No automatic posting, browser scraping, clipboard access or submission occurs.

```sh
python -m unittest discover -s tests -p test_browser_drafting.py -v
python -m unittest discover -s tests -v
python main.py
```
