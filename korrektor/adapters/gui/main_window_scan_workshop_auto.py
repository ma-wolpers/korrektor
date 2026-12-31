"""Scan-Werkstatt: the "Auto-Justierung…" button - ask once, run the analysis in slices, fill the pending edits.

The analysis (`run_auto_adjust`) is a generator that must run on the UI
thread (PyMuPDF is not thread-safe); `sliced_run.SlicedRun` runs it in slices, so
the window stays responsive, and the status line shows the progress. While it runs, every Werkstatt edit
is ignored (`_scan_active` is false) - the result replaces the pending
edits, so edits made meanwhile would be lost silently. Esc / "Zurück zur
Klausur" cancel it without changing anything.
"""

from __future__ import annotations

from pathlib import Path

from korrektor.adapters.gui.dialog_services import choicedialog, filedialog, messagebox
from korrektor.adapters.gui.listing_texts import bullet_listing
from korrektor.adapters.gui.sliced_run import SlicedRun
from korrektor.infrastructure.imaging.analysis_progress import Progress
from korrektor.infrastructure.imaging.scan_auto_adjust import AutoResult, ScanSource, run_auto_adjust
from korrektor.infrastructure.repositories.template_copies import stored_template
from bw_gui.dialogs import ChoiceOption

_MAX_LISTED = 10


class MainWindowScanWorkshopAutoMixin:
    """Auto-Justierung of the Scan-Werkstatt (button in the action bar)."""

    def _scan_auto_running(self) -> bool:
        """True while an Auto-Justierung is being computed."""
        return self._scan_auto_run is not None

    def _start_scan_auto_adjust(self) -> None:
        """Ask once (with/without template, names what gets replaced), then start the analysis in slices."""
        session = self._scan_session
        if session is None or self._scan_auto_running():
            return
        persons = [pdf for pdf in session.pdfs if pdf not in session.locked]
        if not persons:
            messagebox.showinfo("Auto-Justierung", "Alle Personen sind gesperrt:\n" + bullet_listing(session.lock_lines()))
            return
        text = (
            "Korrektor erkennt die Grundseiten, sortiert sie, dreht sie gerade (auch über Kopf), legt sie deckungsgleich "
            "übereinander und merkt weiße Seiten zum Löschen vor. Alles landet als offene Änderung - du prüfst und übernimmst danach.\n\n"
            "Mit Vorlage (die leere Klausur-PDF) richtet sich alles nach ihr; ohne Vorlage entscheidet die Mehrheit der Abgaben. "
            "Handbeschriebene Zusatzblätter werden nach dem Schriftbild gedreht (Hinweis „gewendet?“). "
            "Fehlen vielen Abgaben Seiten, nimm am besten die Vorlage."
        )
        if session.changed_pdfs():
            text += f"\n\nDie offenen Änderungen bei {len(session.changed_pdfs())} Person(en) werden dabei ersetzt."
        if any(session.states[pdf].added_places() for pdf in persons):
            text += " Das gilt auch für zurückgeholte Originalseiten: Übernimm sie vorher, wenn du sie behalten willst."
        if session.locked:
            text += "\n\nGesperrt sind und unverändert bleiben:\n" + bullet_listing(session.lock_lines())
        stored = stored_template(self._current_exam)
        options = (
            ChoiceOption("template", "Mit Vorlage-PDF…", "Danach wählst du die leere Klausur-PDF."),
            ChoiceOption("none", "Ohne Vorlage", "Grundseiten und Reihenfolge aus den Abgaben selbst."),
        )
        if stored is not None:
            blattwerk = ChoiceOption(
                "blattwerk",
                "Mit Blattwerk-Klausur",
                "Die gesicherte gedruckte Klausur ist die Vorlage; auch ein verkleinerter Druck wird auf ihre Größe gebracht.",
            )
            options = (blattwerk, *options)
        choice = choicedialog.askchoice("Auto-Justierung", text, options)
        if choice is None:
            return
        template = stored if choice == "blattwerk" else None
        if choice == "template":
            raw = filedialog.askopenfilename(
                title="Vorlage-PDF wählen (leere Klausur)",
                initialdir=str(Path(self._current_exam.folder_path).parent),
                filetypes=[("PDF", "*.pdf"), ("Alle Dateien", "*.*")],
            )
            if not raw:
                return
            template = Path(raw)
        folder = Path(self._current_exam.folder_path)
        self._scan_auto_run = SlicedRun(
            self._scan_view.canvas,
            run_auto_adjust([ScanSource(pdf, folder / pdf) for pdf in persons], template=template),
            on_progress=self._show_scan_auto_progress,
            on_done=self._finish_scan_auto_adjust,
            on_failed=self._scan_auto_failed,
        )
        self._status_var.set("Auto-Justierung startet … (Esc bricht ab)")
        self._scan_auto_run.start()

    def _show_scan_auto_progress(self, progress: Progress) -> None:
        """Status line while the analysis runs."""
        self._status_var.set(f"Auto-Justierung: {progress} (Esc bricht ab)")

    def _scan_auto_failed(self, exc: Exception) -> None:
        """The analysis raised: nothing has changed yet, say so."""
        self._scan_auto_run = None
        messagebox.showerror("Auto-Justierung", f"Die Auto-Justierung ist fehlgeschlagen:\n{exc}\n\nEs wurde nichts verändert.")
        self._status_var.set("Auto-Justierung fehlgeschlagen - nichts verändert")

    def _cancel_scan_auto_adjust(self) -> bool:
        """Stop a running Auto-Justierung (nothing changes); True if one was running."""
        run = self._scan_auto_run
        if run is None:
            return False
        self._scan_auto_run = None
        run.cancel()
        self._status_var.set("Auto-Justierung abgebrochen - nichts verändert")
        return True

    def _finish_scan_auto_adjust(self, result: AutoResult) -> None:
        """Fill the pending edits, jump to the first page to check, and summarise in one message."""
        self._scan_auto_run = None
        session = self._scan_session
        if session is None:
            return
        try:
            changed = session.apply_auto_plan(result.plans, result.slot_count)
        except ValueError as exc:
            messagebox.showerror("Auto-Justierung", f"{exc}\n\nEs wurde nichts verändert. Bitte die Scan-Werkstatt verlassen und neu öffnen.")
            self._status_var.set("Auto-Justierung abgebrochen - nichts verändert")
            return
        session.go_first_review()
        self._render_scan_workshop()
        self._status_var.set(f"Auto-Justierung: {len(changed)} Person(en) vorbelegt - bitte prüfen, dann „Änderungen übernehmen“")
        messagebox.showinfo("Auto-Justierung", scan_auto_summary(result, session.display_names, session.review_count()))


