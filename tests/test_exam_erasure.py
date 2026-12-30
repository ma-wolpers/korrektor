"""Löschfristen: the exam without persons, deletion, interruption at every step (invented data, no window)."""

from __future__ import annotations

import random
from dataclasses import replace
from pathlib import Path

import fitz
import pytest
from anonymization_fixtures import DUE, EXPORT_FILE, FOREIGN_FILE, POLICY, build_exam_folder, results_without_names, traces
from bw_gui.files import FileServiceError
from catalog_fixtures import catalog_data
from stammbuch.retention import Deferral, RetentionState

from korrektor.core.domain.catalog_link import CatalogLink
from korrektor.core.domain.exam_anonymization import anonymize_exam
from korrektor.core.domain.print_layout import TEMPLATE_DIR_NAME, layout_from_dict
from korrektor.core.domain.exam_retention import ExamOrigin, exam_retentions
from korrektor.core.domain.mark_geometry import InkPath
from korrektor.core.domain.models import PdfAnnotation, RegionBox
from korrektor.core.domain.pdf_mark_fingerprint import pdf_fingerprints
from korrektor.infrastructure.rendering.mark_renderer import mark_size_pt
from korrektor.infrastructure.repositories import exam_erasure
from korrektor.infrastructure.repositories.csv_score_repository import CsvScoreRepository
from korrektor.infrastructure.repositories.exam_erasure import STAGE_DIRNAME, ExamErasure
from korrektor.infrastructure.repositories.json_exam_repository import JsonExamRepository
from korrektor.infrastructure.repositories.pdf_mark_state_repository import PdfMarkStateRepository


@pytest.fixture
def repositories(tmp_path):
    return JsonExamRepository(tmp_path / "liste"), CsvScoreRepository(), PdfMarkStateRepository()


@pytest.fixture
def exam_file(repositories, tmp_path) -> Path:
    file = build_exam_folder(repositories, tmp_path)
    (tmp_path / "liste" / "ka-1-gr6-alte-id.json.migriert").write_text("Annika Testmann", encoding="utf-8")
    return file


@pytest.fixture
def erasure(repositories) -> ExamErasure:
    return ExamErasure(*repositories)


def _staged(erasure, exam_file):
    """Run the generator to its end."""
    steps = erasure.stage(exam_file)
    while True:
        try:
            next(steps)
        except StopIteration as stop:
            return stop.value


def _listed(repositories) -> list:
    exams = repositories[0]
    return [exams.load_exam(file) for file in exams.list_exam_files()]


# --- The exam without persons -------------------------------------------------


def test_every_region_becomes_a_page_at_the_same_place_for_everybody(repositories, exam_file):
    result = anonymize_exam(repositories[0].load_exam(exam_file), mark_size_pt, rng=random.Random(1))
    by_old = {pair.source.display_name: pair for pair in result.persons}

    assert {name: [(p.source_page, p.page_number) for p in pair.pages] for name, pair in by_old.items()} == {
        "Annika Testmann": [(1, 1), (2, 2)], "Bjarne Probe": [(1, 1), (2, 2), (3, 3)], "Clara Muster": [(1, 1)],
    }
    assert by_old["Clara Muster"].person.missing_pages == (2,)
    assert [(r.page_number, r.task_codes, r.student_pdf != "", r.assigned_area_codes) for r in result.exam.regions] == [
        (1, ["1A"], False, ["A"]), (2, ["1B"], False, ["B"]), (3, ["2"], True, ["C"]),
    ]
    assert (result.exam.regions[0].box.x1, result.exam.regions[0].box.y1) == (520, 340)


def test_marks_move_with_their_region_and_the_margin_goes(repositories, exam_file):
    result = anonymize_exam(repositories[0].load_exam(exam_file), mark_size_pt, rng=random.Random(1))

    assert result.dropped_marks == 1, "die Seitenmarke am unteren Rand liegt in keinem Bereich"
    assert sorted((m.x, m.y, m.page_number, m.page_level) for m in result.exam.pdf_annotations) == [
        (60, 140, 1, False), (60, 140, 1, True), (60, 140, 3, False), (60, 240, 1, False),
    ]
    assert [(hit.place, hit.words) for hit in result.replaced_names] == [("Text auf der Seite zu 1A", ("Bjarne",)), ("Kommentar zu 1A", ("Annika",))]
    assert "Prima, [Name]!" in str(result.exam.task_comments)


