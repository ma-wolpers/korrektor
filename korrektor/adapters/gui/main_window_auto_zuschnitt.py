"""Zuschnitt Schritt 2: "Aufgaben erkennen…" - ask for the task list, read the open pages, put the suggestions on them.

What a suggestion is and how the teacher accepts it is in
`zuschnitt_suggestions`; this module starts and ends the reading.

GRENZE: only pages without a region are read (`page_coverage.open_pages`). Where
one frame was drawn by hand, the others of this page are drawn by hand as well.
"""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path
from uuid import uuid4

from korrektor.adapters.gui.dialog_services import messagebox, simpledialog
from korrektor.adapters.gui.main_window_types import DraftRegion
from korrektor.adapters.gui.sliced_run import SlicedRun
from korrektor.adapters.undo import StepPart
from korrektor.core.domain.catalog_tasks import checklist_groups
from korrektor.core.domain.models import ExamProject
from korrektor.core.domain.page_coverage import open_pages
from korrektor.core.domain.task_spec import TaskSpec, format_task_specs, parse_task_specs
from korrektor.infrastructure.imaging.analysis_progress import Progress
from korrektor.infrastructure.imaging.mark_learning import learned_classifier
from korrektor.infrastructure.imaging.mark_reader import ReadPlaces
from korrektor.infrastructure.imaging.mark_reading_run import Place, read_places
from korrektor.infrastructure.imaging.page_raster import rasterize_darkest
from korrektor.infrastructure.imaging.writing_ink import MARK_SCALE
from korrektor.infrastructure.pdf.student_page import student_page

_TITLE = "Aufgaben erkennen"


def task_plan_problem(text: str) -> str | None:
    """Why ``text`` is no task list (German), or ``None``."""
    result = parse_task_specs(text)
    return result.error or (None if result.items else "Bitte mindestens eine Aufgabe eintragen, z. B. 1a-c:2.")


