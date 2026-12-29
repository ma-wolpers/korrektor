import copy

import pytest

from korrektor.core.domain.models import SCHEMA_VERSION, ExamProject
from korrektor.core.domain.schema_migration import migrate_schema
from korrektor.core.domain.task_regions import superseiten_page_violations
from korrektor.core.domain.validation import ExamStructureError, validate_regions


def _base_raw_exam() -> dict[str, object]:
    return {
        "exam_id": "exam-1",
        "exam_name": "Mathe",
        "folder_path": "A:/tmp/exam",
        "created_at": "2025-01-01T00:00:00.000000Z",
        "updated_at": "2025-01-01T00:00:00.000000Z",
        "standard_page_count": 2,
        "students": [
            {
                "student_id": "alice",
                "display_name": "Alice",
                "pdf_filename": "Alice.pdf",
                "page_count": 3,
                "extra_pages": [3],
            }
        ],
        "regions": [
            {
                "region_id": "tpl-1",
                "student_pdf": "",
                "page_number": 1,
                "box": {"x0": 10, "y0": 20, "x1": 120, "y1": 180},
                "tasks": [
                    {"code": "A1", "name": "Aufgabe 1", "max_points": 4.0},
                ],
                "assigned_area_codes": ["A"],
                "is_read_complete": True,
                "is_corrected": False,
                "is_extra_page": False,
            }
        ],
        "extra_page_assignments": [
            {
                "assignment_id": "ex-1",
                "student_pdf": "Alice.pdf",
                "page_number": 3,
                "box": {"x0": 5, "y0": 5, "x1": 100, "y1": 100},
                "assigned_area_codes": ["A"],
                "is_read_complete": True,
                "is_corrected": False,
            }
        ],
        "person_area_completions": [
            {
                "student_id": "alice",
                "region_id": "tpl-1",
                "is_finished": True,
            }
        ],
        "task_comments": {
            "alice": {
                "A1": "Sauber gerechnet.",
            }
        },
        "pdf_annotations": [
            {
                "annotation_id": "ann-1",
                "student_pdf": "Alice.pdf",
                "page_number": 1,
                "annotation_type": "symbol",
                "content": "✓",
                "color_hex": "#d62828",
                "x": 33.5,
                "y": 72.25,
                "task_code": "A1",
                "region_id": "tpl-1",
                "font_size": 26.0,
                "rotation_deg": 15.0,
                "sync_group_id": "sg-demo",
                "position_detached": True,
            }
        ],
        "is_reading_complete": False,
    }


def _current(raw):
    """Schema v1 fixture -> migrated -> parsed (the repository's load pipeline without the file)."""
    return ExamProject.from_dict(migrate_schema(raw))


def test_v1_migrates_into_exam_wide_tasks_regions_and_task_completions() -> None:
    exam = _current(_base_raw_exam())

    assert [(r.region_id, r.student_pdf, r.page_number, r.task_codes) for r in exam.regions] == [
        ("tpl-1", "", 1, ["A1"]),
        ("ex-1", "Alice.pdf", 3, ["A1"]),  # extra-page assignment -> Einzelseiten-Bereich, same id
    ]
    assert exam.regions[1].assigned_area_codes == ["B"]
    assert [(t.code, t.max_points) for t in exam.tasks] == [("A1", 4.0)]
    assert [(c.student_id, c.task_code, c.is_finished) for c in exam.person_task_completions] == [("alice", "A1", True)]
    assert exam.task_comments == {"alice": {"A1": "Sauber gerechnet."}}
    assert len(exam.pdf_annotations) == 1
    assert exam.pdf_annotations[0].region_id == "tpl-1"
    assert exam.pdf_annotations[0].font_size == 26.0
    assert exam.pdf_annotations[0].rotation_deg == 15.0
    assert exam.pdf_annotations[0].sync_group_id == "sg-demo"
    assert exam.pdf_annotations[0].position_detached is True


def test_migration_is_idempotent_and_detects_the_current_schema() -> None:
    once = migrate_schema(_base_raw_exam())
    snapshot = copy.deepcopy(once)

    assert migrate_schema(once) == snapshot
    assert ExamProject.from_dict(snapshot).to_dict()["schema_version"] == SCHEMA_VERSION == 6
    assert migrate_schema(_current(_base_raw_exam()).to_dict()) == _current(_base_raw_exam()).to_dict()


def test_a_v2_file_becomes_current_without_missing_pages_and_an_unknown_version_stays() -> None:
    raw = _current(_base_raw_exam()).to_dict()
    raw["schema_version"] = 2
    for student in raw["students"]:
        del student["missing_pages"]

    exam = _current(raw)

    assert exam.to_dict()["schema_version"] == SCHEMA_VERSION
    assert (exam.course, exam.is_final_exam) == (None, False)
    assert [student.missing_pages for student in exam.students] == [()]
    assert migrate_schema({"schema_version": 99}) == {"schema_version": 99}


