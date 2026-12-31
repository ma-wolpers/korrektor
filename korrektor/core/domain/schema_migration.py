"""Exam data schema v1 -> ... -> v9 on the raw JSON dict (pure, idempotent).

`migrate_schema` is the one entry point; every step writes the version it
produces (a literal, not `SCHEMA_VERSION`), so the steps chain.

v9 adds ``students[*].added_pages`` (pages that came with the last Nachscan); only the
version changes. v8 makes the linked exam file source-neutral (`migrate_v7_catalog`): the key ``blattwerk``
with Blattwerk's raw ``manifest`` becomes ``catalog_link`` with ``catalog``, a
``korrektor.grading-catalog`` v1, whose fields are exactly the manifest's (only the
``schema`` name changes). v7 adds ``task_notes`` (a note on a whole task) and ``pdf_annotations[*].text_font``; as with
v3 to v5 only the version changes. v6 gives marks an extent (``pdf_annotations[*].geometry``) and allows any angle
(`migrate_v5_marks`): lines get the length they had, the slanted strike-through becomes
a straight line that is turned. v5 adds ``course``, ``is_final_exam`` and ``students[*].person_id``, v4
added ``task_plan`` (the typed task list of an exam without Blattwerk), v3
added ``students[*].missing_pages`` (places without a page in the scan). Older
files have none of these, so only the version changes; it is raised because an older
Korrektor would silently drop the new data on its next save.

v1: tasks inside each region (``regions[*].tasks``), whole-page
``extra_page_assignments`` pointing to region *labels*, "Fertig" per region
(``person_area_completions``). v2: exam-wide ``tasks``,
regions with ``task_codes`` (Superseiten or Einzelseiten), "Fertig" per task
(``person_task_completions``).

Steps v1 -> v2 (binding):

1. Collect every region's tasks into ``tasks`` - codes canonicalised
   (``strip().upper()``) *before* duplicates are compared; the first
   definition of a code wins; natural order.
2. ``regions[*].task_codes`` = the region's canonical codes; ``tasks`` and
   ``is_extra_page`` are dropped from the region.
3. Every extra-page assignment becomes an Einzelseiten-Bereich with the
   **same id** (marks referencing it stay valid), its box, and the union of
   the task codes of the labels it referenced, plus a fresh unique label.
   GRENZE: an assignment whose labels resolve to no task is dropped (the old
   GUI rejected unknown labels, so this does not occur in practice).
4. Marks without ``region_id`` (legacy) get the id of the one Superseiten-
   Bereich on their page whose box contains them; ambiguous or unresolvable
   marks stay untouched.
5. Each "Fertig" per region becomes one entry per task of that region.

Data of the current version is returned unchanged, so a second run is a no-op.
Older Korrektor versions reject newer files loudly ("Unsupported exam schema").
"""

from __future__ import annotations

from typing import Any

from korrektor.core.domain.mark_transform import snap_rotation_deg, wrap_rotation_deg
from korrektor.core.domain.task_regions import next_free_label
from korrektor.core.domain.task_spec import task_sort_key

_V5_LINE_LENGTHS = {"sym:strike": 2.136 * 96 / 72, "sym:wavy": 2.4 * 96 / 72, "sym:arrow_straight": 1.4 * 96 / 72}
"""Length of each line in v5, as a multiple of ``font_size`` (then fixed; literals, because the catalog may change)."""
_V5_STRIKE_ANGLE_DEG = 20.56
"""Slant of the strike-through shape in v5 (2 em to the right, 0.75 em up)."""


def migrate_schema(raw: dict[str, Any]) -> dict[str, Any]:
    """Upgrade ``raw`` to the current schema in place and return it (unknown versions stay untouched)."""
    raw = migrate_v1_tasks(raw)
    for version in (2, 3, 4):
        if raw.get("schema_version") == version:
            raw["schema_version"] = version + 1
    raw = migrate_v5_marks(raw)
    if raw.get("schema_version") == 6:
        raw["schema_version"] = 7
    raw = migrate_v7_catalog(raw)
    if raw.get("schema_version") == 8:
        raw["schema_version"] = 9
    return raw


_V7_MANIFEST_SCHEMA = "blattwerk.exam-manifest"
"""Schema name of the Blattwerk manifest stored up to v7 (a literal: the contract of that time)."""


def migrate_v7_catalog(raw: dict[str, Any]) -> dict[str, Any]:
    """Upgrade ``raw`` from schema v7 to v8 in place and return it (any other version stays untouched).

    Only names change: ``blattwerk`` → ``catalog_link``, its ``manifest`` → ``catalog``,
    and the manifest's ``schema`` → ``korrektor.grading-catalog`` (v1 has exactly its
    fields, `grading_catalog`). A foreign value (not a dict, no manifest, another
    schema) is carried over as it is: `CatalogLink.from_dict` and `catalog_from_dict`
    judge it as before, nothing is guessed.
    """
    if raw.get("schema_version") != 7:
        return raw
    link = raw.pop("blattwerk", None)
    if isinstance(link, dict) and "manifest" in link:
        link = {**{key: value for key, value in link.items() if key != "manifest"}, "catalog": link["manifest"]}
        catalog = link["catalog"]
        if isinstance(catalog, dict) and catalog.get("schema") == _V7_MANIFEST_SCHEMA:
            catalog["schema"] = "korrektor.grading-catalog"
    raw["catalog_link"] = link
    raw["schema_version"] = 8
    return raw


