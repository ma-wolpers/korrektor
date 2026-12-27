"""Darstellung: bw-guis gemeinsamer Abschnitt (Theme, Farbstärke, Skalierung, Textschrift, Bewegung, Fenstergröße).

Felder, Auswahl, Standards und Grenzen kommen fertig aus bw-gui
(``bw_gui.dialogs.appearance_settings``, ``docs/APPEARANCE_SETTINGS_CONTRACT.md``).
``AppRuntimeSettings.appearance`` speichert nur Rohwerte; dieses Mixin übersetzt
zwischen Speicher und Fenster:

- beim Start: ``_stored_theme_key`` und ``_appearance`` gehen an ``BwBaseWindow``
  (Skalierung, Farbstärke, Schrift und Bewegung wirken vor dem ersten Stil);
- im Dialog live (``on_live_apply``) und nach dem Commit über
  ``BwBaseWindow.apply_appearance_settings``; das Theme läuft dabei über ``apply_theme``,
  denselben Weg wie das Ansicht-Menü, und wird dort gespeichert;
- „Fenstergröße merken“ über bw-guis ``geometry_memory``.

Eingebettet in ein bw-gui-``ModuleHost``-Fenster gehört all das dem ganzen Fenster
(bw-gui ``MODULE_HOST_CONTRACT.md``, Invariante 5): Der Abschnitt entfällt, nichts
wird angewendet und das Host-Theme wird nicht als eigenes gespeichert.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import replace

from bw_gui.dialogs import (
    APPEARANCE_KEYS,
    REMEMBER_WINDOW_GEOMETRY_KEY,
    THEME_KEY,
    appearance_settings_section,
    normalize_appearance_settings,
)
from bw_gui.dialogs import SettingsSectionSpec as SharedSettingsSectionSpec

LOG = logging.getLogger(__name__)

KORREKTOR_DEFAULT_THEME = "sand_terracotta"
"""Start-Theme des Korrektors (eigener Standard erlaubt, Nutzerentscheidung 2026-12-27)."""

WINDOW_GEOMETRY_KEY = "window_geometry"
"""Gemerkte Fenstergröße im Rohwert-Objekt ``appearance`` (Inhalt bestimmt bw-gui)."""


class MainWindowAppearanceMixin:
    """Hält die Darstellungs-Rohwerte (``_appearance``) und verbindet sie mit bw-gui."""

    _appearance: dict[str, object] = {}
    _window_geometry_memory = None

    def _stored_theme_key(self) -> str:
        """Gespeichertes Theme (normalisiert), sonst ``KORREKTOR_DEFAULT_THEME``."""
        return str(normalize_appearance_settings(self._appearance, default_theme=KORREKTOR_DEFAULT_THEME)[THEME_KEY])

    def _appearance_sections(self) -> tuple[SharedSettingsSectionSpec, ...]:
        """Abschnitt „Darstellung“ aus bw-gui; eingebettet keiner (er gehört dem Fenster)."""
        section = appearance_settings_section(embedded=self.is_embedded, default_theme=KORREKTOR_DEFAULT_THEME)
        return () if section is None else (section,)

    def _appearance_dialog_values(self) -> dict[str, object]:
        """Gespeicherte Werte, normalisiert, mit dem Theme, das das Fenster gerade zeigt."""
        values = normalize_appearance_settings(self._appearance, default_theme=KORREKTOR_DEFAULT_THEME)
        values[THEME_KEY] = self.theme_key
        return values

    def _apply_appearance_live(self, values: Mapping[str, object]) -> None:
        """Wendet die Live-Felder des Dialogs sofort an (bw-gui ``on_live_apply``); speichert nichts selbst.

        Das Theme speichert ``apply_theme`` (wie beim Ansicht-Menü).
        """
        self.apply_appearance_settings(values)

    def _take_appearance_from_payload(self, payload: Mapping[str, object]) -> None:
        """Übernimmt die Darstellungs-Werte des Commits als Rohwerte und wendet sie an.

        Der Commit kommt auch von „Abbrechen“ nach einer Live-Änderung (bw-gui
        ``TOGGLE_CONTRACT.md``). Ohne Darstellungs-Felder im Payload (eingebettet fehlt
        der Abschnitt) bleibt alles Gespeicherte, statt auf Standards zu fallen. Wer
        „Fenstergröße merken“ abschaltet, verliert die gemerkte Größe.
        """
        taken = {key: payload[key] for key in APPEARANCE_KEYS if key in payload}
        if not taken:
            return
        self._appearance = {**self._appearance, **taken}
        if not self._remembers_window_geometry():
            self._appearance.pop(WINDOW_GEOMETRY_KEY, None)
        self.apply_appearance_settings(taken)

    def _remember_theme(self, theme_key: str) -> None:
        """Speichert ein gewähltes Theme als eigenes (nur allein: eingebettet gehört es dem Host)."""
        if self.is_embedded or self._appearance.get(THEME_KEY) == theme_key:
            return
        self._appearance = {**self._appearance, THEME_KEY: theme_key}
        self._persist_appearance()

    def _remembers_window_geometry(self) -> bool:
        """Aktueller Wert von „Fenstergröße merken“."""
        return bool(normalize_appearance_settings(self._appearance)[REMEMBER_WINDOW_GEOMETRY_KEY])

    def _start_window_geometry_memory(self) -> None:
        """Gemerkte Fenstergröße wiederherstellen und Änderungen verfolgen (allein; eingebettet nichts)."""
        self._window_geometry_memory = self.geometry_memory(
            load=lambda: self._appearance.get(WINDOW_GEOMETRY_KEY),
            save=self._save_window_geometry,
            enabled=self._remembers_window_geometry,
        )
        if self._window_geometry_memory is not None:
            self._window_geometry_memory.restore()
            self._window_geometry_memory.start_tracking()

    def _flush_window_geometry(self) -> None:
        """Beim Schließen: die aktuelle Fenstergröße sofort speichern (falls gemerkt)."""
        if self._window_geometry_memory is not None:
            self._window_geometry_memory.flush()

    def _save_window_geometry(self, geometry: str | None) -> None:
        """``save`` der Fenstergrößen-Erinnerung: Wert setzen oder (``None``) vergessen, dann speichern."""
        appearance = dict(self._appearance)
        if geometry is None:
            appearance.pop(WINDOW_GEOMETRY_KEY, None)
        else:
            appearance[WINDOW_GEOMETRY_KEY] = geometry
        self._appearance = appearance
        self._persist_appearance()

    def _persist_appearance(self) -> None:
        """Schreibt nur ``appearance`` zurück; alle anderen gespeicherten Werte bleiben (``replace`` auf ``load``)."""
        repository = self.deps.settings_repository
        try:
            repository.save(replace(repository.load(), appearance=dict(self._appearance)))
        except Exception:  # noqa: BLE001 - Darstellung speichern darf weder Theme-Wechsel noch Schließen stören
            LOG.exception("Darstellung konnte nicht gespeichert werden")