def test_missing_pages_survive_saving_and_impossible_ones_are_rejected() -> None:
    exam = _current(_base_raw_exam())
    exam.students[0].missing_pages = (2, 5)  # 3 real pages + 2 gaps = 5 places
    assert ExamProject.from_dict(exam.to_dict()).students[0].missing_pages == (2, 5)
    validate_regions(exam)

    for impossible in ((2, 2), (0,), (5,)):
        exam.students[0].missing_pages = impossible
        with pytest.raises(ExamStructureError, match="fehlende Seiten"):
            validate_regions(exam)


def test_migration_canonicalises_codes_before_comparing() -> None:
    raw = _base_raw_exam()
    raw["regions"][0]["tasks"] = [{"code": " a1 ", "name": "a1", "max_points": 4.0}, {"code": "A1", "name": "A1", "max_points": 9.0}]

    exam = _current(raw)

    assert [(t.code, t.max_points) for t in exam.tasks] == [("A1", 4.0)]  # first definition wins
    assert exam.regions[0].task_codes == ["A1"]


def test_migration_drops_extra_assignment_without_resolvable_tasks() -> None:
    raw = _base_raw_exam()
    raw["extra_page_assignments"][0]["assigned_area_codes"] = ["Z"]

    assert [region.region_id for region in _current(raw).regions] == ["tpl-1"]


def test_migration_resolves_marks_without_region_by_position() -> None:
    raw = _base_raw_exam()
    raw["pdf_annotations"][0].pop("region_id")

    assert _current(raw).pdf_annotations[0].region_id == "tpl-1"
    raw = _base_raw_exam()
    raw["pdf_annotations"][0].pop("region_id")
    raw["pdf_annotations"][0]["x"] = 500.0  # outside every region: stays unresolved
    assert _current(raw).pdf_annotations[0].region_id == ""


def test_migration_keeps_superseiten_region_beyond_the_shortest_pdf_and_reports_it() -> None:
    """Rule A4 for legacy data: not fatal on load, but reported."""
    raw = _base_raw_exam()
    raw["students"].append({"student_id": "bob", "display_name": "Bob", "pdf_filename": "Bob.pdf", "page_count": 1})
    raw["regions"][0]["page_number"] = 2

    exam = _current(raw)

    assert exam.regions[0].page_number == 2
    assert superseiten_page_violations(exam) == ["Bereich A liegt auf Seite 2, die Bob nicht hat"]


def test_from_dict_defaults_task_comments_when_missing() -> None:
    raw = _base_raw_exam()
    raw.pop("task_comments")

    assert _current(raw).task_comments == {}


def test_from_dict_defaults_pdf_annotations_when_missing() -> None:
    raw = _base_raw_exam()
    raw.pop("pdf_annotations")

    assert _current(raw).pdf_annotations == []


def test_from_dict_defaults_annotation_size_and_rotation_when_missing() -> None:
    raw = _base_raw_exam()
    raw["pdf_annotations"][0].pop("font_size")
    raw["pdf_annotations"][0].pop("rotation_deg")

    exam = _current(raw)

    assert exam.pdf_annotations[0].font_size == 20.0
    assert exam.pdf_annotations[0].rotation_deg == 0.0
    assert exam.pdf_annotations[0].mirrored is False  # older files have no "mirrored"


def test_mirrored_annotation_round_trips() -> None:
    raw = _base_raw_exam()
    raw["pdf_annotations"][0]["mirrored"] = True
    exam = _current(raw)
    assert exam.pdf_annotations[0].mirrored is True
    assert exam.pdf_annotations[0].to_dict()["mirrored"] is True
    assert ExamProject.from_dict(exam.to_dict()).pdf_annotations[0].mirrored is True


def test_from_dict_defaults_annotation_sync_fields_when_missing() -> None:
    raw = _base_raw_exam()
    raw["pdf_annotations"][0].pop("sync_group_id")
    raw["pdf_annotations"][0].pop("position_detached")

    exam = _current(raw)

    assert exam.pdf_annotations[0].sync_group_id == ""
    assert exam.pdf_annotations[0].position_detached is False


def test_from_dict_rejects_unmigrated_v1_data() -> None:
    with pytest.raises(ValueError, match="schema_version"):
        ExamProject.from_dict(_base_raw_exam())


def test_saved_v2_has_no_extra_page_assignments_so_old_versions_reject_it() -> None:
    payload = _current(_base_raw_exam()).to_dict()

    assert "extra_page_assignments" not in payload and "person_area_completions" not in payload
    assert all("tasks" not in region for region in payload["regions"])


def test_task_bonus_flag_defaults_to_false_and_round_trips() -> None:
    raw = _base_raw_exam()
    exam = _current(raw)
    assert all(task.is_bonus is False for task in exam.tasks)  # older files have no "is_bonus"

    exam.tasks[0].is_bonus = True
    saved = exam.to_dict()
    assert saved["tasks"][0]["is_bonus"] is True
    assert ExamProject.from_dict(saved).tasks[0].is_bonus is True
