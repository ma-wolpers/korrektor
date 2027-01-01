"""Scan-Werkstatt: give the shown page to another person („Andere Abgabe…“), when the scan was split wrongly.

The window only asks: whose page is it, and, if that person already has a page at this
place, whether both change places. Everything else - where the page goes, what stays behind -
is decided by `ScanWorkshopSession.hand_over`. It is a pending edit like any other;
marks and Bereiche move with "Änderungen übernehmen" (`core/domain/page_remap.py`).
"""

from __future__ import annotations

from bw_gui.dialogs import ChoiceOption, FormField, FormSection

from korrektor.adapters.gui.dialog_services import choicedialog, formdialog, messagebox
from korrektor.core.domain.scan_page_order import MissingPage

_TITLE = "Seite einer anderen Abgabe zuordnen"
_SWAP, _APPEND = "swap", "append"


class MainWindowScanWorkshopHandOverMixin:
    """Button „Andere Abgabe…“ of the Scan-Werkstatt."""

    _scan_last_target: str = ""
    """PDF chosen last: several wrong pages in a row mostly belong to the same person."""

    def _hand_over_scan_page(self) -> None:
        """Ask for the person, then move the shown page there; the view stays, so the next page can follow at once."""
        if not self._scan_active():
            return
        session = self._scan_session
        if session.superpage:
            self._status_var.set("Seiten bitte in der Einzelseite einer anderen Abgabe zuordnen")
            return
        if not session.can_hand_over():
            if session.is_current_locked() or session.shows_missing_page():
                self._scan_after(False, locked_message=True)
            else:
                messagebox.showinfo(_TITLE, "Das ist die einzige Seite dieser Abgabe. Eine Abgabe ohne Seiten gibt es nicht.")
            return
        targets = session.hand_over_targets()
        if not targets:
            messagebox.showinfo(_TITLE, "Es gibt keine andere Abgabe, die du bearbeiten kannst.")
            return
        target = self._ask_for_person(targets)
        if target is None:
            return
        name, owner = session.display_names[target], session.display_names[session.current_pdf]
        rival = session.rival_page(target)
        swap = False
        if rival is not None and not isinstance(rival, MissingPage):
            choice = self._ask_about_rival(name, owner)
            if choice is None:
                return
            swap = choice == _SWAP
        self._scan_last_target = target
        position = session.hand_over(target, swap=swap)
        self._scan_after(position is not None)
        if position is not None:
            done = f"Seite mit {name} getauscht" if swap else f"Seite liegt jetzt bei {name} als Seite {position}"
            self._status_var.set(f"{done}, noch nicht übernommen")

    def _ask_for_person(self, targets: list[str]) -> str | None:
        """The PDF of the person the shown page belongs to, ``None`` if cancelled."""
        session = self._scan_session
        choices = [ChoiceOption(pdf, session.display_names[pdf]) for pdf in targets]
        answer = formdialog.askform(
            _TITLE,
            [FormSection(None, [FormField("person", "Gehört zu", self._scan_last_target if self._scan_last_target in targets else "", choices=choices)])],
            intro=(
                f"{session.display_names[session.current_pdf]}, Seite {session.position}: Zeichen und eigene Bereiche auf der Seite gehen mit. "
                "Punkte bleiben bei ihrer Person."
            ),
        )
        return None if answer is None else answer["person"]

    def _ask_about_rival(self, name: str, owner: str) -> str | None:
        """`_SWAP` or `_APPEND`, when ``name`` already has a page where the page of ``owner`` belongs; ``None`` if cancelled."""
        return choicedialog.askchoice(
            _TITLE,
            f"{name} hat an dieser Stelle schon eine Seite.",
            (
                ChoiceOption(_SWAP, "Seiten tauschen", f"Die Seite von {name} kommt dafür zu {owner}."),
                ChoiceOption(_APPEND, "Hinten anfügen", f"Die Seite kommt hinter alle Seiten von {name}."),
            ),
        )
