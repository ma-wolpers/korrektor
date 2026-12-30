"""Kleinster Punkteschritt: Abschnitt „Bewertung“ im Einstellungsdialog und der geltende Schritt.

Stufen, Standard, Schlüssel und Regel kommen aus `stammbuch.point_step`
(Nutzerentscheidung 2026-12-30: der Schritt gehört dem Nutzer, Standard 0,5; Blattwerk
hat dieselbe Einstellung). Gespeichert wird der Rohwert (`AppRuntimeSettings.point_step`).
Ein unlesbarer Wert bleibt stehen und meldet sich beim Gebrauch (`point_step` wirft); er
gilt nie still als Standard, denn der Nutzer hat einen Schritt gewählt.

Wer ihn braucht: das Speichern von Punkten (`UiIntentControllerScoringMixin.save_score_immediate`,
eingetippte Punkte neben dem Schritt werden abgelehnt) und „Kreuze lesen“ (Aufgaben,
deren Anteil nicht passt, bleiben leer).
"""

from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal

from stammbuch.point_step import DEFAULT_POINT_STEP, POINT_STEP_KEY, POINT_STEPS, point_step_of, step_text

from korrektor.adapters.gui.dialog_services import messagebox

from bw_gui.dialogs import SettingsFieldSpec as SharedSettingsFieldSpec
from bw_gui.dialogs import SettingsSectionSpec as SharedSettingsSectionSpec

SECTION_KEY = "grading"
_TITLE = "Bewertung"
_HINT = "Punkte gehen nur in diesen Schritten, von Hand und beim Kreuze lesen. Die volle Punktzahl einer Aufgabe geht immer."


class MainWindowPointStepMixin:
    """Hält den gespeicherten Rohwert (``_point_step_raw``, ``None`` = nie gewählt)."""

    _point_step_raw: str | None = None

    def point_step(self) -> Decimal:
        """Der geltende kleinste Punkteschritt.

        Öffentlich, weil der Controller ihn beim Speichern von Punkten fragt (wie ``set_status``).

        Raises:
            ValueError: Der gespeicherte Wert ist unlesbar (Text für den Nutzer).
        """
        return point_step_of(self._point_step_raw)

    def _point_step_section(self) -> SharedSettingsSectionSpec:
        """Abschnitt „Bewertung“ mit der Auswahl der Stufen aus stammbuch."""
        return SharedSettingsSectionSpec(
            key=SECTION_KEY,
            label=_TITLE,
            fields=(
                SharedSettingsFieldSpec(
                    key=POINT_STEP_KEY,
                    label="Kleinster Punkteschritt",
                    field_type="enum",
                    enum_values=tuple(step_text(step) for step in POINT_STEPS),
                    default=step_text(DEFAULT_POINT_STEP),
                    hint=_HINT,
                ),
            ),
        )

    def _point_step_dialog_values(self) -> dict[str, object]:
        """Der geltende Schritt fürs Dialogfeld; ein unlesbarer zeigt den Standard, gespeichert wird erst beim Übernehmen."""
        try:
            shown = self.point_step()
        except ValueError:
            shown = DEFAULT_POINT_STEP
        return {POINT_STEP_KEY: step_text(shown)}

    def _take_point_step_from_payload(self, payload: Mapping[str, object]) -> None:
        """Übernimmt den Schritt des Commits; ohne das Feld oder bei einer unbrauchbaren Angabe bleibt der alte.

        Args:
            payload: Ergebnis des Einstellungsdialogs.
        """
        if POINT_STEP_KEY not in payload:
            return
        try:
            self._point_step_raw = str(point_step_of(payload[POINT_STEP_KEY]))
        except ValueError as error:
            messagebox.showerror(_TITLE, f"{error}\n\nDer bisherige Punkteschritt gilt weiter.")
