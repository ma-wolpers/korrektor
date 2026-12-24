"""Prinzip F, stage A: app code reaches the file system only through ``bw_gui.files``.

Bound since the bw-gui plan step 4.2 (Korrektor block). ``korrektor/core`` never imports
``bw_gui`` (``core_import``); it reaches files through its ports. There are no
opt-outs: the program folder comes from the start script ``korrektor.py``
(bootstrap) into ``korrektor.app.run``, and the Blattwerk CLI runs through
``bw_gui.files.run_program``. Queries (``is_file``, ``stat`` ...) follow in stage B (4.3).
"""

from __future__ import annotations

from pathlib import Path

from bw_gui.testing.filesystem_guard import RULE, STAGE_A, find_offenders, opt_outs

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_app_has_no_raw_file_access_stage_a():
    assert find_offenders(REPO_ROOT / "korrektor", STAGE_A, core_dirs=("core",)) == {}, RULE


def test_there_are_no_opt_outs():
    assert opt_outs(REPO_ROOT / "korrektor") == {}
