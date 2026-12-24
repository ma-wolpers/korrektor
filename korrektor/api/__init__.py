"""Public, Tk-free entry point of Korrektor for other programs (Schulpilot).

Schulpilot (the hub that shows several apps in one window) imports exactly two
things from Korrektor: this package (domain data, no Tk) and, from Schulpilot
Stufe 1 on, ``korrektor.gui_module`` (the GUI entry for the module window; its
shape follows bw-gui's ModuleHost contract, which is written before that code).
Everything else in ``korrektor`` is internal and may change without notice.

Rules, enforced by ``tests/test_public_api.py``:

* importing ``korrektor.api`` never loads ``tkinter``;
* nothing in Korrektor imports ``schulpilot``: the hub depends on the apps,
  never the other way round, so Korrektor keeps running on its own;
* a name is added here only when a Schulpilot bridge needs it (Stufe 2: the
  grading catalog), each with a docstring stating its contract.
"""

from __future__ import annotations

from korrektor.app_info import APP_INFO, AppInfo

__all__ = ["APP_INFO", "AppInfo"]
