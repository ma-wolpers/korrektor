"""Export settings in Korrektor: raw values in the store, section "Export", snapshot, offered check.

Keys, values and defaults come from bw-gui (decision 48); Korrektor stores raw values only.
"""

from __future__ import annotations

from dataclasses import replace

from bw_gui.dialogs.export_settings import LOCKED_TARGET_POLICY_KEY, OPEN_AFTER_EXPORT_KEY
from bw_gui.files import current_export_settings
from bw_gui.testing.export_settings_check import check_export_settings_offered

from korrektor.adapters.gui.main_window_export_settings import MainWindowExportSettingsMixin
from korrektor.infrastructure.export_service import EXPORT_KINDS
from korrektor.infrastructure.repositories.json_app_settings_repository import JsonAppSettingsRepository


def _repo(tmp_path) -> JsonAppSettingsRepository:
    base = tmp_path / "base"
    base.mkdir(exist_ok=True)
    return JsonAppSettingsRepository(app_name="Korrektor", base_dir=base, default_exam_index_dir=base / ".index")


def test_raw_values_default_to_not_set_and_round_trip(tmp_path):
    repo = _repo(tmp_path)
    assert (repo.load().export_open_after, repo.load().export_locked_target_policy) == (None, None)
    repo.save(replace(repo.load(), export_open_after=False, export_locked_target_policy="alternate_name"))
    loaded = repo.load()
    assert (loaded.export_open_after, loaded.export_locked_target_policy) == (False, "alternate_name")


def test_wrong_types_become_not_set(tmp_path):
    repo = _repo(tmp_path)
    repo.save(replace(repo.load(), export_open_after="ja", export_locked_target_policy=3))  # type: ignore[arg-type]
    loaded = repo.load()
    assert (loaded.export_open_after, loaded.export_locked_target_policy) == (None, None)


def test_dialog_values_and_commit_apply_the_snapshot():
    """Not set -> bw-gui defaults in the dialog; the commit stores normalized values and swaps the snapshot."""
    window = MainWindowExportSettingsMixin()
    assert window._export_settings_dialog_values() == {OPEN_AFTER_EXPORT_KEY: True, LOCKED_TARGET_POLICY_KEY: "error"}

    window._take_export_settings_from_payload({OPEN_AFTER_EXPORT_KEY: False, LOCKED_TARGET_POLICY_KEY: "unbekannt"})
    assert (window._export_open_after, window._export_locked_target_policy) == (False, "error")
    snapshot = current_export_settings()
    assert (snapshot.open_after_export, snapshot.locked_target_policy) == (False, "error")


def test_real_settings_dialog_offers_both_export_fields(korrektor_window):
    assert check_export_settings_offered(korrektor_window._build_settings_dialog_spec(), EXPORT_KINDS) == []