def scan_auto_summary(result: AutoResult, display_names: dict[str, str], review_count: int) -> str:
    """One message after the run: what was done, what to check, whose scan lacks pages, which order is a guess."""
    plans = result.plans
    copies = sum(len(plan.copy_of) for plan in plans.values())
    white = sum(edit.deleted for plan in plans.values() for edit in plan.edits.values()) - copies
    turned = sum(abs(edit.rotation_deg) > 45 for plan in plans.values() for edit in plan.edits.values() if not edit.deleted)
    source = "der Vorlage" if result.used_template else "den Abgaben (Mehrheit)"
    lines = [
        f"{len(plans)} Person(en) bearbeitet, {result.slot_count} Grundseite(n) aus {source}.",
        f"{white} weiße Seite(n) zum Löschen vorgemerkt, {turned} Seite(n) gewendet.",
    ]
    if copies:
        lines.append(f"{copies} Dopplung(en) zum Löschen vorgemerkt: dasselbe Blatt wurde zweimal gescannt (Entf holt eine Seite zurück).")
    if result.scales:
        printed = [1.0 / scale for scale in result.scales]
        low, high = f"{min(printed) * 100:.0f} %", f"{max(printed) * 100:.0f} %"
        span = low if low == high else f"{low} bis {high}"
        lines.append(f"{len(printed)} Seite(n) waren mit {span} Größe gedruckt und sind auf Vorlagengröße gebracht.")
    if review_count:
        lines.append(f"{review_count} Seite(n) bitte prüfen (Spalte „Status“: unsicher, gewendet?, doppelt?, keine Grundseite, vermutlich leer, Rand prüfen).")
    missing = [f"{display_names.get(pdf, pdf)}: GS {', '.join(map(str, plan.missing_slots))}" for pdf, plan in plans.items() if plan.missing_slots]
    if missing:
        lines.append(f"\nBei {len(missing)} Person(en) fehlen Seiten im Scan (als Lücke eingetragen):\n" + bullet_listing(missing, _MAX_LISTED))
    if result.unsure_neighbours:
        pairs = ", ".join(f"GS {first} vor GS {second}" for first, second in result.unsure_neighbours)
        lines.append(f"\nReihenfolge bitte prüfen, keine Abgabe belegt sie: {pairs}.")
    lines.append("\nNichts ist gespeichert, bis du „Änderungen übernehmen“ wählst.")
    return "\n".join(lines)
