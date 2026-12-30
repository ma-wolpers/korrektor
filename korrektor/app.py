from __future__ import annotations

from pathlib import Path

from bw_gui.runtime import configure_process_identity

from korrektor.app_info import APP_INFO
from korrektor.gui_module import build_window


def run(program_root: Path) -> None:
    """Build and show Korrektor's main window standalone (taskbar identity, composition root, event loop).

    The window itself is built by ``korrektor.gui_module.build_window``, the one
    composition root that Schulpilot uses as well; this function only adds the
    event loop.

    Args:
        program_root: Korrektor's program folder, handed in by the start script
            ``korrektor.py`` (bootstrap, exception class 2 of principle F); app code
            never derives it from its own ``__file__``. It anchors the portable
            data-folder lookup, the default exam index and the Blattwerk sibling.
    """
    configure_process_identity(APP_INFO.app_user_model_id)  # process-wide: standalone only (bw-gui invariant 4)
    build_window(program_root).run()
