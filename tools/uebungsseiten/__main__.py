"""Startpunkt: ``python -m tools.uebungsseiten`` (Dateischicht einrichten, Fenster öffnen)."""

from __future__ import annotations

from bw_gui.files import configure_app

from korrektor.app_info import APP_INFO
from korrektor.infrastructure.export_service import EXPORT_KINDS
from tools.uebungsseiten.window import PracticePagesWindow


def main() -> None:
    """Configure bw-gui's file layer like Korrektor and run the window."""
    configure_app(APP_INFO.name, EXPORT_KINDS)
    PracticePagesWindow().run()


if __name__ == "__main__":
    main()
