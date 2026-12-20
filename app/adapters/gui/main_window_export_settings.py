"""Export-Einstellungen: Sektion „Export“ im Einstellungsdialog und Anwendung zur Laufzeit.

bw-gui liefert die beiden Felder fertig (``bw_gui.dialogs.export_settings``,
bw-gui-Entscheidung 48): „PDFs nach dem Export automatisch öffnen“ (Standard an)
und „Gesperrte Zieldatei“ (Standard „Fehler melden“, Entscheidung 46).
``AppRuntimeSettings`` speichert nur Rohwerte (``None`` = nicht gesetzt). Dieses
Mixin übersetzt zwischen beiden und tauscht den Export-Schnappschuss
(``apply_export_settings``), den jeder Export einmal zu Beginn liest: beim Start
und nach dem Commit des Einstellungsdialogs. Gleiches Muster wie die
Textfeld-Schrift (`main_window_text_font.py`).
"""

from __future__ import annotations

from collections.abc import Mapping

from bw_gui.dialogs import SettingsSectionSpec as SharedSettingsSectionSpec
from bw_gui.dialogs.export_settings import (
    LOCKED_TARGET_POLICY_KEY,
    OPEN_AFTER_EXPORT_KEY,
    apply_export_settings,
    export_settings_fields,
    normalize_export_settings,
)


class MainWindowExportSettingsMixin:
    """Hält die Export-Einstellungen als Rohwerte (``_export_open_after``/``_export_locked_target_policy``)."""

    _export_open_after: bool | None = None
    _export_locked_target_policy: str | None = None

    def _export_settings_raw(self) -> dict[str, object]:
        """Die Rohwerte unter den bw-gui-Schlüsseln (``None`` = nicht gesetzt)."""
        return {OPEN_AFTER_EXPORT_KEY: self._export_open_after, LOCKED_TARGET_POLICY_KEY: self._export_locked_target_policy}

    def _export_settings_section(self) -> SharedSettingsSectionSpec:
        """Sektion „Export“ des Einstellungsdialogs mit den bw-gui-Exportfeldern."""
        return SharedSettingsSectionSpec(key="export", label="Export", fields=export_settings_fields())

    def _export_settings_dialog_values(self) -> dict[str, object]:
        """Gespeicherte Export-Einstellungen, normalisiert als ``initial_values`` für den Dialog."""
        return normalize_export_settings(self._export_settings_raw())

    def _take_export_settings_from_payload(self, payload: Mapping[str, object]) -> None:
        """Übernimmt die Export-Werte aus dem Commit-Payload (normalisiert) und tauscht den Schnappschuss.

        Unbekannte oder fehlende Werte werden zum bw-gui-Standard; gespeichert
        werden danach die normalisierten Werte (``_apply_settings_dialog_payload``).
        """
        values = normalize_export_settings(
            {key: payload.get(key) for key in (OPEN_AFTER_EXPORT_KEY, LOCKED_TARGET_POLICY_KEY)}
        )
        self._export_open_after = bool(values[OPEN_AFTER_EXPORT_KEY])
        self._export_locked_target_policy = str(values[LOCKED_TARGET_POLICY_KEY])
        apply_export_settings(values)

    def _apply_stored_export_settings(self) -> None:
        """Wendet beim Start die gespeicherten Export-Einstellungen an (``None`` = bw-gui-Standard)."""
        apply_export_settings(self._export_settings_raw())