def test_person_without_any_region_gets_one_blank_page_that_is_not_open(repositories, tmp_path):
    exam = repositories[0].load_exam(build_exam_folder(repositories, tmp_path))
    exam.regions = [region for region in exam.regions if region.student_pdf]
    result = anonymize_exam(exam, mark_size_pt, rng=random.Random(1))
    blank = [pair.person for pair in result.persons if not pair.pages]

    assert len(blank) == 2 and all(student.pdf_page_count == 1 for student in blank)
    assert {(page.student_pdf, page.page_number) for page in result.exam.unscored_pages} == {(student.pdf_filename, 1) for student in blank}


# --- Deleting -----------------------------------------------------------------


def test_nothing_in_the_folder_names_anybody_and_the_evaluation_stays(repositories, exam_file, erasure, tmp_path):
    before = results_without_names(repositories, repositories[0].load_exam(exam_file))

    foreign = erasure.confirm(_staged(erasure, exam_file))

    assert foreign == [FOREIGN_FILE], "der Scan der ganzen Klasse wird genannt, nicht gelöscht"
    root = exam_file.parent
    assert [hit for hit in traces(root) if FOREIGN_FILE not in hit] == []
    assert not (root / STAGE_DIRNAME).exists() and not (root / EXPORT_FILE).exists()
    listed = [path.name for path in (tmp_path / "liste").iterdir()]
    assert listed == ["known_exams.json"]
    [exam] = _listed(repositories)
    assert exam.is_anonymized and exam.exam_name == "KA 1 (26-2)" and exam.subject == "Mathematik" and exam.course is None
    assert results_without_names(repositories, exam) == before
    assert repositories[2].pending(root, pdf_fingerprints(exam)) == [], "die Markierungen stehen schon in den PDFs"


def test_name_field_is_white_in_the_pixels_even_inside_a_region(repositories, exam_file, erasure):
    staged = _staged(erasure, exam_file)
    pair = next(pair for pair in staged.result.persons if pair.source.display_name == "Annika Testmann")
    with fitz.open(staged.stage / pair.person.pdf_filename) as document:
        page = document[0]
        assert not page.get_text().strip()
        # Name field 40..300 x 40..90 on the page, region from (40, 60): 0..260 x 0..30 on the new page.
        field = page.get_pixmap(clip=fitz.Rect(1, 1, 259, 28), annots=False)
        rest = page.get_pixmap(clip=fitz.Rect(10, 110, 200, 160), annots=False)
    assert min(field.samples) > 250, "schwarzer Balken und Name lägen genau hier"
    assert min(rest.samples) < 100, "die Lösung ist noch da"


def test_covered_area_is_white_and_its_marks_are_gone_from_the_data(repositories, exam_file, erasure):
    staged = _staged(erasure, exam_file)
    pair, page = next((pair, page) for pair, page in staged.pages() if pair.source.display_name == "Annika Testmann")
    staged.cover(pair, page, RegionBox(0, 100, 300, 300))
    erasure.confirm(staged)

    [exam] = _listed(repositories)
    pdf = pair.person.pdf_filename
    assert [mark for mark in exam.pdf_annotations if mark.student_pdf == pdf] == []
    with fitz.open(exam.folder / pdf) as document:
        assert min(document[0].get_pixmap(clip=fitz.Rect(2, 102, 298, 298)).samples) > 250


def test_a_text_reaching_into_a_covered_area_goes_as_a_whole(repositories, exam_file, erasure):
    """Its centre lies outside: before, the text stayed in the data and stood on top of the white with all its words."""
    staged = _staged(erasure, exam_file)
    pair, page = next((pair, page) for pair, page in staged.pages() if pair.source.display_name == "Annika Testmann")
    exam = staged.result.exam
    text = next(mark for mark in exam.pdf_annotations if mark.is_free_text)
    place = {"student_pdf": pair.person.pdf_filename, "page_number": page.page_number, "x": 150.0, "y": 60.0}
    long_text = replace(text, annotation_id="lang", content="Spitzname steht links", font_size=12.0, **place)
    far_text = replace(long_text, annotation_id="fern", y=100.0)
    tick = replace(long_text, annotation_id="haken", annotation_type="symbol", content="✓")
    exam.pdf_annotations = [long_text, far_text, tick]
    width, height = mark_size_pt(long_text)

    staged.cover(pair, page, RegionBox(0, 50, 150 - width / 2 + 3, 60 + height / 2))

    assert [mark.annotation_id for mark in staged.result.exam.pdf_annotations] == ["fern", "haken"]