class MainWindowAutoZuschnittMixin:
    """The run behind "Aufgaben erkennen…"."""

    def _on_auto_button(self) -> None:
        """The button starts the run or stops the running one."""
        if not self._cancel_auto_zuschnitt():
            self._start_auto_zuschnitt()

    def _start_auto_zuschnitt(self) -> None:
        """Read all pages of this exam that are still open; asks for the task list unless a Blattwerk exam has it."""
        if self._current_exam is None or self._controller is None or not self._commit_reading_fields_if_possible():
            return
        if self._learn_run is not None:
            messagebox.showinfo(_TITLE, "Korrektor lernt gerade aus anderen Klausuren. Bitte warten oder im Menü „Klausur“ abbrechen.")
            return
        if not open_pages(self._current_exam):
            messagebox.showinfo(_TITLE, "Es gibt keine offenen Seiten: Jede trägt schon einen Bereich oder ist ohne Bewertung.")
            return
        if self._current_exam.catalog_link is None and not self._ask_task_plan():
            return
        self._learn_from_open_exam()  # this run profits from what was confirmed after the last one
        self._auto_run = SlicedRun(
            self._reading_canvas,
            self._recognition(self._current_exam, open_pages(self._current_exam)),
            on_progress=self._show_auto_progress,
            on_done=self._finish_auto_zuschnitt,
            on_failed=self._auto_zuschnitt_failed,
        )
        self._status_var.set(f"{_TITLE} startet … (Esc bricht ab)")
        self._refresh_auto_bar()
        self._auto_run.start()

    def _ask_task_plan(self) -> bool:
        """Show the task list for typing or checking and save it; ``False`` = cancelled or not saved.

        It is shown at every start, filled in, so a typing mistake can be
        corrected; Enter goes on.
        """
        known = [TaskSpec(entry.code, entry.points, entry.bonus) for group in checklist_groups(self._current_exam) for entry in group.entries]
        text = simpledialog.askstring(
            _TITLE,
            "Welche Aufgaben hat die Klausur? Mit Punkten, z. B. 1a-c:2; 2a:3; 2b:1,5",
            initialvalue=format_task_specs(known),
            validate=task_plan_problem,
        )
        if text is None:
            return False
        updated = self._controller.set_task_plan_immediate(exam=self._current_exam, specs=parse_task_specs(text).items)
        if updated is None:
            return False
        self._current_exam = updated
        self._refresh_region_editor()
        return True

    def _recognition(self, exam: ExamProject, places: list[Place]) -> Generator[Progress, None, dict[Place, ReadPlaces]]:
        """The whole run: adjust the model to what was learned, then read ``places`` with it."""
        repository = self.deps.mark_sample_repository
        classifier, renewed_samples = yield from learned_classifier(repository.load())
        if renewed_samples is not None:
            repository.save(renewed_samples)
        return (yield from read_places(places, lambda place: self._draw_for_reading(exam, place), classifier))

    def _draw_for_reading(self, exam: ExamProject, place: Place):
        """Raster of one page of ``exam`` for the reader."""
        pdf, page_number = place
        student = next(item for item in exam.students if item.pdf_filename == pdf)
        document = self._pdf_documents.document(Path(exam.folder_path) / pdf)
        return rasterize_darkest(student_page(document, student, page_number), MARK_SCALE)

    def _show_auto_progress(self, progress: Progress) -> None:
        """Status line while pages are read; leaving the Zuschnitt ends the run."""
        if self._zuschnitt_step() is None:
            self._cancel_auto_zuschnitt()
        else:
            self._status_var.set(f"{progress} (Esc bricht ab)")

    def _cancel_auto_zuschnitt(self) -> bool:
        """Stop a running recognition, nothing changes; ``True`` if one was running."""
        run, self._auto_run = self._auto_run, None
        if run is None:
            return False
        run.cancel()
        self._status_var.set(f"{_TITLE} abgebrochen – nichts verändert")
        self._refresh_auto_bar()
        return True

    def _auto_zuschnitt_failed(self, exc: Exception) -> None:
        """The reading raised: nothing has changed yet, say so."""
        self._auto_run = None
        self._refresh_auto_bar()
        self._status_var.set(f"{_TITLE} fehlgeschlagen – nichts verändert")
        messagebox.showerror(_TITLE, f"Die Erkennung ist fehlgeschlagen:\n{exc}\n\nEs wurde nichts verändert.")

    def _finish_auto_zuschnitt(self, pages: dict[Place, ReadPlaces]) -> None:
        """Put the new suggestions on the pages that are still open, as one undo step, and show the first of them."""
        self._auto_run = None
        still_open = set(open_pages(self._current_exam))
        asked = [place for place in open_pages(self._current_exam) if place in pages]
        self._read_pages.update(pages)
        self._remember_draft_text()
        parts, count, covered = self._replace_suggestions(set(asked))
        if parts:
            self._controller.record_draft_step(f"Vorschläge: {count} Bereiche", StepPart.joined(parts))
        if self._selected_region_kind == "draft" and self._selected_region_id not in self._draft_regions:
            self._clear_region_selection()
        self._refresh_region_editor()
        self._refresh_page_regions()
        texts = [f"{count} Bereiche auf {len(covered)} Seiten vorgeschlagen" if count else "Keine Aufgaben erkannt"]
        if missed := len(asked) - len(covered):
            texts.append(f"{missed} Seite(n) ohne Vorschlag")
        if unread := len(still_open) - len(asked):
            texts.append(f"{unread} Seite(n) nicht lesbar")
        self._status_var.set(" · ".join(texts))
        if covered and self._extra_mode_active and self._current_place() not in covered and self._selected_region_id is None:
            self._go_to_next_drafts()

    def _replace_suggestions(self, places: set[Place]) -> tuple[list[StepPart], int, set[Place]]:
        """Swap the unconfirmed suggestions on ``places`` for new ones; returns the changes made, how many are new and where."""
        parts: list[StepPart] = []

        def change(draft: DraftRegion, place) -> None:
            parts.append(self._draft_change(draft, place))
            parts[-1].redo()

        for draft in [draft for draft in self._draft_regions.values() if draft.unconfirmed and draft.place[:2] in places]:
            change(draft, None)
        covered: set[Place] = set()
        count = 0
        for pdf in dict.fromkeys(pdf for pdf, _page in sorted(places)):
            for region in self._derive_suggestions(pdf):
                if (pdf, region.page) not in places:
                    continue
                draft = DraftRegion(f"draft-{uuid4().hex[:10]}", pdf, region.page, region.box, [self._next_area_label()], region.text, region)
                change(draft, draft.place)
                covered.add((pdf, region.page))
                count += 1
        return parts, count, covered
