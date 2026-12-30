from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from stammbuch.course_key import CourseKey
from stammbuch.subjects import subject_name_for_short

from korrektor.core.domain.grading_catalog import CatalogLink
from korrektor.core.domain.course_grades import CourseGrades
from korrektor.core.domain.grading_scale import GradingScaleSnapshot
from korrektor.core.domain.model_regions import (  # noqa: F401 - re-exported, stable import path
    PlannedTask,
    RegionAssignment,
    RegionBox,
    TaskCategory,
    TaskDefinition,
    UnscoredPage,
)
from korrektor.core.domain.model_students import LiveValue, PdfAnnotation, PersonTaskCompletion, StudentExam  # noqa: F401
from korrektor.core.domain.task_notes import TaskNote, notes_from_dict, notes_to_dict

# Exam data schema written by this version (7 = notes on whole tasks, font of a text); older files
# are upgraded by `schema_migration.migrate_schema`.
SCHEMA_VERSION = 8


ISO_FORMAT = "%Y-%m-%dT%H:%M:%S.%fZ"

SCORING_POINTS = "points"
SCORING_CHECKLIST = "checklist"
"""`ExamProject.scoring_mode`: points field (default) or Abhakeliste (only meaningful with a Blattwerk catalog)."""


def _normalized_ticks(raw: Any) -> dict[str, dict[str, list[int]]]:
    """Ticks as ``{student_id: {CODE: sorted indices}}``; foreign values are dropped, an empty list is kept (= 0 points).

    An index may repeat: a deduction counted per mistake is stored once per
    mistake (`expectation_scoring.is_counted`); scoring counts every other
    expectation at most once, so a stray repeat changes nothing.
    """
    result: dict[str, dict[str, list[int]]] = {}
    if not isinstance(raw, dict):
        return result
    for raw_student, raw_codes in raw.items():
        student = str(raw_student).strip()
        if not student or not isinstance(raw_codes, dict):
            continue
        codes = {
            str(code).strip().upper(): sorted(int(index) for index in indices if isinstance(index, int) and index >= 0)
            for code, indices in raw_codes.items()
            if str(code).strip() and isinstance(indices, list)
        }
        if codes:
            result[student] = codes
    return result


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime(ISO_FORMAT)


