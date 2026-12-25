"""Textfeld-Schrift: Einstellung „Anzeige“ und Anwendung zur Laufzeit.

bw-gui gibt allen Textfeldern ohne eigene Schrift (Notenschlüssel-Schwellen,
Aufgabenfeld, …) seinen Named Font ``BwTextFont``. Die Felder dazu, Auswahl,
Standard und Grenzen kommen fertig aus bw-gui (``bw_gui.dialogs.text_font_settings``);
``AppRuntimeSettings`` speichert nur Rohwerte (``None`` = nicht gesetzt). Dieses
Mixin übersetzt zwischen beiden und wendet die Schrift an: beim Start, live im
Einstellungsdialog (``on_live_apply``) und nach dem Commit.

Eingebettet in ein bw-gui-``ModuleHost``-Fenster gehört die Schrift dem ganzen Fenster
(bw-gui ``MODULE_HOST_CONTRACT.md``, Invariante 5): Die Sektion entfällt dann, und
``BwBaseWindow.apply_text_font_settings`` wendet nichts an. Die gespeicherte Wahl bleibt.
"""

from __future__ import annotations

from collections.abc import Mapping

from bw_gui.dialogs import SettingsSectionSpec as SharedSettingsSectionSpec
from bw_gui.dialogs import (
    TEXT_FONT_FAMILY_KEY,
    TEXT_FONT_SIZE_KEY,
    normalize_text_font_settings,
    text_font_settings_fields,
)


class MainWindowTextFontMixin:
    """Hält die gewählte Textfeld-Schrift (``_text_font_family``/``_text_font_size``, Rohwerte)."""

    _text_font_family: str | None = None
    _text_font_size: int | None = None

    def _text_font_settings_sections(self) -> tuple[SharedSettingsSectionSpec, ...]:
        """Sektion „Anzeige“ mit den bw-gui-Schriftfeldern; eingebettet keine (die Schrift gehört dem Fenster)."""
        if self.is_embedded:
            return ()
        return (SharedSettingsSectionSpec(key="display", label="Anzeige", fields=text_font_settings_fields()),)

    def _text_font_dialog_values(self) -> dict[str, object]:
        """Aktuelle Schrift, normalisiert als ``initial_values`` für den Dialog."""
        return normalize_text_font_settings(
            {TEXT_FONT_FAMILY_KEY: self._text_font_family, TEXT_FONT_SIZE_KEY: self._text_font_size}
        )

    def _apply_text_font_live(self, values: Mapping[str, object]) -> None:
        """Wendet die Schrift aus dem Dialog sofort an (bw-gui ``on_live_apply``); speichert nichts.

        Textfelder folgen dem Named Font von selbst, es ist kein Widget-Zugriff nötig.
        """
        self.apply_text_font_settings(values)

    def _take_text_font_from_payload(self, payload: Mapping[str, object]) -> None:
        """Übernimmt die Schrift aus dem Commit-Payload als Laufzeitwert und wendet sie an.

        Der Commit kommt auch von „Abbrechen“ nach einer Live-Änderung (bw-gui
        ``TOGGLE_CONTRACT.md``); die Live-Wahl bleibt damit erhalten und wird mit
        den anderen Einstellungen gespeichert. Ohne Schriftfelder im Payload (eingebettet
        fehlt die Sektion) bleibt die gespeicherte Wahl, statt auf den Standard zu fallen.
        """
        if TEXT_FONT_FAMILY_KEY not in payload and TEXT_FONT_SIZE_KEY not in payload:
            return
        values = normalize_text_font_settings(payload)
        self._text_font_family = str(values[TEXT_FONT_FAMILY_KEY])
        self._text_font_size = int(values[TEXT_FONT_SIZE_KEY])
        self.apply_text_font_settings(values)

    def _apply_stored_text_font(self) -> None:
        """Wendet beim Start die gespeicherte Schrift an (vor dem Aufbau der Textfelder)."""
        self.apply_text_font_settings(
            {TEXT_FONT_FAMILY_KEY: self._text_font_family, TEXT_FONT_SIZE_KEY: self._text_font_size}
        )
