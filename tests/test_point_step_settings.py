"""Smallest point step in Korrektor: raw value in the store, section "Bewertung", never silently the default.

Steps, default and reading come from ``stammbuch.point_step`` (user decision 2026-12-30).
"""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal

import pytest
from stammbuch.point_step import POINT_STEP_KEY

from korrektor.adapters.gui import main_window_point_step as point_step_module
from korrektor.adapters.gui.main_window_point_step import SECTION_KEY, MainWindowPointStepMixin
from korrektor.infrastructure.repositories.json_app_settings_repository import JsonAppSettingsRepository


def _repo(tmp_path) -> JsonAppSettingsRepository:
    base = tmp_path / "base"
    base.mkdir(exist_ok=True)
    return JsonAppSettingsRepository(app_name="Korrektor", base_dir=base, default_exam_index_dir=base / ".index")


def test_the_raw_value_defaults_to_not_set_and_round_trips(tmp_path):
    repo = _repo(tmp_path)
    assert repo.load().point_step is None
    repo.save(replace(repo.load(), point_step="0.25"))
    assert repo.load().point_step == "0.25"
    repo.save(replace(repo.load(), point_step=["0.5"]))  # type: ignore[arg-type]  # wrong type: not set
    assert repo.load().point_step is None


def test_never_chosen_means_one_half_and_a_commit_takes_the_step():
    window = MainWindowPointStepMixin()
    assert window.point_step() == Decimal("0.5")
    assert window._point_step_dialog_values() == {POINT_STEP_KEY: "0,5"}
    window._take_point_step_from_payload({POINT_STEP_KEY: "0,25"})
    assert (window._point_step_raw, window.point_step()) == ("0.25", Decimal("0.25"))


def test_an_unreadable_value_stays_and_reports_itself(monkeypatch):
    shown: list[str] = []
    monkeypatch.setattr(point_step_module.messagebox, "showerror", lambda title, text, **_: shown.append(text))
    window = MainWindowPointStepMixin()
    window._point_step_raw = "0,3"
    with pytest.raises(ValueError):
        window.point_step()
    assert window._point_step_dialog_values() == {POINT_STEP_KEY: "0,5"}  # shown only; stored on commit
    window._take_point_step_from_payload({POINT_STEP_KEY: "zwei"})
    assert window._point_step_raw == "0,3" and "bisherige Punkteschritt" in shown[-1]


def test_the_real_settings_dialog_offers_the_stammbuch_steps(korrektor_window):
    section = next(item for item in korrektor_window._build_settings_dialog_spec().sections if item.key == SECTION_KEY)
    (field,) = section.fields
    assert (section.label, field.key, field.enum_values, field.default) == ("Bewertung", POINT_STEP_KEY, ("0,1", "0,25", "0,5", "1"), "0,5")