@dataclass(slots=True)
class ExamProject:
    exam_id: str
    exam_name: str
    folder_path: str
    created_at: str
    updated_at: str
    standard_page_count: int
    students: list[StudentExam] = field(default_factory=list)
    # Bereiche: Superseiten (student_pdf == "") und Einzelseiten (student_pdf gesetzt);
    # sie verweisen über task_codes auf `tasks`.
    regions: list[RegionAssignment] = field(default_factory=list)
    # Aufgaben klausurweit (einzige Quelle für Codes und Punkte), natürlich sortiert.
    tasks: list[TaskDefinition] = field(default_factory=list)
    # Eingetippte Aufgabenliste einer Klausur ohne Blattwerk; gelesen nur ueber `catalog_tasks.planned_tasks`.
    task_plan: list[PlannedTask] = field(default_factory=list)
    # Einzelseiten bewusst "ohne Bewertung" (Zuschnitt Schritt 2).
    unscored_pages: list[UnscoredPage] = field(default_factory=list)
    # "Fertig" je Person+Aufgabe.
    person_task_completions: list[PersonTaskCompletion] = field(default_factory=list)
    # GRENZE(alte-notizen): Notizen je Person+Aufgabe (student_id -> task_code -> text) werden nur noch gelesen
    # (Auswertung, Personenansicht), nicht mehr geschrieben. An ihre Stelle trat `task_notes`.
    task_comments: dict[str, dict[str, str]] = field(default_factory=dict)
    # Notiz zur ganzen Aufgabe je Code, unabhängig von Personen.
    task_notes: dict[str, TaskNote] = field(default_factory=dict)
    # Persistente Korrekturmarkierungen fuer PDF-Overlay und PDF-Writeback.
    pdf_annotations: list[PdfAnnotation] = field(default_factory=list)
    is_reading_complete: bool = False
    # Namensfeld-Bereich (Namenmodus): eine gemeinsame Position fuer alle Schueler:innen-PDFs.
    name_region: RegionBox | None = None
    name_region_page: int = 1
    # Eingefrorene Kopie des bei Zuordnung effektiven Notenschluessels (Variante B,
    # siehe ARCHITEKTUR.md "Notenschluessel") - nie eine live grading_scale_id-Referenz,
    # damit spaetere Aenderungen an der globalen Vorlage diese Klausur nie rueckwirkend treffen.
    grading_scale_snapshot: GradingScaleSnapshot | None = None
    # Kategorien-Anzeigereihenfolge (Meilenstein 4); Zuordnung task_code -> category_id,
    # ein Task hoechstens einer Kategorie, "kein Eintrag" = unkategorisiert.
    task_categories: list[TaskCategory] = field(default_factory=list)
    task_category_assignments: dict[str, str] = field(default_factory=dict)
    # Kurs der Klausur; er nennt Fach, Lerngruppe und Schuljahr (daran haengt die Loeschfrist).
    course: CourseKey | None = None
    # Abschlussprüfungen werden zwei Jahre länger aufbewahrt (`exam_retention.FINAL_EXAM_HOLD_YEARS`).
    is_final_exam: bool = False
    # Ohne Personenbezug (`exam_anonymization`): Kürzel statt Namen, Bereiche statt Seiten; unterliegt keiner Löschfrist mehr.
    is_anonymized: bool = False
    # Freitext nur ohne Kurs (`ExamDetails.stripped`); gelesen wird über `class_label`/`subject_label`.
    school_class: str = ""
    subject: str = ""
    # Hinterlegte Klausurdatei (.kbw) mit Schnappschuss ihres Bewertungskatalogs; None = ohne.
    catalog_link: CatalogLink | None = None
    # Abhakeliste: student_id -> task_code -> abgehakte Erwartungs-Indizes (sortiert). Fehlt der
    # Eintrag, ist die Teilaufgabe per Abhakeliste unbewertet; eine leere Liste = bewusst 0 Punkte.
    expectation_ticks: dict[str, dict[str, list[int]]] = field(default_factory=dict)
    # Punkteeingabe der Korrektur: SCORING_POINTS (Punktefeld) oder SCORING_CHECKLIST (Abhakeliste).
    scoring_mode: str = SCORING_POINTS
    # Eingelesene Noten (z. B. Trendnote aus Kartograph) fuer die Feedbackseite; None = keine.
    course_grades: CourseGrades | None = None

    @property
    def class_label(self) -> str:
        """Klasse for display and ``{Klasse}`` in file names: the learning group of the course, else the typed text."""
        return self.course.group_name if self.course else self.school_class

    @property
    def subject_label(self) -> str:
        """Fach for display and ``{Fach}`` in file names: the subject of the course, else the typed text."""
        return subject_name_for_short(self.course.subject_short) if self.course else self.subject

    def to_dict(self) -> dict[str, Any]:
        normalized_task_comments: dict[str, dict[str, str]] = {}
        for student_id, comments in self.task_comments.items():
            normalized_student = student_id.strip()
            if not normalized_student:
                continue
            normalized_comments = {
                task_code.strip().upper(): str(comment).strip()
                for task_code, comment in comments.items()
                if task_code.strip() and str(comment).strip()
            }
            if normalized_comments:
                normalized_task_comments[normalized_student] = normalized_comments

        return {
            "exam_id": self.exam_id,
            "exam_name": self.exam_name,
            "folder_path": self.folder_path,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "standard_page_count": self.standard_page_count,
            "students": [student.to_dict() for student in self.students],
            "schema_version": SCHEMA_VERSION,
            "regions": [region.to_dict() for region in self.regions],
            "tasks": [task.to_dict() for task in self.tasks],
            "task_plan": [task.to_dict() for task in self.task_plan],
            "person_task_completions": [item.to_dict() for item in self.person_task_completions],
            "task_comments": normalized_task_comments,
            "task_notes": notes_to_dict(self.task_notes),
            "pdf_annotations": [annotation.to_dict() for annotation in self.pdf_annotations],
            "is_reading_complete": self.is_reading_complete,
            "name_region": self.name_region.to_dict() if self.name_region is not None else None,
            "name_region_page": self.name_region_page,
            "grading_scale_snapshot": (
                self.grading_scale_snapshot.to_dict() if self.grading_scale_snapshot is not None else None
            ),
            "task_categories": [category.to_dict() for category in self.task_categories],
            "task_category_assignments": dict(self.task_category_assignments),
            "unscored_pages": [page.to_dict() for page in self.unscored_pages],
            "course": str(self.course) if self.course else None,
            "is_final_exam": self.is_final_exam,
            "is_anonymized": self.is_anonymized,
            "school_class": self.school_class,
            "subject": self.subject,
            "catalog_link": self.catalog_link.to_dict() if self.catalog_link is not None else None,
            "expectation_ticks": _normalized_ticks(self.expectation_ticks),
            "scoring_mode": self.scoring_mode,
            "course_grades": self.course_grades.to_dict() if self.course_grades is not None else None,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "ExamProject":
        """Parse an exam dict of the current schema; older raw data must go through `schema_migration.migrate_schema` first."""
        if raw.get("schema_version") != SCHEMA_VERSION:
            raise ValueError(
                f"Unsupported exam schema: schema_version {raw.get('schema_version')!r} (expected {SCHEMA_VERSION}; "
                "older data is migrated when loading through the repository)"
            )
        regions = [RegionAssignment.from_dict(item) for item in raw.get("regions", [])]
        tasks = [TaskDefinition.from_dict(item) for item in raw.get("tasks", [])]
        for task in tasks:
            task.code = task.code.upper()
        completions = [PersonTaskCompletion.from_dict(item) for item in raw.get("person_task_completions", [])]
        annotations = [PdfAnnotation.from_dict(item) for item in raw.get("pdf_annotations", [])]
        task_comments_raw = raw.get("task_comments", {})
        task_comments: dict[str, dict[str, str]] = {}
        if isinstance(task_comments_raw, dict):
            for raw_student_id, raw_comments in task_comments_raw.items():
                student_id = str(raw_student_id).strip()
                if not student_id or not isinstance(raw_comments, dict):
                    continue
                normalized_comments: dict[str, str] = {}
                for raw_task_code, raw_comment in raw_comments.items():
                    task_code = str(raw_task_code).strip().upper()
                    comment = str(raw_comment).strip()
                    if not task_code or not comment:
                        continue
                    normalized_comments[task_code] = comment
                if normalized_comments:
                    task_comments[student_id] = normalized_comments

        task_categories = [TaskCategory.from_dict(item) for item in raw.get("task_categories", [])]
        known_category_ids = {category.category_id for category in task_categories}
        raw_assignments = raw.get("task_category_assignments", {})
        task_category_assignments: dict[str, str] = {}
        if isinstance(raw_assignments, dict):
            for raw_task_code, raw_category_id in raw_assignments.items():
                task_code = str(raw_task_code).strip().upper()
                category_id = str(raw_category_id).strip()
                if task_code and category_id in known_category_ids:
                    task_category_assignments[task_code] = category_id

        return cls(
            exam_id=str(raw.get("exam_id", "")).strip(),
            exam_name=str(raw.get("exam_name", "")).strip(),
            folder_path=str(raw.get("folder_path", "")).strip(),
            created_at=str(raw.get("created_at", utc_now_iso())),
            updated_at=str(raw.get("updated_at", utc_now_iso())),
            standard_page_count=int(raw.get("standard_page_count", 0)),
            students=[StudentExam.from_dict(item) for item in raw.get("students", [])],
            regions=regions,
            tasks=tasks,
            task_plan=[PlannedTask.from_dict(item) for item in raw.get("task_plan", [])],
            unscored_pages=[UnscoredPage.from_dict(item) for item in raw.get("unscored_pages", [])],
            person_task_completions=completions,
            task_comments=task_comments,
            task_notes=notes_from_dict(raw.get("task_notes")),
            pdf_annotations=annotations,
            is_reading_complete=bool(raw.get("is_reading_complete", False)),
            name_region=RegionBox.from_dict(raw["name_region"]) if raw.get("name_region") else None,
            name_region_page=int(raw.get("name_region_page", 1)),
            grading_scale_snapshot=(
                GradingScaleSnapshot.from_dict(raw["grading_scale_snapshot"])
                if raw.get("grading_scale_snapshot")
                else None
            ),
            task_categories=task_categories,
            task_category_assignments=task_category_assignments,
            course=CourseKey.parse(raw["course"]) if raw.get("course") else None,
            is_final_exam=bool(raw.get("is_final_exam", False)),
            is_anonymized=bool(raw.get("is_anonymized", False)),
            school_class=str(raw.get("school_class", "")).strip(),
            subject=str(raw.get("subject", "")).strip(),
            catalog_link=CatalogLink.from_dict(raw.get("catalog_link")),
            expectation_ticks=_normalized_ticks(raw.get("expectation_ticks")),
            scoring_mode=SCORING_CHECKLIST if raw.get("scoring_mode") == SCORING_CHECKLIST else SCORING_POINTS,
            course_grades=CourseGrades.from_dict(raw.get("course_grades")),
        )

    @property
    def folder(self) -> Path:
        return Path(self.folder_path)
