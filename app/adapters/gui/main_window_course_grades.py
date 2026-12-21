"""Noten aus CSV einlesen (z. B. Trend-/Endnote aus Kartograph): Datei wählen, Namen zuordnen, übernehmen.

Ablauf (Entscheidungen der Nutzerin 2026-12-21): Die CSV liest der Controller
(``read_course_grade_table``), die automatische Zuordnung kommt aus
``course_grade_import.match_grade_rows``. Der Zuordnungsdialog zeigt jede
Klausurperson mit dem erkannten CSV-Namen; offene oder falsche Zuordnungen
werden per Auswahlliste geklärt. Die Beschriftung auf der Feedbackseite ist
freier Text, vorbelegt mit dem Spaltentitel der CSV. „Übernehmen“ prüft, dass
kein CSV-Name zwei Personen gehört (``assignment_problem``), und speichert
über ``set_course_grades_immediate`` (ein Undo-Schritt).

Aus der Auswertung heraus wird deren Fenster vorher geschlossen (keine
verschachtelten modalen Fenster, wie beim Sammelexport) und nach dem
Übernehmen wieder geöffnet. GRENZE: Nach „Abbrechen“ bleibt die Auswertung zu.
"""

from __future__ import annotations

from pathlib import Path

from app.adapters.gui.dialog_services import filedialog, messagebox
from app.core.domain.course_grade_import import GradeTable, assignment_problem, match_grade_rows
from app.core.domain.course_grades import CourseGrades

from bw_libs.shared_gui_core import ensure_bw_gui_on_path

ensure_bw_gui_on_path()
from bw_gui.dialogs import ScrollablePopupWindow
from bw_gui.runtime import on_combobox_select, ui, widgets

NO_CSV_NAME = "– keine –"
"""Auswahl „diese Person bekommt keine Note“ in der Zuordnungsliste."""