def _stroke(near: PdfAnnotation, name: str, x: float, y: float, half_width: float = 40.0) -> PdfAnnotation:
    """A level freehand stroke around ``(x, y)`` on the page of ``near``."""
    path = InkPath(((-half_width, 0.0), (half_width, 0.0)))
    return replace(near, annotation_id=name, annotation_type="ink", content="", geometry=path, x=x, y=y, font_size=20.0)


def test_a_stroke_on_the_name_field_goes_and_one_beside_it_stays(repositories, exam_file):
    """Handwriting may be a name and cannot be replaced; on the white of the field it would be readable."""
    exam = repositories[0].load_exam(exam_file)
    near = next(mark for mark in exam.pdf_annotations if mark.page_number == 1 and mark.is_free_text)
    region = next(region for region in exam.regions if region.region_id == near.region_id).box
    exam.name_region, exam.name_region_page = RegionBox(region.x0 + 100, region.y0 + 50, region.x0 + 200, region.y0 + 70), 1
    middle = region.y0 + 60
    exam.pdf_annotations = [
        _stroke(near, "darauf", region.x0 + 150, middle),
        _stroke(near, "ragt hinein", region.x0 + 65, middle),  # its middle lies beside the field
        _stroke(near, "daneben", region.x0 + 50, middle),
    ]

    result = anonymize_exam(exam, mark_size_pt, rng=random.Random(1))

    assert result.dropped_marks == 2 and [round(mark.x) for mark in result.exam.pdf_annotations] == [50]


def test_a_stroke_reaching_into_a_covered_area_goes(repositories, exam_file, erasure):
    staged = _staged(erasure, exam_file)
    pair, page = next((pair, page) for pair, page in staged.pages() if pair.source.display_name == "Annika Testmann")
    near = replace(
        next(mark for mark in staged.result.exam.pdf_annotations if mark.is_free_text),
        student_pdf=pair.person.pdf_filename, page_number=page.page_number,
    )
    staged.result.exam.pdf_annotations = [_stroke(near, "ragt hinein", 150.0, 60.0), _stroke(near, "daneben", 150.0, 100.0)]

    staged.cover(pair, page, RegionBox(0, 50, 115, 70))

    assert [mark.annotation_id for mark in staged.result.exam.pdf_annotations] == ["daneben"]


def test_discarding_changes_nothing(repositories, exam_file, erasure):
    before = {path: path.read_bytes() for path in exam_file.parent.rglob("*") if path.is_file()}
    erasure.discard(_staged(erasure, exam_file))
    assert {path: path.read_bytes() for path in exam_file.parent.rglob("*") if path.is_file()} == before


def test_covering_can_be_taken_back(repositories, exam_file, erasure):
    staged = _staged(erasure, exam_file)
    pair, page = next((pair, page) for pair, page in staged.pages() if pair.source.display_name == "Annika Testmann")
    marks = list(staged.result.exam.pdf_annotations)
    fixed = list(page.covers)
    staged.cover(pair, page, RegionBox(0, 100, 300, 300))
    assert staged.uncover_last() == (pair, page)

    assert staged.result.exam.pdf_annotations == marks and page.covers == fixed and not staged.covered
    with fitz.open(staged.stage / pair.person.pdf_filename) as document:
        assert min(document[0].get_pixmap(clip=fitz.Rect(2, 102, 298, 298)).samples) < 100


def test_cancelling_the_preparation_leaves_nothing_behind(exam_file, erasure):
    steps = erasure.stage(exam_file)
    assert next(steps) == (1, 3)
    steps.close()
    assert not (exam_file.parent / STAGE_DIRNAME).exists()


def test_missing_scan_page_stops_before_anything_is_deleted(repositories, exam_file, erasure):
    (exam_file.parent / "Clara_Muster.pdf").unlink()
    with pytest.raises(FileServiceError):
        _staged(erasure, exam_file)
    assert (exam_file.parent / "Annika_Testmann.pdf").exists() and not (exam_file.parent / STAGE_DIRNAME).exists()


def test_erase_leaves_only_foreign_files(repositories, exam_file, erasure):
    assert erasure.erase(exam_file) == [FOREIGN_FILE]
    assert [path.name for path in exam_file.parent.iterdir()] == [FOREIGN_FILE]
    assert _listed(repositories) == []


