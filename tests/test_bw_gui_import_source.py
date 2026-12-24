"""Schritt-0-Invariante: bw_gui stammt aus dem Geschwister-Checkout, nie aus einer verschachtelten Kopie.

Siehe bw-gui ``docs/QUICKSTART.md``. Ohne diese Prüfung könnten Entwicklung
und Tests unbemerkt gegen unterschiedliche bw-gui-Stände laufen. bw-gui ist
per ``-e ../bw-gui`` (``requirements.txt``) installiert; der Test sichert,
dass diese Installation wirklich auf den Nachbar-Checkout zeigt.
"""

from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_bw_gui_is_imported_from_sibling_checkout():
    """bw_gui muss aus ``<parent>/bw-gui/src`` kommen, nicht aus ``korrektor/bw-gui``."""
    from bw_gui.testing.import_source import assert_bw_gui_from_sibling

    assert_bw_gui_from_sibling(REPO_ROOT)
