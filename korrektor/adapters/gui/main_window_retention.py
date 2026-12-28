"""Löschfristen im Hauptfenster: Hinweis über der Klausurübersicht, Dialog, Löschlauf, Einstellungen.

Felder und Dialog kommen aus bw-gui (``RETENTION_CONTRACT.md``), Regel und
Standardwerte aus ``stammbuch.retention``; ``AppRuntimeSettings.retention`` hält nur
Rohwerte. Im Schulpiloten entscheidet dessen eine Einstellung
(``effective_retention_settings``), der Abschnitt entfällt dann hier.

Eine Klausur mit Bereichen geht immer durch die Sichtprüfung (`ExamReview`). Bricht
man sie ab, endet der ganze Lauf: Die übrigen bleiben fällig.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date

from stammbuch.retention import Deferral, Remainder, RetentionPolicy
from stammbuch.retention_texts import hint, nothing_due

from korrektor.adapters.gui.dialog_services import messagebox
from korrektor.adapters.gui.exam_review_window import ExamReview
from korrektor.adapters.gui.retention_texts import NOTICE, SCRAMBLED_NOTICE, TITLE, dialog_items, foreign_files_text
from korrektor.core.usecases.list_exams_usecase import ExamOverview
from korrektor.infrastructure.repositories.exam_remainder import StagedExam

from bw_gui.dialogs import RETENTION_KEYS, RetentionDialogService, retention_settings_section
from bw_gui.dialogs import SettingsSectionSpec as SharedSettingsSectionSpec
from bw_gui.files import FileServiceError
from bw_gui.runtime import ui, widgets


class MainWindowRetentionMixin:
    """Löschfristen anzeigen, entscheiden und einstellen."""

    _retention: dict[str, object] = {}
    """Gespeicherte Rohwerte des Abschnitts „Löschfristen“."""
    _retention_problem: str = ""
    """Warum ein unterbrochener Löschlauf nicht beendet werden konnte."""

    # --- Einstellungen ------------------------------------------------------

    def _retention_sections(self) -> tuple[SharedSettingsSectionSpec, ...]:
        """Abschnitt „Löschfristen“; keiner, wenn das umgebende Fenster darüber entscheidet."""
        if not self.owns_retention_settings:
            return ()
        return (retention_settings_section(defaults=RetentionPolicy().to_settings()),)

    def _retention_dialog_values(self) -> dict[str, object]:
        """Gespeicherte Werte, ergänzt um die Standardwerte."""
        return {**RetentionPolicy().to_settings(), **self._retention}

    def _take_retention_from_payload(self, payload: Mapping[str, object]) -> None:
        """Übernimmt die Fristen des Commits; ohne den Abschnitt oder bei einer unbrauchbaren Angabe bleiben die alten.

        Args:
            payload: Ergebnis des Einstellungsdialogs.
        """
        taken = {key: payload[key] for key in RETENTION_KEYS if key in payload}
        if not taken:
            return
        try:
            self._retention = RetentionPolicy.from_settings(taken).to_settings()
        except ValueError as error:
            messagebox.showerror(TITLE, f"{error}\n\nDie bisherigen Löschfristen gelten weiter.")

    def _retention_policy(self) -> RetentionPolicy:
        """Geltende Fristen, im Schulpiloten dessen Einstellung.

        Raises:
            ValueError: Die gespeicherten Werte sind unbrauchbar.
        """
        return RetentionPolicy.from_settings(self.effective_retention_settings(self._retention))

    # --- Hinweis ------------------------------------------------------------

    def _build_retention_hint(self) -> None:
        """Legt die Hinweiszeile an; sichtbar wird sie erst mit Text."""
        self.retention_hint_var = ui.StringVar(value="")
        self.retention_hint_label = widgets.Label(self._overview_view, textvariable=self.retention_hint_var, justify=ui.LEFT)

    def _show_retention_hint(self) -> None:
        """Zeigt über der Übersicht, was fällig ist; ein Fehler steht in derselben Zeile und hält nichts auf."""
        text = ""
        if self._controller is not None:
            try:
                items = self._controller.exam_retentions(list(self._rows_by_tree_id.values()), self._retention_policy(), date.today())
                text = hint(item.status for item in items)
            except (FileServiceError, ValueError) as error:
                text = f"Löschfristen konnten nicht geprüft werden: {error}"
        self.retention_hint_var.set("\n".join(line for line in (self._retention_problem, text) if line))
        if self.retention_hint_var.get():
            self.retention_hint_label.pack(anchor=ui.W, pady=(0, 8), before=self._tree)
        else:
            self.retention_hint_label.pack_forget()

    def _finish_interrupted_deletions(self) -> str:
        """Beendet bestätigte, aber unterbrochene Löschläufe (Start, anderer Ablageordner); liefert den Statustext dazu."""
        self._retention_problem = ""
        try:
            finished = self._controller.finish_interrupted_deletions()
        except (FileServiceError, ValueError) as error:
            self._retention_problem = f"Ein Löschlauf wurde nicht beendet: {error} Korrektor versucht es beim nächsten Start erneut."
            return ""
        return "Ein unterbrochener Löschlauf wurde beendet" if finished else ""

    # --- Dialog und Löschlauf -----------------------------------------------

    def _menu_retention(self) -> None:
        """Menü „Datei“ → „Löschfristen…“: fällige und angekündigte Klausuren zeigen und die Entscheidungen ausführen."""
        if self._controller is None or self._scan_edits_pending(TITLE) or not self._return_to_overview():
            return
        self._controller.refresh_exam_overview()
        today = date.today()
        try:
            policy = self._retention_policy()
            overviews, errors = self.deps.list_exams_usecase.execute()
            items = self._controller.exam_retentions(overviews, policy, today)
        except (FileServiceError, ValueError) as error:
            messagebox.showerror(TITLE, str(error))
            return
        keeps = policy.remainder is Remainder.SCRAMBLED
        scrambled = {exam.exam_id for exam in overviews if keeps and exam.region_count}
        unreadable = f"Nicht lesbar und deshalb nicht geprüft: {', '.join(str(error.exam_file.parent) for error in errors)}. " if errors else ""
        shown = dialog_items(items, scrambled, today)
        if not shown:
            messagebox.showinfo(TITLE, unreadable + nothing_due(item.status for item in items))
            return
        decision = RetentionDialogService().ask(
            TITLE, shown,
            check_deferral=lambda _key, until, reason: Deferral.decided_on(today, until, reason),
            notice=unreadable + NOTICE + (SCRAMBLED_NOTICE if scrambled else ""),
            parent=self.root,
        )
        if decision is None:
            return
        try:
            if decision.defer:
                self._controller.postpone_deletion({key: Deferral.decided_on(today, *answer) for key, answer in decision.defer.items()})
        except (FileServiceError, ValueError) as error:
            messagebox.showerror(TITLE, f"Nicht zurückgestellt und nichts gelöscht: {error}")
            return
        by_id = {exam.exam_id: exam for exam in overviews}
        exam_ids = {item.key: item.exam_id for item in items}
        queue = [by_id[exam_ids[key]] for key in decision.delete]
        self._delete_next(queue, scrambled, done=[], foreign={}, postponed=len(decision.defer))

    def _delete_next(self, queue: list[ExamOverview], scrambled: set[str], *, done: list[str], foreign: dict[str, list[str]], postponed: int) -> None:
        """Löscht die erste Klausur aus *queue* und danach die übrigen; am Ende folgt der Bericht.

        Args:
            queue: Noch zu löschende Klausuren.
            scrambled: IDs der Klausuren, von denen verwürfelte Daten bleiben.
            done: Namen der schon gelöschten.
            foreign: Liegen gebliebene Dateien je Klausur.
            postponed: Anzahl der Zurückstellungen (für den Bericht).
        """
        if not queue:
            self._report_deletions(done, foreign, postponed)
            return
        exam, *rest = queue

        def deleted(run) -> bool:
            """Führt *run* aus und merkt sich das Ergebnis; ``False`` nach einer Fehlermeldung."""
            try:
                left = run()
            except (FileServiceError, ValueError) as error:
                messagebox.showerror(
                    TITLE, f"„{exam.exam_name}“ wurde nicht vollständig gelöscht: {error}\n\nKorrektor macht beim nächsten Start weiter."
                )
                return False
            done.append(exam.exam_name)
            if left:
                foreign[exam.exam_name] = left
            return True

        def go_on(successful: bool) -> None:
            """Weiter mit den übrigen, nach Abbruch oder Fehler nur noch der Bericht."""
            self._delete_next(rest if successful else [], scrambled, done=done, foreign=foreign, postponed=postponed)

        if exam.exam_id not in scrambled:
            go_on(deleted(lambda: self._controller.erase_exam(exam.exam_id, exam.exam_file)))
            return
        ExamReview(
            self.root, theme_key=self._tooltip_theme_key, exam_name=exam.exam_name, steps=self.deps.exam_erasure.stage(exam.exam_file),
            confirm=lambda staged: deleted(lambda: self._controller.replace_by_anonymized(staged)),
            discard=self._discard_new_pages, on_closed=go_on,
            key_context={"hsm_contract": self._hsm_contract, "on_dispatch": self._record_laufkern_intent_dispatch},
        )

    def _discard_new_pages(self, staged: StagedExam) -> None:
        """Verwirft die neuen Seiten; bleibt etwas liegen, räumt der nächste Start es weg."""
        try:
            self.deps.exam_erasure.discard(staged)
        except FileServiceError as error:
            self.set_status(f"Neue Seiten noch nicht gelöscht: {error}")

    def _report_deletions(self, done: list[str], foreign: dict[str, list[str]], postponed: int) -> None:
        """Übersicht neu laden, sagen, was geschehen ist, und liegen gebliebene Dateien nennen."""
        if done:
            self._annotation_clipboard = None  # ein kopierter Kommentar kann einen Namen enthalten
        self._controller.refresh_exam_overview()
        parts = [f"{len(done)} Klausur(en) endgültig gelöscht oder entpersonalisiert"] if done else []
        parts += [f"{postponed} zurückgestellt"] if postponed else []
        self.set_status("Löschfristen: " + (", ".join(parts) or "nichts gelöscht"))
        if foreign:
            messagebox.showwarning(TITLE, foreign_files_text(foreign))
