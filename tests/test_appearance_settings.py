"""Darstellung in Korrektor: Rohwerte im Repository, bw-guis Abschnitt, Theme speichern, Fenstergröße.

Felder, Standards und Grenzen kommen aus bw-gui (``bw_gui.dialogs.appearance_settings``);
``AppRuntimeSettings.appearance`` speichert nur Rohwerte.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from bw_gui.dialogs import (
    APPEARANCE_KEYS,
    REMEMBER_WINDOW_GEOMETRY_KEY,
    TEXT_FONT_FAMILY_KEY,
    TEXT_FONT_SIZE_KEY,
    THEME_KEY,
    appearance_settings_section,
)

from korrektor.adapters.gui.main_window_appearance import (
    KORREKTOR_DEFAULT_THEME,
    WINDOW_GEOMETRY_KEY,
    MainWindowAppearanceMixin,
)
from korrektor.infrastructure.repositories.json_app_settings_repository import (
    AppRuntimeSettings,
    JsonAppSettingsRepository,
)


def _repository(tmp_path: Path) -> JsonAppSettingsRepository:
    base_dir = tmp_path / "repo"
    base_dir.mkdir(parents=True, exist_ok=True)
    return JsonAppSettingsRepository(
        app_name="korrektor-test", base_dir=base_dir, default_exam_index_dir=base_dir / ".korrektor_index"
    )


class _Window(MainWindowAppearanceMixin):
    """The mixin on a stand-in window: ``is_embedded``, a theme, a recording apply, a real repository."""

    def __init__(self, repository: JsonAppSettingsRepository, *, embedded: bool = False) -> None:
        self.is_embedded = embedded
        self.theme_key = "charcoal"
        self.applied: list[dict] = []
        self.deps = SimpleNamespace(settings_repository=repository)
        self._appearance = dict(repository.load().appearance)

    def apply_appearance_settings(self, raw):
        self.applied.append(dict(raw))


def test_appearance_defaults_to_empty_and_roundtrips(tmp_path: Path) -> None:
    repository = _repository(tmp_path)
    assert repository.load().appearance == {}
    appearance = {THEME_KEY: "charcoal", "ui_scale_percent": 110}
    repository.save(AppRuntimeSettings(exam_index_dir=tmp_path / "a", appearance=appearance))
    repository.change(exam_index_dir=tmp_path / "b")
    assert repository.load().appearance == {THEME_KEY: "charcoal", "ui_scale_percent": 110}


def test_old_top_level_text_font_is_taken_over_once(tmp_path: Path) -> None:
    repository = _repository(tmp_path)
    repository.save(AppRuntimeSettings(exam_index_dir=tmp_path / "a"))
    payload = json.loads(repository._settings_file.read_text(encoding="utf-8"))
    payload.pop("appearance")
    payload.update({"text_font_family": "Arial", "text_font_size": 12})
    repository._settings_file.write_text(json.dumps(payload), encoding="utf-8")
    assert repository.load().appearance == {TEXT_FONT_FAMILY_KEY: "Arial", TEXT_FONT_SIZE_KEY: 12}
    repository.save(repository.load())
    stored = json.loads(repository._settings_file.read_text(encoding="utf-8"))
    assert "text_font_family" not in stored and stored["appearance"][TEXT_FONT_FAMILY_KEY] == "Arial"


def test_nested_or_odd_values_are_dropped(tmp_path: Path) -> None:
    repository = _repository(tmp_path)
    repository.save(AppRuntimeSettings(exam_index_dir=tmp_path / "a"))
    payload = json.loads(repository._settings_file.read_text(encoding="utf-8"))
    payload["appearance"] = {THEME_KEY: "charcoal", "nested": {"x": 1}, "list": [1]}
    repository._settings_file.write_text(json.dumps(payload), encoding="utf-8")
    assert repository.load().appearance == {THEME_KEY: "charcoal"}


def test_section_is_bw_gui_s_with_the_korrektor_default_and_absent_embedded(tmp_path: Path) -> None:
    (section,) = _Window(_repository(tmp_path))._appearance_sections()
    assert section == appearance_settings_section(embedded=False, default_theme=KORREKTOR_DEFAULT_THEME)
    assert _Window(_repository(tmp_path), embedded=True)._appearance_sections() == ()


def test_stored_theme_and_dialog_values(tmp_path: Path) -> None:
    window = _Window(_repository(tmp_path))
    assert window._stored_theme_key() == KORREKTOR_DEFAULT_THEME
    values = window._appearance_dialog_values()
    assert set(values) == APPEARANCE_KEYS and values[THEME_KEY] == "charcoal"  # the window's current theme


def test_theme_choice_is_stored_standalone_only(tmp_path: Path) -> None:
    repository = _repository(tmp_path)
    _Window(repository)._remember_theme("forest_moss")
    assert repository.load().appearance[THEME_KEY] == "forest_moss"
    _Window(repository, embedded=True)._remember_theme("charcoal")  # the host's theme is not Korrektor's
    assert repository.load().appearance[THEME_KEY] == "forest_moss"


def test_commit_takes_only_appearance_keys_and_switching_off_forgets_geometry(tmp_path: Path) -> None:
    window = _Window(_repository(tmp_path))
    window._appearance = {WINDOW_GEOMETRY_KEY: "800x600+10+10", REMEMBER_WINDOW_GEOMETRY_KEY: True}
    window._take_appearance_from_payload({REMEMBER_WINDOW_GEOMETRY_KEY: False, "assignment_mode": "quick"})
    assert WINDOW_GEOMETRY_KEY not in window._appearance
    assert window.applied == [{REMEMBER_WINDOW_GEOMETRY_KEY: False}]


@pytest.mark.parametrize("embedded", [False, True])
def test_a_payload_without_appearance_fields_keeps_everything(tmp_path: Path, embedded) -> None:
    window = _Window(_repository(tmp_path), embedded=embedded)
    window._appearance = {TEXT_FONT_FAMILY_KEY: "Arial"}
    window._take_appearance_from_payload({"other": 1})  # embedded the dialog has no appearance section
    assert window._appearance == {TEXT_FONT_FAMILY_KEY: "Arial"} and window.applied == []


def test_window_geometry_is_saved_and_forgotten(tmp_path: Path) -> None:
    repository = _repository(tmp_path)
    window = _Window(repository)
    window._save_window_geometry("900x700+5+5")
    assert repository.load().appearance[WINDOW_GEOMETRY_KEY] == "900x700+5+5"
    window._save_window_geometry(None)
    assert WINDOW_GEOMETRY_KEY not in repository.load().appearance
