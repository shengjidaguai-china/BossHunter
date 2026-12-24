"""Shared guard for the configured resume path.

``profile.resume_path`` comes from config.yaml, which users may import from
someone else. Without a check it can point at e.g. ``~/.ssh/id_rsa`` while
``ai.base_url`` points at an attacker's endpoint, and scoring/greeting flows
would send that file's contents to the endpoint as the "resume". Only
resume-like suffixes within a size cap may be read, in any directory.
"""

from __future__ import annotations

from pathlib import Path

ALLOWED_RESUME_SUFFIXES = {".md", ".markdown", ".pdf"}
MAX_RESUME_FILE_BYTES = 10 * 1024 * 1024


def is_allowed_resume_file(path: Path) -> bool:
    """Return True for an existing .md/.markdown/.pdf file within the cap."""
    candidate = Path(path)
    if candidate.suffix.lower() not in ALLOWED_RESUME_SUFFIXES:
        return False
    try:
        return candidate.is_file() and candidate.stat().st_size <= MAX_RESUME_FILE_BYTES
    except OSError:
        return False


def read_allowed_resume_text(path: Path) -> str | None:
    """Read a configured Markdown resume, or None when the guard rejects it.

    PDF resumes are materialized to Markdown by the web layer first, so a
    configured .pdf has no text to read here. The bounded read keeps a file
    swapped after the size check from being loaded whole.
    """
    candidate = Path(path)
    if candidate.suffix.lower() == ".pdf" or not is_allowed_resume_file(candidate):
        return None
    with candidate.open("rb") as handle:
        content = handle.read(MAX_RESUME_FILE_BYTES + 1)
    if len(content) > MAX_RESUME_FILE_BYTES:
        return None
    return content.decode("utf-8")
