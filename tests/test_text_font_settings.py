"""Textfeld-Schrift in Korrektor: Rohwerte im Repository, Einstellung „Anzeige“, Anwendung.

Auswahl, Standard und Grenzen kommen aus bw-gui; ``AppRuntimeSettings`` speichert nur Rohwerte.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from bw_gui.dialogs import TEXT_FONT_FAMILY_KEY, TEXT_FONT_SIZE_KEY, text_font_settings_fields
from bw_gui.theming import DEFAULT_TEXT_FONT_FAMILY, DEFAULT_TEXT_FONT_SIZE, MAX_TEXT_FONT_SIZE

from korrektor.adapters.gui.main_window_text_font import MainWindowTextFontMixin
from korrektor.infrastructure.repositories.json_app_settings_repository import AppRuntimeSettings, JsonAppSettingsRepository


class _Window(MainWindowTextFontMixin):
    """The mixin on a stand-in window: ``is_embedded`` and a recording ``apply_text_font_settings``."""

    def __init__(self, *, embedded: bool = False) -> None:
        self.is_embedded = embedded
        self.applied: list[dict] = []

    def apply_text_font_settings(self, raw):
        self.applied.append(dict(raw))


def _repository(tmp_path: Path) -> JsonAppSettingsRepository:
    base_dir = tmp_path / "repo"
    base_dir.mkdir(parents=True, exist_ok=True)
    return JsonAppSettingsRepository(
        app_name="korrektor-test", base_dir=base_dir, default_exam_index_dir=base_dir / ".korrektor_index"
    )


def test_font_defaults_to_not_set(tmp_path: Path) -> None:
    settings = _repository(tmp_path).load()
    assert (settings.text_font_family, settings.text_font_size) == (None, None)


def test_font_roundtrip_and_save_exam_index_dir_keeps_it(tmp_path: Path) -> None:
    repository = _repository(tmp_path)
    repository.save(AppRuntimeSettings(exam_index_dir=tmp_path / "a", text_font_family="Arial", text_font_size=12))
    repository.save_exam_index_dir(tmp_path / "b")
    settings = repository.load()
    assert settings.exam_index_dir == (tmp_path / "b").resolve()
    assert (settings.text_font_family, settings.text_font_size) == ("Arial", 12)


def test_wrong_types_in_the_file_become_not_set(tmp_path: Path) -> None:
    repository = _repository(tmp_path)
    repository.save(AppRuntimeSettings(exam_index_dir=tmp_path / "a"))
    settings_file = repository._settings_file
    payload = json.loads(settings_file.read_text(encoding="utf-8"))
    payload.update({"text_font_family": 3, "text_font_size": True})
    settings_file.write_text(json.dumps(payload), encoding="utf-8")
    settings = repository.load()
    assert (settings.text_font_family, settings.text_font_size) == (None, None)


def test_display_section_uses_the_bw_gui_fields() -> None:
    (section,) = _Window()._text_font_settings_sections()
    assert (section.key, section.label, section.fields) == ("display", "Anzeige", text_font_settings_fields())


def test_embedded_there_is_no_display_section() -> None:
    assert _Window(embedded=True)._text_font_settings_sections() == ()  # the font belongs to the whole window


def test_dialog_values_are_normalized() -> None:
    window = _Window()
    assert window._text_font_dialog_values() == {
        TEXT_FONT_FAMILY_KEY: DEFAULT_TEXT_FONT_FAMILY,
        TEXT_FONT_SIZE_KEY: DEFAULT_TEXT_FONT_SIZE,
    }
    window._text_font_family, window._text_font_size = "Wingdings", 99
    assert window._text_font_dialog_values()[TEXT_FONT_SIZE_KEY] == MAX_TEXT_FONT_SIZE


def test_commit_payload_sets_runtime_values_and_applies() -> None:
    window = _Window()
    window._take_text_font_from_payload({TEXT_FONT_FAMILY_KEY: "segoe ui", TEXT_FONT_SIZE_KEY: 13, "other": 1})
    assert (window._text_font_family, window._text_font_size) == ("Segoe UI", 13)
    assert window.applied == [{TEXT_FONT_FAMILY_KEY: "Segoe UI", TEXT_FONT_SIZE_KEY: 13}]


@pytest.mark.parametrize("embedded", [False, True])
def test_a_payload_without_font_fields_keeps_the_stored_font(embedded) -> None:
    window = _Window(embedded=embedded)
    window._text_font_family, window._text_font_size = "Arial", 12
    window._take_text_font_from_payload({"other": 1})  # embedded the dialog has no font fields
    assert (window._text_font_family, window._text_font_size) == ("Arial", 12)
    assert window.applied == []