class MainWindowCourseGradesMixin:
    """Einlesen, Zuordnen und Entfernen der eingelesenen Noten einer Klausur."""

    def _import_course_grades(self, *, from_evaluation: bool = False) -> None:
        """Fragt nach der CSV, liest sie und öffnet den Zuordnungsdialog.

        Args:
            from_evaluation: Aufruf aus der Auswertung; deren Fenster wird
                geschlossen und nach dem Übernehmen wieder geöffnet.
        """
        if self._controller is None or self._current_exam is None:
            return
        if not self._current_exam.students:
            messagebox.showinfo("Hinweis", "Diese Klausur hat keine Schüler:innen.")
            return
        if from_evaluation:
            self._close_evaluation_popup()
        path = filedialog.askopenfilename(
            title="Noten-CSV wählen (z. B. aus Kartograph: Spalte als CSV exportieren)",
            filetypes=[("CSV", "*.csv"), ("Alle Dateien", "*.*")],
        )
        if not path:
            return
        table = self._controller.read_course_grade_table(Path(path))
        if table is not None:
            self._open_course_grade_assignment(table, Path(path).name, reopen_evaluation=from_evaluation)

    def _open_course_grade_assignment(self, table: GradeTable, file_name: str, *, reopen_evaluation: bool) -> None:
        """Zuordnungsdialog: je Klausurperson eine Auswahlliste mit den CSV-Namen, vorbelegt mit dem Abgleich.

        Args:
            table: Gelesene CSV.
            file_name: Dateiname für die Kopfzeile.
            reopen_evaluation: Nach dem Übernehmen die Auswertung wieder öffnen.
        """
        exam = self._current_exam
        exam_names = {student.student_id: student.display_name for student in exam.students}
        suggested = match_grade_rows(table.rows, exam_names)
        value_by_name = {row.name: row.value for row in table.rows}
        popup = ScrollablePopupWindow(
            self.root, title="Noten einlesen", geometry="620x700", minsize=(460, 400), theme_key=self._tooltip_theme_key
        )
        body = widgets.Frame(popup.content, padding=10)
        body.pack(fill=ui.BOTH, expand=True)
        widgets.Label(body, style="Muted.TLabel",
                      text=f"{file_name} · Spalte „{table.value_title}“ · {len(table.rows)} Namen").pack(anchor=ui.W)
        widgets.Label(body, text="Beschriftung auf der Feedbackseite", style="Muted.TLabel").pack(anchor=ui.W, pady=(10, 0))
        label_var = ui.StringVar(value=table.value_title)
        widgets.Entry(body, textvariable=label_var).pack(fill=ui.X, pady=(4, 0))

        grid = widgets.Frame(body)
        grid.pack(fill=ui.X, pady=(12, 0))
        for column, heading in enumerate(("Klausur", "Name in der CSV", "Wert")):
            widgets.Label(grid, text=heading, style="Muted.TLabel").grid(row=0, column=column, sticky=ui.W, padx=(0, 12))
        choices = (NO_CSV_NAME, *sorted(value_by_name, key=str.casefold))
        status_var = ui.StringVar(value="")
        choice_vars: dict[str, ui.StringVar] = {}
        for row_index, (student_id, display_name) in enumerate(exam_names.items(), start=1):
            choice_var = ui.StringVar(value=suggested[student_id] or NO_CSV_NAME)
            value_var = ui.StringVar(value=value_by_name.get(choice_var.get(), ""))
            choice_vars[student_id] = choice_var
            widgets.Label(grid, text=display_name).grid(row=row_index, column=0, sticky=ui.W, padx=(0, 12), pady=1)
            combo = widgets.Combobox(grid, textvariable=choice_var, state="readonly", width=22, values=choices)
            combo.grid(row=row_index, column=1, sticky=ui.W, padx=(0, 12), pady=1)
            widgets.Label(grid, textvariable=value_var).grid(row=row_index, column=2, sticky=ui.W, pady=1)

            def changed(_change, choice_var=choice_var, value_var=value_var) -> None:
                value_var.set(value_by_name.get(choice_var.get(), ""))
                status_var.set(self._course_grade_assignment_status(choice_vars, value_by_name))

            on_combobox_select(combo, changed)
        status_var.set(self._course_grade_assignment_status(choice_vars, value_by_name))
        widgets.Label(body, textvariable=status_var, style="Muted.TLabel", justify=ui.LEFT, wraplength=560).pack(
            anchor=ui.W, pady=(10, 0)
        )

        def apply() -> None:
            assignment = {sid: (var.get() if var.get() != NO_CSV_NAME else None) for sid, var in choice_vars.items()}
            if self._apply_course_grade_assignment(label_var.get(), assignment, value_by_name, exam_names):
                popup._request_close()
                if reopen_evaluation:
                    self._open_evaluation_popup()

        buttons = widgets.Frame(body)
        buttons.pack(fill=ui.X, pady=(14, 0))
        widgets.Button(buttons, text="Abbrechen", style="SecondaryAction.TButton",
                       command=popup._request_close).pack(side=ui.RIGHT)
        widgets.Button(buttons, text="Übernehmen", style="SecondaryAction.TButton", command=apply).pack(side=ui.RIGHT, padx=(0, 8))
        self._course_grade_popup = popup

    @staticmethod
    def _course_grade_assignment_status(choice_vars: dict[str, ui.StringVar], value_by_name: dict[str, str]) -> str:
        """Live-Zeile unter der Liste: wie viele Personen eine Note bekommen, welche CSV-Namen übrig sind.

        Args:
            choice_vars: Auswahl je ``student_id``.
            value_by_name: CSV-Name -> Wert.
        """
        chosen = [var.get() for var in choice_vars.values() if var.get() != NO_CSV_NAME]
        with_value = sum(1 for name in chosen if value_by_name.get(name))
        unused = [name for name in sorted(value_by_name, key=str.casefold) if name not in chosen]
        text = f"{with_value} von {len(choice_vars)} Personen bekommen eine Note."
        if unused:
            text += "\nNicht verwendet aus der CSV: " + ", ".join(unused)
        return text

    def _apply_course_grade_assignment(
        self, label: str, assignment: dict[str, str | None], value_by_name: dict[str, str], exam_names: dict[str, str]
    ) -> bool:
        """Prüft und speichert die Zuordnung; ``False`` nach einem Hinweis (Dialog bleibt offen).

        Args:
            label: Beschriftung aus dem Dialog.
            assignment: ``student_id`` -> CSV-Name oder ``None``.
            value_by_name: CSV-Name -> Wert.
            exam_names: ``student_id`` -> Anzeigename (für Meldungen).
        """
        problem = assignment_problem(assignment, exam_names)
        if problem is None and not label.strip():
            problem = "Bitte eine Beschriftung eingeben (z. B. „Trendnote“)."
        grades = CourseGrades.normalized(
            label, {sid: value_by_name[name] for sid, name in assignment.items() if name is not None}
        )
        if problem is None and grades is None:
            problem = "Keine zugeordnete Person hat einen Wert in der CSV."
        if problem is not None:
            messagebox.showinfo("Noten nicht übernommen", problem)
            return False
        updated = self._controller.set_course_grades_immediate(exam=self._current_exam, course_grades=grades)
        if updated is not None:
            self._current_exam = updated
        return True

    def _remove_course_grades(self) -> None:
        """Entfernt die eingelesenen Noten der Klausur (ein Undo-Schritt)."""
        if self._controller is None or self._current_exam is None:
            return
        if self._current_exam.course_grades is None:
            messagebox.showinfo("Hinweis", "Für diese Klausur sind keine Noten eingelesen.")
            return
        updated = self._controller.set_course_grades_immediate(exam=self._current_exam, course_grades=None)
        if updated is not None:
            self._current_exam = updated
        self._refresh_evaluation()
