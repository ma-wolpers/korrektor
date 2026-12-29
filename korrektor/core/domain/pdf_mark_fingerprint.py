"""Fingerprint of the marks a working PDF should carry (pure) - decides whether it has to be rewritten.

The stamps in one student PDF (``mark_stamps``) depend on exactly these things:

* the marks of that PDF - every field (position, symbol, colour, size, extent, rotation,
  text; a Superposition's text after ``refresh_live_contents``) and the formulas
  of a comment as they are drawn (``formula_source.mathtext_comment``),
* the boxes of the regions that can hold them (Superseiten-Bereiche and that
  PDF's own Einzelseiten-Bereiche): a mark outside its bounds is not burnt in,
* which places are missing in the scan (they decide on which PDF page a mark lands),
* the way stamps are drawn: ``STAMP_FORMAT_VERSION``, raised whenever
  ``mark_stamps``/``mark_renderer`` change what lands in the PDF.

Same inputs give the same hex digest, whatever the order of marks or keys.
The digest is compared with the one recorded after the last write
(``PdfMarkStateRepository``); this module knows nothing about files.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Iterable

from korrektor.core.domain.formula_source import mathtext_comment
from korrektor.core.domain.mark_kinds import MarkKind
from korrektor.core.domain.models import ExamProject, PdfAnnotation, RegionAssignment

STAMP_FORMAT_VERSION = 2
"""1 = until 2026-12; 2 = no dark line around the marks."""


@dataclass(frozen=True, slots=True)
class PdfMarks:
    """What one working PDF should carry: the digest and how many marks it stands for."""

    fingerprint: str
    mark_count: int


def marks_fingerprint(
    annotations: Iterable[PdfAnnotation], regions: Iterable[RegionAssignment], missing_pages: Iterable[int] = ()
) -> str:
    """SHA-256 (hex) over the marks, the given regions' geometry, the missing pages and ``STAMP_FORMAT_VERSION``.

    Without missing pages and translated formulas the digest is the one of
    older versions, so updating Korrektor does not rewrite every PDF.
    """
    annotations = list(annotations)
    payload = {
        "version": STAMP_FORMAT_VERSION,
        "marks": sorted((annotation.to_dict() for annotation in annotations), key=lambda item: str(item["annotation_id"])),
        "regions": sorted(
            [region.region_id, region.student_pdf, region.page_number, region.box.to_dict()] for region in regions
        ),
    }
    if missing := sorted(missing_pages):
        payload["missing_pages"] = missing
    if formulas := _translated_comments(annotations):
        payload["formulas"] = formulas
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _translated_comments(annotations: Iterable[PdfAnnotation]) -> list[list[str]]:
    """``[annotation_id, drawn text]`` of every comment that is drawn differently from how it is typed."""
    drawn = ((item, mathtext_comment(item.content)) for item in annotations if item.annotation_type == MarkKind.TEXT)
    return sorted([item.annotation_id, text] for item, text in drawn if text != item.content)


def pdf_fingerprints(exam: ExamProject) -> dict[str, PdfMarks]:
    """``{pdf_filename: PdfMarks}`` for every student PDF of ``exam`` (also those without marks).

    A PDF without marks still gets a digest: when its last mark is deleted, its
    stamps must go too. Only the regions that can hold its marks count, so
    changing another person's Einzelseiten-Bereich does not touch this PDF.
    """
    marks: dict[str, list[PdfAnnotation]] = {student.pdf_filename: [] for student in exam.students}
    for annotation in exam.pdf_annotations:
        marks.setdefault(annotation.student_pdf, []).append(annotation)
    missing = {student.pdf_filename: student.missing_pages for student in exam.students}
    result: dict[str, PdfMarks] = {}
    for pdf, items in marks.items():
        regions = [region for region in exam.regions if region.student_pdf in ("", pdf)]
        result[pdf] = PdfMarks(marks_fingerprint(items, regions, missing.get(pdf, ())), len(items))
    return result
