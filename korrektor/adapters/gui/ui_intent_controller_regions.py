from __future__ import annotations

from korrektor.adapters.gui import blattwerk_texts
from korrektor.adapters.gui.dialog_services import messagebox
from korrektor.adapters.gui.listing_texts import bullet_listing
from korrektor.adapters.undo import StepPart
from korrektor.core.domain.catalog_tasks import catalog_deviations, with_catalog_points
from korrektor.core.domain.models import ExamProject, RegionBox
from korrektor.core.domain.page_coverage import pages_missing_markings
from korrektor.core.domain.region_edit import RegionEditResult, apply_region_delete, apply_region_upsert, region_placement_error
from korrektor.core.domain.task_regions import TaskChangePlan, plan_task_changes, region_label
from korrektor.core.domain.task_spec import TaskSpec
from korrektor.core.domain.validation import ExamConflictError, ExamStructureError

_MAX_LISTED = 12


class UiIntentControllerRegionsMixin:
    """Regions (Superseiten and Einzelseiten) with their tasks - every edit is one undoable `_immediate` action.

    Order of checks in `upsert_region_immediate` (binding): references
    without points to codes only the linked Blattwerk exam knows get their
    catalog points (`catalog_tasks.with_catalog_points`) -> placement (rule
    A4) -> unknown codes -> point change of a scored task (rejected) -> code
    re-created with old CSV scores of a different maximum (rejected, A5) ->
    pure edit on a copy (`region_edit`) -> **one** confirmation listing point
    and bonus changes (a bonus change alone is allowed even for scored tasks,
    with a warning), removed marks and marks left outside the box together
    (user rule: never two questions in a row) -> save -> one history action with full payload
    snapshots. Any "no"/error leaves the exam and the files unchanged.
    """

    @staticmethod
    def _existing_task_codes(exam: ExamProject) -> set[str]:
        """Codes of the exam's tasks (comments and scores may only reference these)."""
        return {task.code for task in exam.tasks}

    def _scored_codes(self, *, exam: ExamProject, codes) -> list[str]:
        """Those of ``codes`` (sorted) that already have a recorded score of any person."""
        scores = self._deps.score_repository.load_scores(exam=exam)
        return sorted(code for code in codes if any(code in student_scores for student_scores in scores.values()))

    def _reject_scored_point_changes(self, *, exam: ExamProject, plan: TaskChangePlan) -> bool:
        """Block changing ``max_points`` of a task that already has recorded scores; ``True`` = rejected.

        Meilenstein 2.7: `TaskDefinition.max_points` stays historically stable
        once a task has been graded, so a computed grade never drifts. Since
        points belong to the task (not the region), this checks the task
        exam-wide, whichever region the edit came from.
        """
        if not plan.changed:
            return False
        already_scored = self._scored_codes(exam=exam, codes=[code for code, _old, _new in plan.changed])
        if not already_scored:
            return False
        messagebox.showerror(
            "Änderung abgelehnt",
            f"Die maximale Punktzahl von bereits bewerteten Aufgaben ({', '.join(already_scored)}) kann nicht mehr "
            "geändert werden, damit bereits erfasste Punkte/Noten nicht rückwirkend verfälscht werden.",
        )
        return True

    def _task_change_text(self, *, exam: ExamProject, plan: TaskChangePlan) -> str | None:
        """Confirmation section for changed points or bonus flags of existing tasks; ``None`` = nothing to confirm.

        A bonus change alone keeps the points, so it is allowed even for scored tasks
        (unlike a point change, `_reject_scored_point_changes`) - but totals, percentages
        and grades of every person change, which the question says for scored tasks.
        """
        if not plan.changed and not plan.bonus_changed:
            return None
        lines = [f"{code}: {old:g} → {new:g} P." for code, old, new in plan.changed]
        lines += [f"{code}: {'Bonus' if old else 'normal'} → {'Bonus' if new else 'normal'}" for code, old, new in plan.bonus_changed]
        text = "\n".join(lines) + "\n\nDie Änderung gilt für alle Bereiche dieser Aufgaben."
        scored = self._scored_codes(exam=exam, codes=[code for code, _old, _new in plan.bonus_changed])
        if scored:
            text += (f"\n\nBereits bewertet ({', '.join(scored)}): Gesamtpunktzahl, Prozent und Noten "
                     "ändern sich für alle Personen.")
        return text

    def _check_recreated_tasks(self, *, exam: ExamProject, plan: TaskChangePlan) -> str | None:
        """Rule A5 for codes created (again) while old scores remain in the CSV.

        Same maximum: the old scores apply again (returns a status note).
        Different maximum: rejected with a way out (returns ``None``). The
        CSV is never deleted. Returns ``""`` when nothing applies.
        """
        recorded = self._deps.score_repository.load_recorded_max_points(exam=exam)
        notes = []
        for code, points in plan.new:
            if code not in recorded:
                continue
            old_max, count = recorded[code]
            if abs(old_max - points) > 1e-9:
                messagebox.showerror(
                    "Alte Bewertungen vorhanden",
                    f"Für {code} sind noch Bewertungen von {count} Person(en) mit max. {old_max:g} P. gespeichert. "
                    f"Bitte {code}:{old_max:g} verwenden oder einen anderen Aufgaben-Code wählen.",
                )
                return None
            notes.append(f"alte Bewertungen von {count} Person(en) für {code} wieder aktiv")
        return "; ".join(notes)

    def upsert_region_immediate(
        self,
        *,
        exam: ExamProject,
        student_pdf: str,
        page_number: int,
        box: tuple[float, float, float, float],
        task_specs: list,
        area_codes: list[str] | None = None,
        region_id: str | None = None,
        beside: StepPart | None = None,
        action: str = "gespeichert",
    ) -> ExamProject | None:
        """Create or change a region (``student_pdf == ""`` = Superseiten, else Einzelseiten); see the class docstring.

        ``task_specs`` are `TaskSpec`s or ``(code, points | None[, bonus])`` tuples;
        ``points=None`` references an existing task or, with a linked
        Blattwerk exam, a catalog code (it gets the catalog's points and bonus
        here, the only place that fills them). Explicit points that differ
        from the `.kbw` are kept and named in the status line.
        ``area_codes[0]`` is the preferred display label of a new region (the
        draft's label). ``beside`` is undone and redone with this step (the
        draft that becomes the region). ``action`` names the step in the status
        line and the undo menu: "Bereich <action>: <label>".
        """
        specs = [
            spec if isinstance(spec, TaskSpec) else TaskSpec(str(spec[0]).strip().upper(), spec[1], bool(spec[2]) if len(spec) > 2 else False)
            for spec in task_specs
            if (spec.code if isinstance(spec, TaskSpec) else str(spec[0])).strip()
        ]
        if not specs:
            messagebox.showerror("Ungültige Eingabe", "Bitte mindestens eine Aufgabe angeben, z. B. 4a:2 oder 4a-c:1,2,1 (Bonus: 2c:2?).")
            return None
        specs = with_catalog_points(exam, specs)
        problem = region_placement_error(exam, student_pdf, page_number)
        if problem:
            messagebox.showerror("Bereich nicht möglich", problem)
            return None
        plan = plan_task_changes(exam, specs)
        if plan.unknown:
            first = plan.unknown[0]
            messagebox.showerror(
                "Unbekannte Aufgabe",
                f"{', '.join(plan.unknown)} ist noch nicht festgelegt – Punkte angeben, z. B. {first}:2.",
            )
            return None
        if self._reject_scored_point_changes(exam=exam, plan=plan):
            return None
        note = self._check_recreated_tasks(exam=exam, plan=plan)
        if note is None:
            return None
        note = "; ".join(filter(None, [note, blattwerk_texts.deviations_text(catalog_deviations(exam, specs))]))
        task_text = self._task_change_text(exam=exam, plan=plan)
        try:
            result = apply_region_upsert(
                exam,
                region_id=region_id,
                student_pdf=student_pdf,
                page_number=page_number,
                box=box,
                specs=specs,
                label=(area_codes or [None])[0],
            )
        except ExamStructureError as exc:
            messagebox.showerror("Bereich nicht gespeichert", str(exc))
            return None
        label = next(r.assigned_area_codes[0] for r in result.exam.regions if r.region_id == result.region_id)
        return self._save_region_edit(
            exam, result, description=f"Bereich {action}: {label}", note=note, task_text=task_text, beside=beside
        )

    def delete_region_immediate(self, *, exam: ExamProject, region_id: str) -> ExamProject:
        """Remove one region (other regions keep id and label); orphaned tasks and invalid marks go with it.

        Returns the unchanged ``exam`` if the user declines or saving fails.
        """
        try:
            result = apply_region_delete(exam, region_id)
        except ExamStructureError as exc:
            messagebox.showerror("Bereich nicht gelöscht", str(exc))
            return exam
        label = next((region_label(region) for region in exam.regions if region.region_id == region_id), "?")
        updated = self._save_region_edit(exam, result, description=f"Bereich gelöscht: {label}", note="")
        return exam if updated is None else updated

    def _save_region_edit(
        self,
        exam: ExamProject,
        result: RegionEditResult,
        *,
        description: str,
        note: str,
        task_text: str | None = None,
        beside: StepPart | None = None,
    ) -> ExamProject | None:
        """Confirm task changes, removed marks and marks left outside in one question, save ``result.exam``, record one history action.

        ``task_text`` is the section from `_task_change_text` (``None`` when
        no existing task changes); removed marks and marks a moved box leaves
        outside add their own sections. All are asked together, never as two
        dialogs in a row.

        An edit that changes nothing (leaving the task field untouched) returns
        ``exam`` itself: no file write, no history action. Otherwise Strg+Z
        would first run steps without any effect, and the step would clear redo.
        """
        before_payload = exam.to_dict()
        if result.exam.to_dict() == before_payload:
            return exam
        sections = [task_text] if task_text else []
        if result.removed_marks:
            sections.append(
                "Diese Symbole gehören danach zu keiner Aufgabe ihres Bereichs mehr und werden entfernt:\n"
                + bullet_listing(result.removed_marks, _MAX_LISTED)
            )
        if result.stranded_marks:
            sections.append(
                "Diese Symbole liegen danach außerhalb ihres Bereichs und fehlen im PDF:\n"
                + bullet_listing(result.stranded_marks, _MAX_LISTED)
            )
        if sections:
            title = "Aufgaben ändern?" if task_text else ("Symbole werden entfernt" if result.removed_marks else "Symbole außerhalb des Bereichs")
            question = "\n\n".join(sections) + "\n\nRückgängig ist mit Strg+Z möglich. Fortfahren?"
            if not messagebox.askyesno(title, question):
                return None
        try:
            exam_file = self._deps.exam_repository.save_exam(result.exam)
        except ExamConflictError as exc:
            messagebox.showerror("Speichern abgebrochen", str(exc))
            return None
        updated = self._deps.exam_repository.load_exam(exam_file)
        self._record_exam_payload_action(
            description=description,
            exam_id=updated.exam_id,
            before_payload=before_payload,
            after_payload=updated.to_dict(),
            beside=beside,
        )
        self.refresh_exam_overview()
        extras = [note] if note else []
        if result.pruned_tasks:
            extras.append(f"Aufgabe(n) ohne Bereich entfernt: {', '.join(result.pruned_tasks)}")
        self._app.set_status(" · ".join([description, *extras]))
        return updated

    def finish_reading_mode(self, *, exam: ExamProject) -> ExamProject:
        before_payload = exam.to_dict()
        # Standard pages without a region that are still open for someone
        # (a Deckblatt marked "ohne Bewertung" for everybody is not missing).
        missing_pages = pages_missing_markings(exam)

        if missing_pages:
            joined = ", ".join(str(page) for page in missing_pages)
            proceed = messagebox.askyesno(
                "Zuschnitt unvollständig",
                f"Es fehlen noch Markierungen auf Standardseiten: {joined}.\nTrotzdem abschließen?",
            )
            if not proceed:
                return exam

        try:
            updated = self._deps.set_reading_complete_usecase.execute(exam=exam, is_complete=True)
        except ExamConflictError as exc:
            messagebox.showerror("Speichern abgebrochen", str(exc))
            return exam
        self._record_exam_payload_action(
            description="Zuschnitt abgeschlossen",
            exam_id=updated.exam_id,
            before_payload=before_payload,
            after_payload=updated.to_dict(),
        )
        self.refresh_exam_overview()
        self._app.set_status("Zuschnitt abgeschlossen")
        return updated

    def set_name_region_immediate(
        self,
        *,
        exam: ExamProject,
        box: tuple[float, float, float, float],
        page_number: int,
    ) -> ExamProject:
        """Persist the (single, shared) Namenmodus region immediately.

        Unlike a standard Aufgaben-Bereich, a name region needs no
        accompanying task/points input, so a drag commits directly here
        instead of going through a draft-then-save step. Any previous
        `name_region` is replaced outright (only one may exist); each
        replacement is its own undo/redo entry, since the region is
        meaningful configuration independent of whether names have been
        typed yet.
        """
        before_payload = exam.to_dict()
        exam.name_region = RegionBox(x0=box[0], y0=box[1], x1=box[2], y1=box[3])
        exam.name_region_page = page_number
        exam_file = self._save_exam_guarded(exam)
        if exam_file is None:
            return exam
        updated = self._deps.exam_repository.load_exam(exam_file)
        self._record_exam_payload_action(
            description="Namensbereich gesetzt",
            exam_id=updated.exam_id,
            before_payload=before_payload,
            after_payload=updated.to_dict(),
        )
        self.refresh_exam_overview()
        self._app.set_status("Namensbereich gespeichert")
        return updated
