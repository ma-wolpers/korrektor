"""Zuschnitt Schritt 1: "Bereiche aus Blattwerk" - the measured task boxes of the printed exam become Superseiten regions.

Flow (Stufe 2.9):

1. When: by the button in Schritt 1, or by itself when Schritt 1 starts while the
   exam's layout is usable (`PrintLayout.is_usable`) and there are neither regions
   nor drafts. A layout that is missing or outdated never places anything; the
   button then says why (the source's message).
2. Ask once, only by the button and only if Superseiten regions exist:
   "Fehlende ergänzen" or "Alle ersetzen" (`template_regions`; same task and page
   keeps its ``region_id``, so marks stay).
3. Check (`template_alignment.check_on_print`, in slices through `SlicedRun`, Esc
   stops it): do the pages that get regions lie on the print? Regions are only
   placed if at least one person's do; otherwise the message says to run the
   Auto-Justierung "Mit Blattwerk-Klausur" first - nothing is guessed.
4. Save: one write (`upsert_regions_immediate`, ``remove`` = what "Alle ersetzen"
   drops), one undo step. At most one message, and only if something needs a
   look: persons whose pages are off the print, template pages without exam
   page, codes the task list lacks.
"""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

from korrektor.adapters.gui.dialog_services import choicedialog, messagebox
from korrektor.adapters.gui.listing_texts import bullet_listing
from korrektor.adapters.gui.sliced_run import SlicedRun
from korrektor.core.domain.print_layout import PrintLayout
from korrektor.core.domain.region_edit import RegionEdit
from korrektor.core.domain.task_spec import TaskSpec
from korrektor.core.domain.template_regions import TemplateRegionPlan, template_regions
from korrektor.infrastructure.imaging.analysis_progress import Progress
from korrektor.infrastructure.imaging.template_alignment import OnPrintReport, check_on_print, places_of, template_pages
from korrektor.infrastructure.repositories.template_copies import stored_template
from bw_gui.dialogs import ChoiceOption
from bw_gui.runtime import ui, widgets

_TITLE = "Bereiche aus Blattwerk"
_MAX_LISTED = 10
_AUTO_ADJUST_FIRST = (
    "Keine Abgabe liegt auf der gedruckten Klausur. Richte die Scans zuerst in der Scan-Werkstatt aus: "
    "„Auto-Justierung…“ → „Mit Blattwerk-Klausur“, dann „Änderungen übernehmen“. Danach legt der Zuschnitt die Bereiche an."
)