def _with_templates(repositories, exam_file) -> Path:
    """Link the exam to a printed exam and solution whose copies lie in ``.korrektor_vorlage`` (no person in them)."""
    exams = repositories[0]
    exam = exams.load_exam(exam_file)
    task = layout_from_dict({"status": "ok", "pages": [{"width": 595.3, "height": 841.9}]}, template=".korrektor_vorlage/aaaa/vorlage.pdf")
    solution = replace(task, template=".korrektor_vorlage/bbbb/loesung.pdf")
    for layout in (task, solution):
        copy = exam_file.parent / layout.template
        copy.parent.mkdir(parents=True)
        copy.write_bytes(b"%PDF leere Klausur")
    exam.catalog_link = CatalogLink("C:/blattwerk/KA 1.kbw", "t", catalog_data(), task, solution)
    exams.save_exam(exam)
    return exam_file.parent / TEMPLATE_DIR_NAME


def test_the_exam_without_persons_keeps_the_template_copies_and_the_solution_layout(repositories, exam_file, erasure):
    templates = _with_templates(repositories, exam_file)
    assert erasure.confirm(_staged(erasure, exam_file)) == [FOREIGN_FILE]  # the copies are Korrektor's own, not unknown
    [exam] = _listed(repositories)
    assert exam.catalog_link.layout is None, "die neuen Seiten sind selbst die Bereiche"
    assert exam.catalog_link.solution_layout.template == ".korrektor_vorlage/bbbb/loesung.pdf"
    assert (exam_file.parent / exam.catalog_link.solution_layout.template).is_file() and templates.is_dir()


def test_erase_takes_the_template_copies_along(repositories, exam_file, erasure):
    templates = _with_templates(repositories, exam_file)
    assert erasure.erase(exam_file) == [FOREIGN_FILE]
    assert not templates.exists()


@pytest.mark.parametrize("keeps", [True, False])
@pytest.mark.parametrize("fail_at", range(1, 19))
def test_interrupted_deletion_is_finished_or_repeated(repositories, exam_file, erasure, monkeypatch, fail_at, keeps):
    """Whatever file step fails: after the next start and run nothing is left, and nothing is lost before the decision."""
    calls = {"n": 0}

    def interrupted(original):
        def call(*args, **kwargs):
            calls["n"] += 1
            if calls["n"] == fail_at:
                raise FileServiceError("Strom weg")
            return original(*args, **kwargs)

        return call

    staged = _staged(erasure, exam_file) if keeps else None
    with monkeypatch.context() as patched:
        for name in ("atomic_write_json", "copy_file", "delete_file", "delete_tree"):
            patched.setattr(exam_erasure, name, interrupted(getattr(exam_erasure, name)))
        for name in ("register", "unregister"):
            patched.setattr(repositories[0].registry, name, interrupted(getattr(repositories[0].registry, name)))
        try:
            erasure.confirm(staged) if keeps else erasure.erase(exam_file)
        except FileServiceError:
            pass
        else:
            assert calls["n"] < fail_at

    erasure.resume()
    if (exam_file.parent / "Annika_Testmann.pdf").exists():  # not decided yet: everything is still there
        assert not repositories[0].load_exam(exam_file).is_anonymized
        erasure.confirm(_staged(erasure, exam_file)) if keeps else erasure.erase(exam_file)
    assert [hit for hit in traces(exam_file.parent) if FOREIGN_FILE not in hit] == []
    if keeps:
        [exam] = _listed(repositories)
        assert exam.is_anonymized and all((exam.folder / student.pdf_filename).exists() for student in exam.students)
    else:
        assert not exam_file.exists()


# --- Periods ------------------------------------------------------------------


def test_period_follows_course_creation_date_and_final_exam(repositories, exam_file):
    exam = repositories[0].load_exam(exam_file)

    def state(**changes):
        for key, value in changes.items():
            setattr(exam, key, value)
        items = exam_retentions([(exam.exam_id, exam.exam_name, ExamOrigin.of(exam))], POLICY, DUE, {})
        return [(item.status.state, item.is_estimated) for item in items]

    assert state() == [(RetentionState.DUE, False)]
    assert state(is_final_exam=True) == [(RetentionState.RUNNING, False)]
    assert state(is_final_exam=False, course=None) == [(RetentionState.DUE, True)]
    assert state(created_at="2027-09-01T08:00:00.000000Z") == [(RetentionState.RUNNING, True)]
    assert state(is_anonymized=True) == []


def test_postponed_exam_is_not_due(repositories, exam_file):
    exam = repositories[0].load_exam(exam_file)
    deferral = Deferral(DUE.replace(month=12), "Widerspruch läuft")
    [item] = exam_retentions([(exam.exam_id, "KA", ExamOrigin.of(exam))], POLICY, DUE, {f"klausur:{exam.exam_id}": deferral})
    assert item.status.state is RetentionState.DEFERRED
