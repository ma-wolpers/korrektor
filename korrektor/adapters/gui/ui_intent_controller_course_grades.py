"""Eingelesene Noten (Trend-/Endnote) einer Klausur setzen oder entfernen - ein Undo-Schritt je Änderung."""

from __future__ import annotations

from pathlib import Path

from bw_gui.files import FileServiceError

from korrektor.adapters.gui.dialog_services import messagebox
from korrektor.core.domain.course_grade_import import GradeTable, GradeTableError
from korrektor.core.domain.course_grades import CourseGrades
from korrektor.core.domain.models import ExamProject
from korrektor.infrastructure.repositories.course_grade_csv_reader import read_grade_table


class UiIntentControllerCourseGradesMixin:
    """Lesen der Noten-CSV und Speichern des Notensatzes; Abgleich und Dialog liegen in Domain bzw. GUI."""

    def read_course_grade_table(self, path: Path) -> GradeTable | None:
        """Liest die Noten-CSV; ``None`` nach einer Fehlermeldung (Datei nicht lesbar oder keine Notentabelle).

        Args:
            path: Gewählte Datei.
        """
        try:
            return read_grade_table(path)
        except FileServiceError as exc:
            messagebox.showerror("Noten nicht eingelesen", f"Die Datei lässt sich nicht lesen:\n{exc}")
        except GradeTableError as exc:
            messagebox.showerror("Noten nicht eingelesen", str(exc))
        return None

    def set_course_grades_immediate(self, *, exam: ExamProject, course_grades: CourseGrades | None) -> ExamProject | None:
        """Ersetzt den Notensatz der Klausur (``None`` = entfernen) und legt einen Undo-Schritt an.

        Args:
            exam: Offene Klausur.
            course_grades: Neuer Satz (schon über ``CourseGrades.normalized``) oder ``None``.

        Returns:
            Die gespeicherte Klausur; ``None``, wenn sich nichts ändert oder das Speichern scheitert.
        """
        if course_grades == exam.course_grades:
            self._app.set_status("Eingelesene Noten unverändert")
            return None
        before_payload = exam.to_dict()
        exam.course_grades = course_grades
        exam_file = self._save_exam_guarded(exam)
        if exam_file is None:
            return None
        updated = self._deps.exam_repository.load_exam(exam_file)
        if course_grades is None:
            description = "Eingelesene Noten entfernt"
        else:
            description = f"{course_grades.label} für {len(course_grades.grade_by_student)} Person(en) eingelesen"
        self._record_exam_payload_action(
            description=description, exam_id=updated.exam_id, before_payload=before_payload, after_payload=updated.to_dict()
        )
        self._app.set_status(description)
        return updated
