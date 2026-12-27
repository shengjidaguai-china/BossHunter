"""Pure helpers for choosing on-disk resume Markdown filenames."""

from __future__ import annotations

import errno
from pathlib import Path

from bosshunter.web.resume_original import resolve_configured_resume_files


def iter_resume_name_candidates(preferred_name: str):
	"""Yield preferred.md, preferred-2.md, preferred-3.md, ... Pure: no I/O."""
	preferred = Path(str(preferred_name)).name
	if not preferred:
		preferred = "resume.md"
	stem = Path(preferred).stem or "resume"
	suffix = Path(preferred).suffix or ".md"
	yield f"{stem}{suffix}"
	index = 2
	while index < 10_000:
		yield f"{stem}-{index}{suffix}"
		index += 1


def should_overwrite_existing_resume(
	*,
	existing_bytes: bytes,
	new_bytes: bytes,
	is_active_resume: bool,
	no_active_resume: bool = False,
	is_preferred_name: bool = False,
) -> bool:
	"""Decide whether an existing file may be replaced. Pure: no I/O.

	- Identical bytes → reuse/overwrite (idempotent upload)
	- Active configured resume → overwrite (user is replacing current resume)
	- No active resume + preferred stem → reclaim after DELETE (avoid resume-2.md)
	- Otherwise → caller should pick the next candidate name
	"""
	if existing_bytes == new_bytes:
		return True
	if is_active_resume:
		return True
	if no_active_resume and is_preferred_name:
		return True
	return False


def resolve_active_resume_path(raw_path: str | None, base_dir: Path | None = None) -> Path | None:
	"""Return the active Markdown resume path, or None when unset/missing.

	When config still points at a companion PDF, prefer the sibling ``.md`` path
	so a replace upload overwrites the same stem instead of creating ``*-2.md``.

	Relative paths resolve against ``base_dir`` when it is given, never against
	the process working directory.
	"""
	if not raw_path or not str(raw_path).strip():
		return None
	path = Path(str(raw_path).strip())
	if base_dir is not None and not path.is_absolute():
		path = Path(base_dir) / path
	candidates = [path]
	for candidate in candidates:
		try:
			resolved = candidate.resolve()
		except ValueError:
			# Embedded NUL / lone surrogate in a hand-edited config path can
			# never name a file; treat it as unset so an upload can replace it.
			continue
		except OSError:
			continue
		markdown_path, pdf_path = resolve_configured_resume_files(resolved)
		try:
			if markdown_path.is_file():
				return markdown_path.resolve()
			if pdf_path.is_file():
				# PDF-only (or legacy PDF config): treat the MD stem as active for naming.
				return markdown_path.resolve()
			if resolved.is_file():
				return resolved
		except OSError as exc:
			# A component past the filesystem limit can never name a file;
			# other errors (permissions, ...) still surface.
			if exc.errno != errno.ENAMETOOLONG:
				raise
			continue
	return None


def select_resume_markdown_filename(
	resume_dir: Path,
	preferred_name: str,
	new_content: bytes,
	active_resume_path: Path | None,
	*,
	original_pdf_bytes: bytes | None = None,
) -> str:
	"""Pick a Markdown filename under resume_dir, avoiding orphan collisions.

	A candidate stem is occupied when either the ``.md`` file or its companion
	``.pdf`` exists: writing the stem would delete (non-PDF upload) or overwrite
	(PDF upload) that companion. The stem may still be reused when it is the
	active resume, or when every existing artifact is byte-identical to the
	upload. The no-active "reclaim" of the preferred name only applies to a
	lone leftover ``.md`` -- a companion PDF is never reclaimed, because DELETE
	deliberately preserves a PDF-only resume as the sole remaining copy.
	"""
	resume_dir = Path(resume_dir)
	active = Path(active_resume_path).resolve() if active_resume_path else None
	for index, name in enumerate(iter_resume_name_candidates(preferred_name)):
		path = resume_dir / name
		pdf_path = path.with_suffix(".pdf")
		md_exists = path.exists()
		pdf_exists = pdf_path.exists()
		if not md_exists and not pdf_exists:
			return name
		is_active = active is not None and path.resolve() == active
		if is_active:
			return name
		if pdf_exists:
			# Only an identical re-upload of both artifacts may reuse the stem;
			# anything else would silently delete/overwrite the orphan PDF.
			same_pdf = (
				original_pdf_bytes is not None
				and pdf_path.is_file()
				and pdf_path.read_bytes() == original_pdf_bytes
			)
			same_md = not md_exists or (path.is_file() and path.read_bytes() == new_content)
			if same_pdf and same_md:
				return name
			continue
		if not path.is_file():
			continue
		existing = path.read_bytes()
		if should_overwrite_existing_resume(
			existing_bytes=existing,
			new_bytes=new_content,
			is_active_resume=False,
			no_active_resume=active is None,
			is_preferred_name=index == 0,
		):
			return name
	raise RuntimeError("无法分配唯一的简历文件名")