class MainWindowTemplateRegionsMixin:
    """"Bereiche aus Blattwerk" in Zuschnitt Schritt 1 (module docstring)."""

    def _build_template_regions_button(self, parent) -> None:
        """The button in the Schritt-1 toolbar; shown only for an exam with a layout (`_refresh_template_regions_button`)."""
        self._template_regions_button = widgets.Button(parent, text=_TITLE, style="TButton", command=self._on_template_regions_button)
        self._attach_hover_help(self._template_regions_button, label="Bereiche nach der gedruckten Blattwerk-Klausur anlegen", shortcut=None)

    def _refresh_template_regions_button(self) -> None:
        """Show the button when the exam has a layout of its printed exam (any status: a click then says what is missing)."""
        link = self._current_exam.catalog_link if self._current_exam is not None else None
        self._template_regions_button.pack_forget()
        if link is not None and link.layout is not None:
            self._template_regions_button.pack(side=ui.RIGHT, padx=(0, 8))
        self._template_regions_button.configure(text="Abbrechen" if self._template_regions_run is not None else _TITLE)

    def _offer_template_regions_on_start(self) -> None:
        """Start of Schritt 1: place the regions by themselves if the layout is usable and nothing is there yet."""
        self._refresh_template_regions_button()
        layout = self._usable_layout()
        if layout is not None and not self._current_exam.regions and not self._draft_regions:
            self._start_template_regions(layout, replace_all=False, automatic=True)

    def _on_template_regions_button(self) -> None:
        """The button: stop a running check, or explain a missing layout, or ask (if regions exist) and start."""
        if self._cancel_template_regions() or self._current_exam is None or not self._commit_reading_fields_if_possible():
            return
        link = self._current_exam.catalog_link
        layout = self._usable_layout()
        if layout is None:
            message = link.layout.message if link is not None and link.layout is not None and link.layout.message else ""
            messagebox.showinfo(_TITLE, message or "Zur Blattwerk-Klausur ist keine Lage der Aufgaben gesichert. Exportiere sie in Blattwerk und lies sie neu ein.")
            return
        replace_all = False
        if any(not region.is_single_page for region in self._current_exam.regions):
            choice = choicedialog.askchoice(
                _TITLE,
                "Es gibt schon Bereiche in Schritt 1.",
                (
                    ChoiceOption("add", "Fehlende ergänzen", "Vorhandene Bereiche bleiben, wie sie sind."),
                    ChoiceOption("replace", "Alle ersetzen", "Bereiche von Schritt 1 nach Blattwerk; gleiche Aufgabe auf gleicher Seite behält ihre Markierungen."),
                ),
            )
            if choice is None:
                return
            replace_all = choice == "replace"
        self._start_template_regions(layout, replace_all=replace_all)

    def _usable_layout(self) -> PrintLayout | None:
        """The layout of the printed exam if regions can be placed from it (`template_copies.stored_template`)."""
        if self._current_exam is None or stored_template(self._current_exam) is None:
            return None
        return self._current_exam.catalog_link.layout

    def _start_template_regions(self, layout: PrintLayout, *, replace_all: bool, automatic: bool = False) -> None:
        """Run the check in slices; `_finish_template_regions` places the regions.

        ``automatic`` (start of Schritt 1): scans not yet laid onto the print are
        only said in the status line - opening the Zuschnitt never pops up a
        message for an exam that simply is not aligned yet.
        """
        exam = self._current_exam
        self._template_regions_run = SlicedRun(
            self._reading_canvas,
            self._template_regions_check(exam, layout),
            on_progress=self._show_template_regions_progress,
            on_done=lambda outcome: self._finish_template_regions(layout, outcome, replace_all=replace_all, automatic=automatic),
            on_failed=self._template_regions_failed,
        )
        self._status_var.set(f"{_TITLE}: Lage prüfen … (Esc bricht ab)")
        self._refresh_template_regions_button()
        self._template_regions_run.start()

    @staticmethod
    def _template_regions_check(exam, layout: PrintLayout) -> Generator[Progress, None, tuple[OnPrintReport, dict[int, int]]]:
        """Grundseiten of the copy, then `check_on_print` on the places that get regions."""
        pages = template_pages(Path(exam.folder_path) / layout.template)
        page_of = places_of(pages)
        places = sorted({page_of[region.page] for region in layout.regions if region.page in page_of})
        students = [(student, Path(exam.folder_path) / student.pdf_filename) for student in exam.students]
        report = yield from check_on_print(students, pages, places)
        return report, page_of

    def _show_template_regions_progress(self, progress: Progress) -> None:
        """Status line while the check runs; leaving Schritt 1 ends it."""
        if self._zuschnitt_step() != "reading":
            self._cancel_template_regions()
        else:
            self._status_var.set(f"{_TITLE}: {progress} (Esc bricht ab)")

    def _cancel_template_regions(self) -> bool:
        """Stop a running check, nothing changes; ``True`` if one was running."""
        run, self._template_regions_run = self._template_regions_run, None
        if run is None:
            return False
        run.cancel()
        self._status_var.set(f"{_TITLE} abgebrochen – nichts verändert")
        self._refresh_template_regions_button()
        return True

    def _template_regions_failed(self, exc: Exception) -> None:
        """The check raised: nothing has changed, say so."""
        self._template_regions_run = None
        self._refresh_template_regions_button()
        self._status_var.set(f"{_TITLE} fehlgeschlagen – nichts verändert")
        messagebox.showerror(_TITLE, f"Die Prüfung ist fehlgeschlagen:\n{exc}\n\nEs wurde nichts verändert.")

    def _finish_template_regions(
        self, layout: PrintLayout, outcome: tuple[OnPrintReport, dict[int, int]], *, replace_all: bool, automatic: bool = False
    ) -> None:
        """Plan against the exam as it is now, save as one step, then at most one message."""
        self._template_regions_run = None
        self._refresh_template_regions_button()
        report, page_of = outcome
        if not report.on_print:
            self._status_var.set(f"{_TITLE}: Die Scans liegen noch nicht auf der gedruckten Klausur (Scan-Werkstatt → Auto-Justierung)")
            if not automatic:
                messagebox.showinfo(_TITLE, _AUTO_ADJUST_FIRST)
            return
        plan = template_regions(self._current_exam, layout, page_of, replace_all=replace_all)
        if plan.regions or plan.obsolete:
            edits = [RegionEdit("", region.page_number, (region.box.x0, region.box.y0, region.box.x1, region.box.y1), [TaskSpec(region.code, None)], region_id=region.region_id) for region in plan.regions]
            updated = self._controller.upsert_regions_immediate(exam=self._current_exam, edits=edits, action="aus Blattwerk", remove=plan.obsolete)
            if updated is None:
                return
            self._current_exam = updated
            self._clear_region_selection()
            self._refresh_region_editor()
            self._refresh_page_regions()
            self._apply_detail_labels(updated)
        self._status_var.set(template_regions_status(plan))
        if plan.needs_a_look or report.off:
            messagebox.showinfo(_TITLE, template_regions_message(plan, report, self._display_names()))

    def _display_names(self) -> dict[str, str]:
        """PDF file name -> display name of the current exam's persons."""
        return {student.pdf_filename: student.display_name for student in self._current_exam.students}


def template_regions_status(plan: TemplateRegionPlan) -> str:
    """Status line after "Bereiche aus Blattwerk"."""
    parts = [f"{_TITLE}: {len(plan.regions)} Bereich(e) angelegt oder angepasst" if plan.regions else f"{_TITLE}: alle Bereiche sind schon da"]
    if plan.kept:
        parts.append(f"{plan.kept} schon vorhanden")
    if plan.obsolete:
        parts.append(f"{len(plan.obsolete)} entfernt")
    return " · ".join(parts)


def template_regions_message(plan: TemplateRegionPlan, report: OnPrintReport, names: dict[str, str]) -> str:
    """The one message when something needs a look: persons off the print, unplaced pages, unknown codes."""
    lines = []
    if report.off:
        persons = [f"{names.get(pdf, pdf)}: Seite {', '.join(map(str, places))}" for pdf, places in report.off.items()]
        lines.append(
            "Diese Seiten liegen nicht auf der gedruckten Klausur. Die Bereiche gelten für alle, prüfe dort den Ausschnitt "
            "oder richte die Seiten in der Scan-Werkstatt aus:\n" + bullet_listing(persons, _MAX_LISTED)
        )
    if plan.unplaced_pages:
        lines.append(f"Für Seite {', '.join(map(str, plan.unplaced_pages))} der Blattwerk-Klausur gibt es keine Seite in den Abgaben.")
    if plan.unknown_codes:
        lines.append(f"Nicht in der Aufgabenliste, daher ohne Bereich: {', '.join(plan.unknown_codes)}.")
    return "\n\n".join(lines)
