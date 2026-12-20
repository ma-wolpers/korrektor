from bw_libs.shared_gui_core import ensure_bw_gui_on_path

ensure_bw_gui_on_path()

# Tk-Testfenster geben den OS-Vordergrund sofort an das Fenster des Entwicklers
# zurück (keine "geklauten" Tastendrücke während eines Testlaufs); mit
# TK_FOCUS_TESTS=1 deaktiviert. Siehe bw-gui docs/KEYBINDING_CONTRACT.md.
from bw_gui.testing.background_windows import pytest_configure, pytest_unconfigure  # noqa: E402,F401
from bw_gui.testing.external_open import RecordingOpener, block_real_external_open  # noqa: E402,F401
from bw_gui.files import configure_app  # noqa: E402
from bw_gui.files.context import reset_app_context  # noqa: E402


import pytest  # noqa: E402

from app.infrastructure.export_service import EXPORT_KINDS  # noqa: E402

_DIALOG_METHODS = {
    "messagebox": ("showerror", "showwarning", "showinfo", "askyesno", "askyesnocancel", "askretrycancel"),
    "simpledialog": ("askstring",),
    "formdialog": ("askform",),
    "choicedialog": ("askchoice",),
    "filedialog": ("askdirectory", "askopenfilename", "askopenfilenames", "asksaveasfilename"),
}


@pytest.fixture(autouse=True)
def recorded_opener():
    """Every test: file layer as in the app (``configure_app``), the opener only records.

    Export settings are then bw-gui's defaults (open PDFs: on, locked target: report
    an error) unless a test or a built main window applies others; afterwards the
    context is reset. ``block_real_external_open`` (imported above) fails any test
    that would reach the real opener.
    """
    opener = RecordingOpener()
    configure_app("Korrektor", EXPORT_KINDS, external_opener=opener)
    yield opener
    reset_app_context()


@pytest.fixture(autouse=True)
def _isolated_appdata(tmp_path, monkeypatch):
    """Point ``APPDATA`` at a per-test temp folder so no test touches the real settings or Klausurliste.

    `JsonAppSettingsRepository` finds ``settings.json`` via
    `AppPaths.discover`, i.e. via ``%APPDATA%`` - not via the ``base_dir``
    a test passes to `build_gui_dependencies`. Without this, a test read the
    developer's real ``settings.json`` and, if that names a custom exam
    index folder, registered its temp exam in the real ``known_exams.json``
    (a dead "Ordner nicht gefunden" entry once pytest cleaned up). Tests that
    need several distinct app-data folders (e.g. two simulated PCs) still
    override ``APPDATA`` themselves; their ``monkeypatch.setenv`` wins. Only
    effective on Windows (elsewhere `AppPaths` uses ``Path.home()``); CI runs
    no pytest.
    """
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))


@pytest.fixture(autouse=True)
def _no_unpatched_dialogs(monkeypatch):
    """Safety net: a modal dialog a test did not replace fails the test instead of blocking the run.

    Every dialog of `app.adapters.gui.dialog_services` raises an
    `AssertionError` naming the dialog and its title. Tests that expect a
    dialog patch it themselves (module/test fixtures run after this
    conftest fixture, so their ``monkeypatch.setattr`` wins).
    """
    from app.adapters.gui import dialog_services

    def _refuse(kind):
        def refuse(*args, **kwargs):
            title = args[0] if args else kwargs.get("title", "")
            raise AssertionError(f"Unerwarteter Dialog im Test: {kind}({title!r}) - bitte im Test ersetzen")
        return refuse

    for service_name, methods in _DIALOG_METHODS.items():
        service = getattr(dialog_services, service_name)
        for method in methods:
            monkeypatch.setattr(service, method, _refuse(f"{service_name}.{method}"))


@pytest.fixture(scope="session")
def korrektor_window(tmp_path_factory):
    """One real `MainWindow` for all real-Tk tests of a run (synthetic data only).

    ``APPDATA`` points to a temp folder while the dependencies are built, so
    the real settings and the real exam index are never read; the built
    repositories keep those temp paths afterwards. Session scope on purpose:
    creating/destroying several Tk interpreters in one process is flaky on
    Windows (see bw-gui ``tests/conftest.py``).
    """
    base = tmp_path_factory.mktemp("korrektor_window")
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("APPDATA", str(base / "appdata"))
        from app.adapters.bootstrap.wiring import build_gui_dependencies
        from app.adapters.gui.main_window import MainWindow
        from app.adapters.gui.ui_intent_controller import UiIntentController

        deps = build_gui_dependencies(base_dir=base / "base")
        main_window = MainWindow(deps=deps)
    assert str(deps.exam_repository.index_root).startswith(str(base))
    main_window.set_controller(UiIntentController(app=main_window, deps=deps))
    # The background PDF writer would write into test folders whenever 3 s pass between two steps;
    # its tests drive `_pdf_sync_step` directly with their own clock.
    main_window._pdf_sync_auto = False
    main_window.update()
    yield main_window
    main_window.destroy()
