"""Seitenmarken (``PdfAnnotation.page_level``): JSON, bounds, migration, region cleanup (synthetic data only)."""

from __future__ import annotations

from korrektor.core.domain.live_mark_migration import detach_live_marks
from korrektor.core.domain.mark_bounds import mark_bounds, mark_is_inside
from korrektor.core.domain.models import (
    ExamProject,
    LiveValue,
    PdfAnnotation,
    RegionAssignment,
    RegionBox,
    StudentExam,
    TaskDefinition,
    utc_now_iso,
)
from korrektor.core.domain.task_regions import cleanup_after_region_change

_PAGE = (0.0, 0.0, 200.0, 300.0)


class _Template:
    def __init__(self, page_number, box):
        self.page_number, self.box = page_number, box


_TEMPLATES = {"r-a": _Template(1, (0.0, 0.0, 100.0, 100.0))}


def _mark(**changes) -> PdfAnnotation:
    base = dict(annotation_id="m", student_pdf="a.pdf", page_number=1, annotation_type="text", content="2", color_hex="#d62828", x=150.0, y=250.0)
    base.update(changes)
    return PdfAnnotation(**base)


def test_page_level_round_trips_and_defaults_to_false_for_older_files():
    mark = _mark(page_level=True, live_value=LiveValue("grade"))
    assert PdfAnnotation.from_dict(mark.to_dict()).page_level is True
    older = mark.to_dict()
    del older["page_level"]
    assert PdfAnnotation.from_dict(older).page_level is False


def test_a_page_mark_is_bounded_by_the_page_not_by_any_region():
    page_mark = _mark(page_level=True)
    assert mark_bounds(page_mark, _TEMPLATES, _PAGE) == _PAGE and mark_is_inside(page_mark, _TEMPLATES, _PAGE)
    assert not mark_is_inside(_mark(page_level=True, x=250.0), _TEMPLATES, _PAGE)
    assert mark_bounds(page_mark, _TEMPLATES, None) is None


def test_region_and_legacy_marks_keep_their_region_bounds():
    assert mark_bounds(_mark(region_id="r-a", x=10.0, y=10.0), _TEMPLATES, _PAGE) == (0.0, 0.0, 100.0, 100.0)
    assert not mark_is_inside(_mark(region_id="r-a"), _TEMPLATES, _PAGE)  # beside its region
    assert mark_bounds(_mark(region_id="r-a", page_number=2), _TEMPLATES, _PAGE) is None  # region is on another page
    assert mark_bounds(_mark(x=10.0, y=10.0), _TEMPLATES, _PAGE) == (0.0, 0.0, 100.0, 100.0)  # legacy, by position
    assert mark_bounds(_mark(), _TEMPLATES, _PAGE) is None


def test_migration_turns_inserted_values_into_page_marks_once_and_leaves_other_marks():
    value = _mark(annotation_id="v", region_id="r-a", task_code="1A", live_value=LiveValue("grade"), sync_group_id="sg-1").to_dict()
    symbol = _mark(annotation_id="s", region_id="r-a", task_code="1A").to_dict()
    raw = {"pdf_annotations": [value, symbol]}

    detach_live_marks(raw)
    once = [dict(item) for item in raw["pdf_annotations"]]
    detach_live_marks(raw)

    assert raw["pdf_annotations"] == once
    migrated, untouched = (PdfAnnotation.from_dict(item) for item in once)
    assert migrated.page_level and migrated.region_id == "" and migrated.task_code == ""
    assert (migrated.x, migrated.y, migrated.page_number, migrated.sync_group_id) == (150.0, 250.0, 1, "sg-1")
    assert not untouched.page_level and untouched.region_id == "r-a" and untouched.task_code == "1A"
    assert detach_live_marks({}) == {}


def test_removing_a_region_keeps_the_page_marks():
    now = utc_now_iso()
    exam = ExamProject(
        exam_id="e", exam_name="Mathe", folder_path="", created_at=now, updated_at=now, standard_page_count=1,
        students=[StudentExam("a", "Anna", "a.pdf", 1)],
        regions=[],
        tasks=[TaskDefinition("1A", "1A", 10.0)],
        pdf_annotations=[_mark(annotation_id="grade", page_level=True, live_value=LiveValue("grade")), _mark(annotation_id="sym", region_id="gone")],
    )
    exam.regions = [RegionAssignment("r-a", "", 1, RegionBox(0, 0, 100, 100), ["1A"], ["A"])]

    cleanup_after_region_change(exam)

    assert [mark.annotation_id for mark in exam.pdf_annotations] == ["grade"]
