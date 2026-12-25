from korrektor.core.domain.annotation_sync import build_annotation_clones, normalize_rotation_deg, sync_group_members
from korrektor.core.domain.models import PdfAnnotation, StudentExam


def _student(student_id: str, pdf_filename: str) -> StudentExam:
    return StudentExam(student_id=student_id, display_name=student_id, pdf_filename=pdf_filename, pdf_page_count=1)


def _base_annotation() -> PdfAnnotation:
    return PdfAnnotation(
        annotation_id="ann-original",
        student_pdf="Alice.pdf",
        page_number=1,
        annotation_type="symbol",
        content="✓",
        color_hex="#d62828",
        x=42.0,
        y=17.0,
        task_code="",
        region_id="r-a",
        font_size=20.0,
        rotation_deg=0.0,
    )


def test_build_annotation_clones_one_per_student() -> None:
    students = [_student("bob", "Bob.pdf"), _student("carla", "Carla.pdf")]
    clones = build_annotation_clones(_base_annotation(), students, "sg-123")

    assert len(clones) == 2
    assert {clone.student_pdf for clone in clones} == {"Bob.pdf", "Carla.pdf"}


def test_build_annotation_clones_copies_placement_and_appearance() -> None:
    base = _base_annotation()
    clones = build_annotation_clones(base, [_student("bob", "Bob.pdf")], "sg-123")

    clone = clones[0]
    assert clone.x == base.x
    assert clone.y == base.y
    assert clone.page_number == base.page_number
    assert clone.annotation_type == base.annotation_type
    assert clone.content == base.content
    assert clone.color_hex == base.color_hex
    assert clone.region_id == base.region_id
    assert clone.font_size == base.font_size


def test_build_annotation_clones_share_sync_group_id_with_unique_annotation_ids() -> None:
    students = [_student("bob", "Bob.pdf"), _student("carla", "Carla.pdf")]
    clones = build_annotation_clones(_base_annotation(), students, "sg-123")

    assert all(clone.sync_group_id == "sg-123" for clone in clones)
    assert len({clone.annotation_id for clone in clones}) == len(clones)
    assert all(not clone.position_detached for clone in clones)


def test_build_annotation_clones_does_not_mutate_base() -> None:
    base = _base_annotation()
    build_annotation_clones(base, [_student("bob", "Bob.pdf")], "sg-123")

    assert base.student_pdf == "Alice.pdf"
    assert base.sync_group_id == ""


def test_build_annotation_clones_empty_students_returns_empty_list() -> None:
    assert build_annotation_clones(_base_annotation(), [], "sg-123") == []


def _sync_annotation(annotation_id: str, *, sync_group_id: str, position_detached: bool = False) -> PdfAnnotation:
    base = _base_annotation()
    base.annotation_id = annotation_id
    base.sync_group_id = sync_group_id
    base.position_detached = position_detached
    return base


def test_sync_group_members_returns_only_matching_group_in_order() -> None:
    a = _sync_annotation("ann-a", sync_group_id="sg-1")
    b = _sync_annotation("ann-b", sync_group_id="sg-1")
    other = _sync_annotation("ann-c", sync_group_id="sg-2")

    members = sync_group_members([a, other, b], "sg-1", include_detached=True)

    assert [item.annotation_id for item in members] == ["ann-a", "ann-b"]


def test_sync_group_members_excludes_position_detached_when_asked() -> None:
    a = _sync_annotation("ann-a", sync_group_id="sg-1")
    detached = _sync_annotation("ann-b", sync_group_id="sg-1", position_detached=True)

    members = sync_group_members([a, detached], "sg-1", include_detached=False)

    assert [item.annotation_id for item in members] == ["ann-a"]
    assert sync_group_members([a, detached], "sg-1", include_detached=True) == [a, detached]


def test_sync_group_members_empty_sync_group_id_returns_empty_list() -> None:
    a = _sync_annotation("ann-a", sync_group_id="sg-1")
    assert sync_group_members([a], "", include_detached=True) == []


def test_normalize_rotation_deg_snaps_to_nearest_15_and_wraps() -> None:
    assert normalize_rotation_deg(0.0) == 0.0
    assert normalize_rotation_deg(8.0) == 15.0
    assert normalize_rotation_deg(22.0) == 15.0
    assert normalize_rotation_deg(-15.0) == 345.0
    assert normalize_rotation_deg(89.0) == 90.0
    assert normalize_rotation_deg(50.0) == 45.0
    assert normalize_rotation_deg(-45.0) == 315.0
    assert normalize_rotation_deg(-90.0) == 270.0
    assert normalize_rotation_deg(360.0) == 0.0
    assert normalize_rotation_deg(455.0) == 90.0


def test_clones_keep_rotation_and_mirror_flag() -> None:
    base = _base_annotation()
    base.rotation_deg, base.mirrored = 135.0, True
    clones = build_annotation_clones(base, [_student("s2", "B.pdf")], "sg-9")
    assert (clones[0].rotation_deg, clones[0].mirrored) == (135.0, True)
