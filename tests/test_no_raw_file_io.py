"""Prinzip F, stages A and B: app code reaches the file system only through ``bw_gui.files``.

Stage A bound since the bw-gui plan step 4.2 (Korrektor block), stage B (queries) since 4.3. ``korrektor/core`` never imports
``bw_gui`` (``core_import``); it reaches files through its ports. There are no
opt-outs: the program folder comes from the start script ``korrektor.py``
(bootstrap) into ``korrektor.app.run``, and the Blattwerk CLI runs through
``bw_gui.files.run_program``. Queries go through ``files.query`` (``exists``, ``real_path``,
``same_file``, ``file_entry`` ...); the core asks ``ExamRepository.exam_file_exists``.
"""

from __future__ import annotations

from pathlib import Path

from bw_gui.testing.filesystem_guard import BINDING, RULE, find_offenders, opt_outs

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_app_has_no_raw_file_access():
    assert find_offenders(REPO_ROOT / "korrektor", BINDING, core_dirs=("core",)) == {}, RULE


def test_there_are_no_opt_outs():
    assert opt_outs(REPO_ROOT / "korrektor") == {}
