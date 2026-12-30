"""GUI entry of Korrektor for a module window (Schulpilot; bw-gui ``docs/MODULE_HOST_CONTRACT.md``).

Schulpilot shows several apps in one window (``bw_gui.hosting.ModuleHost``) and imports
exactly two things from Korrektor: ``korrektor.api`` (Tk-free domain data) and this
module. ``build_window`` is the one composition root of Korrektor's window: the
standalone start (``korrektor.app.run``) calls it and then runs the event loop; the hub
calls it as the factory of its Korrektor module, inside the host's "slot being built",
so the same ``MainWindow`` builds into the host window instead of a root of its own.

Contract:

* ``build_window`` does everything the composition root does except the event loop:
  it configures bw-gui's file layer for Korrektor (inside a host that context follows
  the active module, contract invariant 4), builds the dependencies, the main window
  and its controller.
* It sets up nothing process-wide (logging, ``faulthandler``, ``atexit``): that is the
  entry script's or the host's job (invariant 4).
* ``program_root`` is Korrektor's program folder, handed in by an entry script (the
  start script ``korrektor.py`` or the hub's), never derived here (Prinzip F: only the
  bootstrap may anchor on ``__file__``). It locates the portable data folder and the
  default exam index, so the hub and the standalone start see the same data.
* ``catalog_source`` is the host's adapter for `core/ports/catalog_source.CatalogSource`
  (Schulpilot's bridge Blattwerk → Korrektor; its contract is in that module). The
  standalone start passes none: then linking, re-reading and editing a Blattwerk exam
  are hidden, stored catalogs keep working.
"""

from __future__ import annotations

from pathlib import Path

from bw_gui.files import configure_app, query

from korrektor.adapters.bootstrap.wiring import AppDependencies, build_gui_dependencies
from korrektor.adapters.gui.main_window import MainWindow
from korrektor.adapters.gui.ui_intent_controller import UiIntentController
from korrektor.app_info import APP_INFO
from korrektor.core.ports.catalog_source import CatalogSource
from korrektor.infrastructure.export_service import EXPORT_KINDS

__all__ = ["build_window"]


def build_window(program_root: Path, *, catalog_source: CatalogSource | None = None) -> MainWindow:
    """Build Korrektor's main window with its controller; the caller runs (or hosts) it.

    Args:
        program_root: Korrektor's program folder (see the module docstring).
        catalog_source: The host's source of grading catalogs, ``None`` on its own.

    Returns:
        The wired ``MainWindow``. Standalone, call ``run()`` on it; inside a
        ``ModuleHost`` the host shows it and runs the loop.
    """
    base_dir = query.real_path(program_root)
    configure_app(APP_INFO.name, EXPORT_KINDS)  # file layer first; the window applies the export settings
    deps: AppDependencies = build_gui_dependencies(base_dir=base_dir, catalog_source=catalog_source)
    window = MainWindow(deps=deps)
    window.set_controller(UiIntentController(app=window, deps=deps))
    return window
