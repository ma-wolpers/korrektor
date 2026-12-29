import os
from pathlib import Path

from korrektor.infrastructure.repositories.json_app_settings_repository import AppRuntimeSettings, JsonAppSettingsRepository


def test_load_uses_default_exam_index_dir_when_no_settings_file(tmp_path: Path) -> None:

    base_dir = tmp_path / "repo"
    base_dir.mkdir(parents=True)
    default_index = base_dir / ".korrektor_index"

    repository = JsonAppSettingsRepository(
        app_name="korrektor-test",
        base_dir=base_dir,
        default_exam_index_dir=default_index,
    )

    settings = repository.load()

    assert settings.exam_index_dir == default_index.resolve()
    assert settings.exam_index_dir.exists()
    assert settings.default_annotation_color == "#d62828"
    assert settings.default_annotation_pdf_font_size == 14.0


def test_save_and_reload_custom_exam_index_dir(tmp_path: Path) -> None:

    base_dir = tmp_path / "repo"
    base_dir.mkdir(parents=True)
    default_index = base_dir / ".korrektor_index"
    custom_index = tmp_path / "custom-index"

    repository = JsonAppSettingsRepository(
        app_name="korrektor-test",
        base_dir=base_dir,
        default_exam_index_dir=default_index,
    )

    repository.change(exam_index_dir=custom_index)
    settings = repository.load()

    assert settings.exam_index_dir == custom_index.resolve()
    assert settings.exam_index_dir.exists()
    assert settings.default_annotation_color == "#d62828"
    assert settings.default_annotation_pdf_font_size == 14.0


def test_changing_the_index_dir_keeps_annotation_defaults(tmp_path: Path) -> None:

    base_dir = tmp_path / "repo"
    base_dir.mkdir(parents=True)
    default_index = base_dir / ".korrektor_index"
    first_index = tmp_path / "index-a"
    second_index = tmp_path / "index-b"

    repository = JsonAppSettingsRepository(
        app_name="korrektor-test",
        base_dir=base_dir,
        default_exam_index_dir=default_index,
    )

    repository.save(
        AppRuntimeSettings(
            exam_index_dir=first_index,
            default_annotation_color="#ff4fa3",
            default_annotation_pdf_font_size=22.0,
        )
    )

    repository.change(exam_index_dir=second_index)
    settings = repository.load()

    assert settings.exam_index_dir == second_index.resolve()
    assert settings.default_annotation_color == "#ff4fa3"
    assert settings.default_annotation_pdf_font_size == 22.0


def test_every_test_runs_with_an_isolated_appdata(tmp_path: Path) -> None:
    """Guard for the conftest fixture: no test may read the real settings or register exams in the real Klausurliste."""
    assert Path(os.environ["APPDATA"]).is_relative_to(tmp_path)


def test_correction_panel_arrangement_round_trips_and_survives_other_saves(tmp_path: Path) -> None:
    """The panel values are kept by every partial save (index folder), and garbage loads as "never stored"."""
    base_dir = tmp_path / "repo"
    base_dir.mkdir(parents=True)
    repository = JsonAppSettingsRepository(app_name="korrektor-test", base_dir=base_dir, default_exam_index_dir=base_dir / ".idx")
    repository.save(AppRuntimeSettings(exam_index_dir=tmp_path / "index-a", default_annotation_color="#ff4fa3"))

    repository.change(correction_panel_layout="tabs", correction_panel_collapsed=("marks", "supersymbol"), correction_panel_tab="selection")
    repository.change(correction_bar_side="left", correction_bar_pinned="arrows", correction_bar_last_used={"arrows": "swap_h"})
    repository.change(exam_index_dir=tmp_path / "index-b")
    settings = repository.load()
    assert (settings.correction_panel_layout, settings.correction_panel_collapsed, settings.correction_panel_tab) == (
        "tabs", ("marks", "supersymbol"), "selection",
    )
    assert (settings.correction_bar_side, settings.correction_bar_pinned, settings.correction_bar_last_used) == ("left", "arrows", {"arrows": "swap_h"})
    assert settings.default_annotation_color == "#ff4fa3"

    fresh = JsonAppSettingsRepository(app_name="korrektor-test2", base_dir=base_dir, default_exam_index_dir=base_dir / ".idx")
    fresh.save(AppRuntimeSettings(exam_index_dir=tmp_path / "index-c"))
    loaded = fresh.load()
    assert (loaded.correction_panel_layout, loaded.correction_panel_collapsed, loaded.correction_panel_tab) == (None, None, None)
