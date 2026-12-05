"""Offline PDF rendering checks; Poppler checks run when installed."""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

from contracts import Assignment, Attachment
from deliverable import FIXTURES, draft_assignment, render_pdf
from planner import plan_assignment, review_draft


def extract_text(path: Path) -> str:
    return subprocess.run(
        ["pdftotext", "-enc", "UTF-8", str(path), "-"],
        check=True, capture_output=True, text=True, encoding="utf-8",
    ).stdout


def page_count(path: Path) -> int:
    info = subprocess.run(
        ["pdfinfo", str(path)], check=True, capture_output=True, text=True,
        env={**os.environ, "LC_ALL": "C"},
    ).stdout
    return int(re.search(r"^Pages:\s+(\d+)", info, re.MULTILINE).group(1))


class PdfRendererTests(TestCase):
    def test_creates_pdf_at_caller_path(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "nested folder" / "reviewed.pdf"
            self.assertEqual(render_pdf("New reviewed text", path), path)
            self.assertTrue(path.read_bytes().startswith(b"%PDF-"))

    def test_blank_draft_is_rejected_without_writing(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "blank.pdf"
            with self.assertRaisesRegex(ValueError, "empty draft"):
                render_pdf(" \n\t", path)
            self.assertFalse(path.exists())

    def test_unsupported_font_text_is_rejected_without_writing(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "unsupported.pdf"
            with self.assertRaisesRegex(ValueError, "WinAnsi"):
                render_pdf("中文", path)
            self.assertFalse(path.exists())

    @skipUnless(shutil.which("pdfinfo") and shutil.which("pdftotext"),
                "Install Poppler for PDF page and text verification")
    def test_demo_is_one_page_and_contains_all_text(self):
        data = json.loads((FIXTURES / "assignment_demo.json").read_text(encoding="utf-8"))
        data["attachments"] = tuple(Attachment(**item) for item in data["attachments"])
        assignment = Assignment(**data)
        plan = plan_assignment(assignment)
        draft = draft_assignment(assignment, plan, {})
        self.assertEqual(review_draft(assignment, plan, draft).status, "ready")
        with TemporaryDirectory() as tmp:
            path = render_pdf(draft, Path(tmp) / "demo.pdf")
            self.assertEqual(page_count(path), 1)
            self.assertEqual(extract_text(path).split(), draft.split())

    @skipUnless(shutil.which("pdftotext"), "Install Poppler for text verification")
    def test_non_fixture_text_and_markup_are_rendered_literally(self):
        draft = "Revised text: 3 < 5 & 8 > 2.\n\n<b>Literal markup</b> — café."
        with TemporaryDirectory() as tmp:
            path = render_pdf(draft, Path(tmp) / "revised.pdf")
            self.assertEqual(extract_text(path).split(), draft.split())

    @skipUnless(shutil.which("pdfinfo") and shutil.which("pdftotext"),
                "Install Poppler for PDF page and text verification")
    def test_long_draft_wraps_and_paginates_without_losing_text(self):
        draft = "\n\n".join(f"Paragraph {i}: " + "Reviewed words " * 40 for i in range(35))
        with TemporaryDirectory() as tmp:
            path = render_pdf(draft, Path(tmp) / "long.pdf")
            self.assertGreater(page_count(path), 1)
            self.assertEqual(extract_text(path).split(), draft.split())
