"""Fais owns assignment discovery."""

import json
from pathlib import Path
from typing import TYPE_CHECKING

from contracts import Assignment, Attachment

if TYPE_CHECKING:
    from playwright.sync_api import Page


def discover_assignments(
    *,
    fixture_path: Path | None = None,
    page: "Page | None" = None,
    download_dir: Path | None = None,
) -> list[Assignment]:
    """Use either the fixture path or an authenticated page and download directory."""
    if fixture_path is None:
        raise NotImplementedError("Live iClass monitoring is a later milestone.")
    if page is not None or download_dir is not None:
        raise ValueError("Fixture discovery takes only fixture_path.")

    record = json.loads(fixture_path.read_text(encoding="utf-8"))
    record["attachments"] = tuple(Attachment(**item) for item in record["attachments"])
    return [Assignment(**record)]
