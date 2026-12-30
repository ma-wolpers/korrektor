"""``korrektor.gui_module``: Korrektor builds as a module of a bw-gui ``ModuleHost`` (Schulpilot Stufe 1).

Synthetic data only: the program folder is a temp folder and the autouse fixture
``_isolated_appdata`` points ``APPDATA`` at another one, so neither the real settings
nor the real exam index are read. The host creates a second Tk root in this process;
``create_tk_root`` retries the known Tcl init race.
"""

from __future__ import annotations

from bw_gui.files import app_context
from bw_gui.hosting import ModuleHost
from bw_gui.runtime import pending_preloads
from bw_gui.runtime._module_slot import SLOT_BUILT
from bw_gui.testing.tk_root import create_tk_root, default_root
from bw_gui.testing.window_state import changed_window_wide_state, window_wide_state

from korrektor.gui_module import build_window


def test_korrektor_builds_into_a_module_host(tmp_path):
    host = create_tk_root(lambda: ModuleHost(start_maximized=False))
    # Korrektor creates some Tk images and variables without ``master``, so Tk takes the
    # process's default root. In Schulpilot the host is the only root; in this suite the
    # session window ``korrektor_window`` may exist first, so the host is made the default
    # root for this test (GRENZE: test-only, two roots in one process). ``default_root`` never
    # leaves the destroyed host behind as the default root for later tests.
    with default_root(host.tk_root):
        try:
            before = window_wide_state(host.tk_root)
            host.add_module("korrektor", "Korrektor", lambda: build_window(tmp_path / "program"))
            window = host.show("korrektor")
            # queued for idle time; checked before any event processing, which could already run it
            assert "korrektor.matplotlib" in pending_preloads(host.tk_root)
            host.tk_root.update()  # runs the window's initial load on the idle queue
            assert host.slots["korrektor"].state == SLOT_BUILT
            assert window.tk_root is host.tk_root  # no root of its own
            assert host.tk_root.title() == "Schulpilot – Korrektor"  # the host owns the title
            assert host.menu_bar.definitions == host.slots["korrektor"].menu_definitions
            assert app_context().app_id == "Korrektor"  # configured while built, follows the module
            assert window._controller is not None
            assert window._tooltip_theme_key == host.theme_key  # the host's theme, not Korrektor's own default
            sections = [section.key for section in window._build_settings_dialog_spec().sections]
            assert "display" not in sections  # the text font belongs to the whole window (invariant 5)
            # built without a catalog source (as the standalone start): no linking, re-reading or editing of a .kbw
            assert "Aus Blattwerk neu einlesen" not in [item.label for item in window._menu_items_exam()]
            assert window._edit_expectations_button.winfo_manager() == ""
            assert window.deps.catalog_source is None
            # invariant 11: ttk theme, shared styles, scaling, text font, handlers and icon stay the host's
            assert changed_window_wide_state(before, window_wide_state(host.tk_root)) == []
        finally:
            host.tk_root.destroy()
