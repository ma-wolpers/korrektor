"""Write what remains of an exam without persons into a folder of its own, and check it.

The folder then holds a complete exam folder of the new exam (exam file, points,
PDFs with their marks), so `exam_erasure` only has to copy it into place. The
check reads the files back: a remainder that does not match its exam must never
lead to the deletion of the originals.
"""

from __future__ import annotations

from collections.abc import Generator
from dataclasses import dataclass, field, replace
from pathlib import Path

import fitz
from bw_gui.files import atomic_write_json

from korrektor.core.domain.exam_anonymization import AnonymizedExam, AnonymousPerson, AreaPage, anonymize_exam, cover_area
from korrektor.core.domain.live_text import with_current_live_texts
from korrektor.core.domain.mark_bounds import region_areas
from korrektor.core.domain.models import ExamProject, PdfAnnotation, RegionBox
from korrektor.core.domain.pdf_mark_fingerprint import pdf_fingerprints
from korrektor.infrastructure.pdf.area_pages import write_area_pdf
from korrektor.infrastructure.pdf.mark_writeback import write_marks_into_pdf
from korrektor.infrastructure.pdf.pdf_io import open_pdf
from korrektor.infrastructure.rendering.mark_renderer import mark_size_pt
from korrektor.infrastructure.repositories.csv_score_repository import CsvScoreRepository
from korrektor.infrastructure.repositories.json_exam_repository import EXAM_DATA_FILENAME, JsonExamRepository
from korrektor.infrastructure.repositories.pdf_mark_state_repository import PdfMarkStateRepository


Progress = tuple[int, int]
"""Persons done and persons in total."""


@dataclass(slots=True)
class StagedExam:
    """A written but not yet confirmed remainder.

    Attributes:
        source: The original exam.
        result: The new exam and which person became whom; only in memory.
        stage: Folder with the new files.
        mark_states: Records what was written into the PDFs.
        covered: Areas covered by the user, newest last, each with the marks from before; only in memory.
    """

    source: ExamProject
    result: AnonymizedExam
    stage: Path
    mark_states: PdfMarkStateRepository
    covered: list[tuple[AnonymousPerson, AreaPage, list[PdfAnnotation]]] = field(default_factory=list)

    def pages(self) -> list[tuple[AnonymousPerson, AreaPage]]:
        """All pages to look at: the same Bereich of all persons together, as names tend to stand at the same place."""
        found = [(pair, page) for pair in self.result.persons for page in pair.pages]
        return sorted(found, key=lambda item: item[1].page_number)

    def cover(self, pair: AnonymousPerson, page: AreaPage, box: RegionBox) -> None:
        """Leave ``box`` white on a page (with the marks in it) and write that person's PDF and the exam again."""
        self.covered.append((pair, page, self.result.exam.pdf_annotations))
        cover_area(self.result, pair, page, box, mark_size_pt)
        self.write_pdf(pair)
        self.write_exam()

    def uncover_last(self) -> tuple[AnonymousPerson, AreaPage]:
        """Take the newest `cover` back, marks included; returns the page it was on."""
        pair, page, marks = self.covered.pop()
        page.covers.pop()
        self.result.exam.pdf_annotations = marks
        self.write_pdf(pair)
        self.write_exam()
        return pair, page

    def write_pdf(self, pair: AnonymousPerson) -> None:
        """Write one person's new PDF with its marks and record the state, so that nothing is pending later."""
        exam, name = self.result.exam, pair.person.pdf_filename
        write_area_pdf(self.source.folder / pair.source.pdf_filename, pair, self.stage / name)
        marks = [mark for mark in exam.pdf_annotations if mark.student_pdf == name]
        outside = write_marks_into_pdf(self.stage / name, pair.person, marks, region_areas(exam)) if marks else []
        fingerprint = pdf_fingerprints(exam)[name].fingerprint
        self.mark_states.record(self.stage, {name: (fingerprint, [mark.annotation_id for mark in outside])})

    def write_exam(self) -> None:
        """Write the new exam file; its folder is the one it will lie in."""
        atomic_write_json(self.stage / EXAM_DATA_FILENAME, replace(self.result.exam, folder_path=self.source.folder_path).to_dict())


def write_remainder(
    exam: ExamProject, stage: Path, exams: JsonExamRepository, scores: CsvScoreRepository, mark_states: PdfMarkStateRepository
) -> Generator[Progress, None, StagedExam]:
    """Write the exam without persons into ``stage`` and check it by reading it back.

    A generator, because drawing a class takes a while: it yields after every
    person and returns the finished remainder (`sliced_run.SlicedRun`).

    Raises:
        ValueError: A page the exam needs is missing, or the written data does not match (text for the user).
        FileServiceError: A file could not be read or written.
    """
    points = scores.load_scores(exam=exam)
    result = anonymize_exam(replace(exam, pdf_annotations=with_current_live_texts(exam, points)[0]), mark_size_pt)
    staged = StagedExam(exam, result, stage, mark_states)
    for done, pair in enumerate(result.persons, start=1):
        staged.write_pdf(pair)
        yield done, len(result.persons)
    scores.write_renamed_copy(
        exam.folder, stage, {pair.source.student_id: (pair.person.student_id, pair.person.display_name) for pair in result.persons}
    )
    staged.write_exam()
    _check(staged, points, exams, scores)
    return staged


def _check(staged: StagedExam, points: dict[str, dict[str, float]], exams: JsonExamRepository, scores: CsvScoreRepository) -> None:
    """Read the remainder back.

    Raises:
        ValueError: Exam, points or pages differ from what they must be.
    """
    written = exams.load_exam(staged.stage / EXAM_DATA_FILENAME)
    expected = {pair.person.student_id: points[pair.source.student_id] for pair in staged.result.persons if pair.source.student_id in points}
    if scores.load_scores(exam=written) != expected:
        raise ValueError("Die Punkte ohne Namen stimmen nicht mit den ursprünglichen überein.")
    for student in written.students:
        with open_pdf(staged.stage / student.pdf_filename) as document:
            if document.page_count != student.pdf_page_count or _has_text(document):
                raise ValueError(f"{student.pdf_filename}: Die neuen Seiten sind unvollständig.")


def _has_text(document: fitz.Document) -> bool:
    """Whether any page has a text layer; the new pages are pictures and must not have one."""
    return any(page.get_text().strip() for page in document)
