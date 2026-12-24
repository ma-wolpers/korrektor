from __future__ import annotations

from pathlib import Path

from bw_gui.files import configure_app, query

from korrektor.adapters.bootstrap.wiring import AppDependencies, build_gui_dependencies
from korrektor.adapters.gui.main_window import MainWindow
from korrektor.adapters.gui.ui_intent_controller import UiIntentController
from korrektor.app_info import APP_INFO
from korrektor.infrastructure.export_service import EXPORT_KINDS


def run(program_root: Path) -> None:
    """Build and show Korrektor's main window (composition root).

    Args:
        program_root: Korrektor's program folder, handed in by the start script
            ``korrektor.py`` (bootstrap, exception class 2 of principle F); app code
            never derives it from its own ``__file__``. It anchors the portable
            data-folder lookup, the default exam index and the Blattwerk sibling.
    """
    base_dir = query.real_path(program_root)
    configure_app(APP_INFO.name, EXPORT_KINDS)  # file layer first; the window applies the export settings

    deps: AppDependencies = build_gui_dependencies(base_dir=base_dir)
    window = MainWindow(deps=deps)
    controller = UiIntentController(app=window, deps=deps)
    window.set_controller(controller)
    window.run()
