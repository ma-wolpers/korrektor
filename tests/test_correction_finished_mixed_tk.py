""""Alle fertig" shows the mixed indicator while some, not all, people are finished (synthetic data)."""

from __future__ import annotations

from test_correction_segments_tk import correction  # noqa: F401  (fixture)
from tk_test_support import settle


def _assert_mixed(check, expected: bool) -> None:
    """Python flag and the ttk state ``alternate`` (what the image element reads) agree."""
    assert check.is_mixed() is expected
    assert ("alternate" in check.state()) is expected


def test_all_finished_switch_is_mixed_while_one_of_two_is_finished(correction, monkeypatch):
    window = correction
    monkeypatch.setattr(window, "_all_tasks_scored_for_current_area", lambda: True)
    check = window._correction_finished_all_check
    _assert_mixed(check, False)

    window._on_correction_finished_toggled(True)  # Anna finished: 1/2
    settle(window)
    assert window._correction_finished_all_hint_var.get() == "1/2 fertig"
    _assert_mixed(check, True)

    window._change_correction_student(1)  # Ben: still 1/2
    settle(window)
    _assert_mixed(check, True)

    window._refresh_correction_completion_controls()
    settle(window)
    _assert_mixed(check, True)
