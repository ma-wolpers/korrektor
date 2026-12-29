"""An invented exam folder with everything that can name a person (used by the deletion tests)."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import fitz
from stammbuch.course_key import CourseKey
from stammbuch.retention import RetentionPolicy

from korrektor.core.domain.course_grades import CourseGrades
from korrektor.core.domain.models import (
    LiveValue,
    PdfAnnotation,
    PersonTaskCompletion,
    RegionAssignment,
    RegionBox,
    StudentExam,
    TaskDefinition,
    ExamProject,
)
from korrektor.core.domain.student_absence import student_absence
from korrektor.core.domain.student_result import compute_student_result
from korrektor.infrastructure.pdf.pdf_replacement import BACKUP_DIR_NAME

POLICY = RetentionPolicy()
DUE = date(2027, 9, 20)
"""Six weeks after the end of 2026/27 have passed."""
NAMES = ("Annika", "Testmann", "Bjarne", "Probe", "Clara", "Muster")
SECRETS = (*NAMES, "gr6", "annika-testmann", "alte-id")
NAME_FIELD = RegionBox(40, 40, 300, 90)
FOREIGN_FILE = "Klassensatz.pdf"
EXPORT_FILE = "KA 1 gr6_punkte_export.csv"


def _page(document: fitz.Document, *texts: tuple[int, int, str]) -> None:
    """Add an A4 page with ``(x, y, text)``."""
    page = document.new_page(width=595, height=842)
    for x, y, text in texts:
        page.insert_text((x, y), text, fontsize=18)


def _pdf(path: Path, name: str, *, second_page: bool = True, extra: bool = False) -> None:
    """A scan: name line inside the first Bereich, a black bar in the name field, then the other pages."""
    document = fitz.open()
    _page(document, (50, 80, name), (60, 200, "Loesung A"))
    document[0].draw_rect(fitz.Rect(200, 45, 290, 85), fill=(0, 0, 0))
    if second_page:
        _page(document, (60, 100, "Loesung B"), (60, 800, f"Rand {name}"))
    if extra:
        _page(document, (60, 100, "Loesung C"))
    document.set_metadata({"author": name, "title": name})
    document.save(path)
    document.close()


def _mark(pdf: str, number: int, region: str, **values) -> PdfAnnotation:
    """A mark with an id that must not survive."""
    data = {
        "annotation_type": "symbol", "content": "✓", "color_hex": "#d62828", "x": 100.0, "y": 200.0, "page_number": 1,
        "task_code": "1A", "region_id": region, **values,
    }
    return PdfAnnotation(annotation_id=f"alte-id-{number}", student_pdf=pdf, **data)


def build_exam_folder(repositories, tmp_path: Path, **changes) -> Path:
    """Create the folder and save the exam; returns the exam file.

    Three persons: Annika (complete), Bjarne (with an own Einzelseite), Clara (page 2
    missing in the scan). Region A overlaps the name field.
    """
    exams, scores, _states = repositories
    folder = tmp_path / "Klausurordner"  # keeps its name (GRENZE in exam_erasure)
    folder.mkdir()
    _pdf(folder / "Annika_Testmann.pdf", "Annika Testmann")
    _pdf(folder / "Bjarne_Probe.pdf", "Bjarne Probe", extra=True)
    _pdf(folder / "Clara_Muster.pdf", "Clara Muster", second_page=False)
    _pdf(folder / FOREIGN_FILE, "Annika Testmann")
    (folder / EXPORT_FILE).write_text("Annika Testmann;3", encoding="utf-8")
    backup = folder / BACKUP_DIR_NAME / "2026-10-01" / "roh"
    backup.mkdir(parents=True)
    _pdf(backup / ".Annika_Testmann_roh.pdf", "Annika Testmann")
    (folder / "korrektor_klausur.json.migriert").write_text("Annika Testmann", encoding="utf-8")
    exam = ExamProject(
        exam_id="ka-1-gr6-alte-id", exam_name="KA 1 gr6", folder_path=str(folder),
        created_at="2026-10-01T08:00:00.000000Z", updated_at="2026-10-01T08:00:00.000000Z", standard_page_count=2,
        students=[
            StudentExam("annika-testmann", "Annika Testmann", "Annika_Testmann.pdf", 2, person_id="alte-id-person"),
            StudentExam("bjarne-probe", "Bjarne Probe", "Bjarne_Probe.pdf", 3),
            StudentExam("clara-muster", "Clara Muster", "Clara_Muster.pdf", 1, missing_pages=(2,)),
        ],
        regions=[
            RegionAssignment("alte-id-b", "", 2, RegionBox(40, 60, 560, 300), ["1B"], ["B"], True),
            RegionAssignment("alte-id-a", "", 1, RegionBox(40, 60, 560, 400), ["1A"], ["A"], True),
            RegionAssignment("alte-id-c", "Bjarne_Probe.pdf", 3, RegionBox(40, 60, 560, 300), ["2"], ["C"], True),
        ],
        tasks=[TaskDefinition("1A", "Terme", 4), TaskDefinition("1B", "Terme", 3), TaskDefinition("2", "Graph", 5)],
        person_task_completions=[PersonTaskCompletion("annika-testmann", "1A"), PersonTaskCompletion("clara-muster", "1A")],
        task_comments={"annika-testmann": {"1A": "Prima, Annika!"}, "bjarne-probe": {"2": "Bitte Rechenweg zeigen."}},
        expectation_ticks={"bjarne-probe": {"1A": [0, 2]}},
        pdf_annotations=[
            _mark("Annika_Testmann.pdf", 1, "alte-id-a"),
            _mark("Annika_Testmann.pdf", 2, "alte-id-a", annotation_type="text", content="Von Bjarne abgeschrieben?", y=300.0),
            _mark("Annika_Testmann.pdf", 3, "", page_number=1, page_level=True, y=700.0, task_code=""),
            _mark("Bjarne_Probe.pdf", 4, "alte-id-c", page_number=3, task_code="2"),
            _mark("Bjarne_Probe.pdf", 5, "", page_number=1, page_level=True, task_code="", annotation_type="text", content="alt",
                  live_value=LiveValue("points", ("1A",))),
        ],
        name_region=NAME_FIELD,
        course=CourseKey.parse("Mat gr6 26-2"),
        course_grades=CourseGrades("Trendnote", {"annika-testmann": "2"}),
    )
    for key, value in changes.items():
        setattr(exam, key, value)
    exam_file = exams.save_exam(exam)
    for student, points in (("annika-testmann", {"1A": 4, "1B": 2.5}), ("bjarne-probe", {"1A": 1, "1B": 0, "2": 5}), ("clara-muster", {"1A": 3})):
        for code, value in points.items():
            scores.save_score(exam=exam, student_id=student, task_code=code, points=value, max_points=5)
    return exam_file


def results_without_names(repositories, exam: ExamProject) -> list:
    """The evaluation of every person without id and name, in an order that does not depend on them."""
    scores = repositories[1].load_scores(exam=exam)
    rows = []
    for student in exam.students:
        points = scores.get(student.student_id, {})
        result = compute_student_result(
            student_id="", display_name="", scores_by_task=points, all_tasks=exam.tasks, categories=[], category_assignments={},
            grading_scale_snapshot=None, course_grade=None, class_notes={}, absence=student_absence(exam, student, points),
        )
        rows.append((result.total_achieved_points, result.total_max_points, [(t.task_code, t.achieved_points, t.is_absent) for t in result.task_results]))
    return sorted(rows)


def traces(root: Path, *ignored: str) -> list[str]:
    """Where a name or old id still stands below ``root``: file names, contents, PDF text, annotations and metadata."""
    found = []
    for path in sorted(root.rglob("*")):
        if path.name in ignored:
            continue
        contents = [path.name]
        if path.is_file():
            data = path.read_bytes()
            contents.append(data.decode("utf-8", errors="ignore"))
            if path.suffix == ".pdf":
                with fitz.open(stream=data) as document:
                    contents.append(str(document.metadata))
                    contents += [page.get_text() + str([annot.info for annot in page.annots()]) for page in document]
        found += [f"{path.relative_to(root)}: {secret}" for secret in SECRETS if any(secret.casefold() in text.casefold() for text in contents)]
    return found