def migrate_v5_marks(raw: dict[str, Any]) -> dict[str, Any]:
    """Upgrade ``raw`` from schema v5 to v6 in place and return it (any other version stays untouched).

    1. Angles are put on the 15° steps they were always **shown** on: v5 stored an
       older odd angle as it was and rounded it while drawing, v6 draws what is stored.
    2. The strike-through was a slanted shape. It becomes a level line turned by that slant
       (mirrored: by the opposite one); a line looks the same mirrored, so the flag goes.
    3. Every line gets its present length explicitly.
    """
    if raw.get("schema_version") != 5:
        return raw
    marks = raw.get("pdf_annotations")
    for mark in marks if isinstance(marks, list) else []:
        if not isinstance(mark, dict):
            continue
        mark["rotation_deg"] = snap_rotation_deg(float(mark.get("rotation_deg", 0.0)))
        content = str(mark.get("content", "")).strip()
        if str(mark.get("annotation_type", "symbol")).strip().lower() not in ("symbol", "") or content not in _V5_LINE_LENGTHS:
            continue
        if content == "sym:strike":
            slant = -_V5_STRIKE_ANGLE_DEG if mark.get("mirrored") else _V5_STRIKE_ANGLE_DEG
            mark["rotation_deg"] = wrap_rotation_deg(mark["rotation_deg"] + slant)
            mark["mirrored"] = False
        mark["geometry"] = {"length_pt": _V5_LINE_LENGTHS[content] * float(mark.get("font_size", 20.0))}
    raw["schema_version"] = 6
    return raw


def migrate_v1_tasks(raw: dict[str, Any]) -> dict[str, Any]:
    """Upgrade ``raw`` to schema v2 in place and return it.

    Only data *without* ``schema_version`` is v1. v2 is returned unchanged;
    any other (e.g. future) version is also left untouched, so
    `ExamProject.from_dict` rejects it instead of it being "downgraded".
    """
    if "schema_version" in raw:
        return raw
    regions = [region for region in raw.get("regions", []) if isinstance(region, dict)]
    tasks: dict[str, dict[str, Any]] = {}
    codes_by_label: dict[str, list[str]] = {}
    codes_by_region: dict[str, list[str]] = {}
    for region in regions:
        codes: list[str] = []
        for task in region.pop("tasks", []) or []:
            code = str(task.get("code", "")).strip().upper()
            if not code or code in codes:
                continue
            codes.append(code)
            tasks.setdefault(code, {"code": code, "name": str(task.get("name", "")).strip() or code, "max_points": float(task.get("max_points", 0.0))})
        region.pop("is_extra_page", None)
        region["task_codes"] = codes
        codes_by_region[str(region.get("region_id", "")).strip()] = codes
        for label in region.get("assigned_area_codes", []) or []:
            codes_by_label.setdefault(str(label).strip().upper(), codes)

    used_labels = {str(label).strip().upper() for region in regions for label in (region.get("assigned_area_codes") or [])[:1]}
    for assignment in raw.pop("extra_page_assignments", []) or []:
        codes = []
        for label in assignment.get("assigned_area_codes", []) or []:
            for code in codes_by_label.get(str(label).strip().upper(), []):
                if code not in codes:
                    codes.append(code)
        if not codes:
            continue
        label = next_free_label(used_labels)
        used_labels.add(label)
        region_id = str(assignment.get("assignment_id") or assignment.get("region_id") or "").strip()
        regions.append({
            "region_id": region_id or f"x-{len(regions)}-{label}",
            "student_pdf": str(assignment.get("student_pdf", "")).strip(),
            "page_number": int(assignment.get("page_number", 1)),
            "box": assignment.get("box", {}),
            "task_codes": codes,
            "assigned_area_codes": [label],
            "is_read_complete": bool(assignment.get("is_read_complete", True)),
            "is_corrected": bool(assignment.get("is_corrected", False)),
        })
    raw["regions"] = regions
    raw["tasks"] = sorted(tasks.values(), key=lambda task: task_sort_key(task["code"]))
    _resolve_marks_without_region(raw.get("pdf_annotations"), regions)
    raw["person_task_completions"] = _completions_per_task(raw.pop("person_area_completions", []) or [], codes_by_region)
    raw["schema_version"] = 2
    return raw


def _resolve_marks_without_region(marks: Any, regions: list[dict[str, Any]]) -> None:
    """Step 4: give legacy marks without ``region_id`` the unique Superseiten-Bereich containing them."""
    if not isinstance(marks, list):
        return
    for mark in marks:
        if not isinstance(mark, dict) or str(mark.get("region_id", "")).strip():
            continue
        x, y, page = float(mark.get("x", 0.0)), float(mark.get("y", 0.0)), int(mark.get("page_number", 0))
        hits = [
            region["region_id"]
            for region in regions
            if not region.get("student_pdf") and int(region.get("page_number", 0)) == page and _contains(region.get("box", {}), x, y)
        ]
        if len(hits) == 1:
            mark["region_id"] = hits[0]


def _contains(box: dict[str, Any], x: float, y: float) -> bool:
    """Whether the raw box dict contains the point ``(x, y)`` (edges included)."""
    return float(box.get("x0", 0)) <= x <= float(box.get("x1", 0)) and float(box.get("y0", 0)) <= y <= float(box.get("y1", 0))


def _completions_per_task(completions: list[Any], codes_by_region: dict[str, list[str]]) -> list[dict[str, Any]]:
    """Step 5: one entry per (student, task); finished wins if several regions disagree."""
    merged: dict[tuple[str, str], bool] = {}
    for item in completions:
        if not isinstance(item, dict):
            continue
        student_id = str(item.get("student_id", "")).strip()
        for code in codes_by_region.get(str(item.get("region_id", "")).strip(), []):
            if student_id:
                merged[(student_id, code)] = merged.get((student_id, code), False) or bool(item.get("is_finished", True))
    return [{"student_id": student, "task_code": code, "is_finished": finished} for (student, code), finished in merged.items()]
