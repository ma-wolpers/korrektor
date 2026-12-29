from __future__ import annotations

from typing import TYPE_CHECKING

from korrektor.adapters.gui.key_help import CORRECTION, EVERYWHERE, SCAN_WORKSHOP, ZUSCHNITT, KeyHelp
from korrektor.adapters.gui.local_keys import ACCEPT
from korrektor.adapters.gui.ui_intents import UiIntent
from bw_gui.contracts.key_spec import KeySpec
from bw_gui.contracts.keybinding import UI_MODE_DIALOG, UI_MODE_EDITOR, UI_MODE_GLOBAL, UI_MODE_PREVIEW

if TYPE_CHECKING:
    from korrektor.adapters.gui.ui_intent_controller import UiIntentController

_k = KeySpec.parse
_ALL = (UI_MODE_GLOBAL, UI_MODE_PREVIEW, UI_MODE_DIALOG)
_ALL_EDITOR = (UI_MODE_GLOBAL, UI_MODE_PREVIEW, UI_MODE_DIALOG, UI_MODE_EDITOR)
_DETAIL = (UI_MODE_PREVIEW, UI_MODE_EDITOR)


class MainWindowShortcutTableMixin:
    """The declarative table of main-window shortcuts (moved out of `main_window_shortcuts.py`, file-size rule).

    `main_window_shortcuts.py` keeps the runtime mechanics (binder, gating sources,
    LaufKern tracking); this mixin only declares which key triggers which intent in
    which modes. Keys are ``KeySpec``s in canonical notation (``KeySpec.parse``).

    Modifiers are exact (bw-gui keyboard contract): the former ``bind_all``
    sequences also fired with extra held modifiers (Tk's minimum-set matching, e.g.
    Alt+← ran ``<Left>``); now only the declared combination fires. Named keys
    tolerate Shift where no own Shift variant exists (Escape, ↑/↓, Ctrl+Space,
    Delete), as Shift+Escape etc. did before. Letters follow Shift, never CapsLock
    (``<Control-Shift-d>`` used to fire only with CapsLock on); the keypad
    ``+``/``-`` are the same characters as the main keys.
    """

    def set_controller(self, controller: "UiIntentController") -> None:
        """Attach the controller and register every main-window shortcut (key -> intent, allowed UI modes)."""
        self._controller = controller
        controller.use_undo_scope(self._scan_undo_scope)
        self._init_shortcut_binder()
        b = self._bind_runtime_shortcut
        b(_k("Ctrl+N"), lambda _e: self._controller.create_exam(), binding_id="global.new_exam",
          explains=KeyHelp(EVERYWHERE, "Neue Klausur"),
          intent=UiIntent.GLOBAL_CREATE_EXAM, modes=(UI_MODE_GLOBAL, UI_MODE_DIALOG), allow_when_text_input=True)
        b(_k("Escape (tolerate: Shift)"), self._on_escape, binding_id="global.escape",
          explains=KeyHelp(EVERYWHERE, "Einen Schritt zurück: Fenster, Eingabe, Auswahl, Ansicht"),
          intent=UiIntent.GLOBAL_ESCAPE, modes=_ALL, allow_when_text_input=True)
        b(_k("Left"), self._on_left_key, binding_id="detail.left",
          explains=(KeyHelp(SCAN_WORKSHOP, "Vorherige, nächste Person", "person"), KeyHelp(ZUSCHNITT, "Vorherige, nächste Abgabe", "person"), KeyHelp(CORRECTION, "Vorherige, nächste Person", "person")),
          intent=UiIntent.DETAIL_NAVIGATE_LEFT, modes=_DETAIL, allow_when_text_input=True)
        b(_k("Right"), self._on_right_key, binding_id="detail.right",
          explains=(KeyHelp(SCAN_WORKSHOP, group="person"), KeyHelp(ZUSCHNITT, group="person"), KeyHelp(CORRECTION, group="person")),
          intent=UiIntent.DETAIL_NAVIGATE_RIGHT, modes=_DETAIL, allow_when_text_input=True)
        b(_k("Up (tolerate: Shift)"), self._on_up_key, binding_id="detail.up",
          explains=(KeyHelp(SCAN_WORKSHOP, "Vorherige, nächste Seite", "page"), KeyHelp(ZUSCHNITT, "Vorherige, nächste Seite", "page"), KeyHelp(CORRECTION, "Vorherige, nächste Aufgabe, in Schritt 2 Seite", "task")),
          intent=UiIntent.DETAIL_NAVIGATE_UP, modes=_DETAIL, allow_when_text_input=True)
        b(_k("Down (tolerate: Shift)"), self._on_down_key, binding_id="detail.down",
          explains=(KeyHelp(SCAN_WORKSHOP, group="page"), KeyHelp(ZUSCHNITT, group="page"), KeyHelp(CORRECTION, group="task")),
          intent=UiIntent.DETAIL_NAVIGATE_DOWN, modes=_DETAIL, allow_when_text_input=True)
        b(_k("Ctrl+Up"), self._on_ctrl_up_key, binding_id="detail.ctrl_up",
          explains=(KeyHelp(SCAN_WORKSHOP, "Seite nach vorn, nach hinten schieben", "move"), KeyHelp(CORRECTION, "Vorherige, nächste Hauptaufgabe", "main_task")),
          intent=UiIntent.DETAIL_NAVIGATE_CTRL_UP, modes=_DETAIL, allow_when_text_input=True)
        b(_k("Ctrl+Down"), self._on_ctrl_down_key, binding_id="detail.ctrl_down",
          explains=(KeyHelp(SCAN_WORKSHOP, group="move"), KeyHelp(CORRECTION, group="main_task")),
          intent=UiIntent.DETAIL_NAVIGATE_CTRL_DOWN, modes=_DETAIL, allow_when_text_input=True)
        # Symbol letters, digits -> points field, Space ("Fertig") and Ctrl+Space ("alle fertig"):
        # never in the note on the task (see `main_window_correction_keys.py`).
        self._register_correction_hotkeys(b)
        b(_k("Ctrl+E"), self._on_ctrl_e_key, binding_id="global.export",
          explains=KeyHelp(EVERYWHERE, "Punkte exportieren"),
          intent=UiIntent.GLOBAL_EXPORT, modes=_ALL_EDITOR, allow_when_text_input=True)
        b([_k("Ctrl++"), _k("Ctrl+=")], self._on_ctrl_plus_key, binding_id="correction.zoom_in",
          explains=KeyHelp(EVERYWHERE, "Zoom: größer, kleiner, 100 %", "zoom"),
          intent=UiIntent.CORRECTION_ZOOM_IN, modes=_DETAIL, allow_when_text_input=True)
        b(_k("Ctrl+-"), self._on_ctrl_minus_key, binding_id="correction.zoom_out",
          explains=KeyHelp(EVERYWHERE, group="zoom"),
          intent=UiIntent.CORRECTION_ZOOM_OUT, modes=_DETAIL, allow_when_text_input=True)
        b(_k("Ctrl+0"), self._on_ctrl_zero_key, binding_id="correction.zoom_reset",
          explains=KeyHelp(EVERYWHERE, group="zoom"),
          intent=UiIntent.CORRECTION_ZOOM_RESET, modes=_DETAIL, allow_when_text_input=True)
        b(_k("Ctrl+C"), self._on_ctrl_c_key, binding_id="correction.copy_annotation",
          explains=KeyHelp(CORRECTION, "Markierung kopieren"),
          intent=UiIntent.CORRECTION_COPY_ANNOTATION, modes=_DETAIL)
        b(_k("Ctrl+X"), self._on_ctrl_x_key, binding_id="correction.cut_annotation",
          explains=KeyHelp(CORRECTION, "Markierung ausschneiden"),
          intent=UiIntent.CORRECTION_CUT_ANNOTATION, modes=_DETAIL)
        b(_k("Ctrl+V"), self._on_ctrl_v_key, binding_id="correction.paste_annotation",
          explains=KeyHelp(CORRECTION, "Markierung einfügen"),
          intent=UiIntent.CORRECTION_PASTE_ANNOTATION, modes=_DETAIL)
        b(_k("Ctrl+D"), self._on_ctrl_d_key, binding_id="correction.duplicate_annotation",
          explains=KeyHelp(CORRECTION, "Markierung duplizieren"),
          intent=UiIntent.CORRECTION_DUPLICATE_ANNOTATION, modes=_DETAIL)
        b(_k("Ctrl+Shift+D"), lambda _e: self._open_shortcut_runtime_debug_dialog(), binding_id="debug.runtime_overlay",
          explains=KeyHelp(EVERYWHERE, "Tasten-Diagnose"),
          intent=UiIntent.DEBUG_RUNTIME_OVERLAY, modes=_ALL, allow_when_text_input=True)
        b(_k("Ctrl+Shift+O"), lambda _e: self._toggle_runtime_offline(), binding_id="debug.runtime_offline",
          explains=KeyHelp(EVERYWHERE, "Offline simulieren"),
          intent=UiIntent.DEBUG_RUNTIME_OFFLINE, modes=_ALL, allow_when_text_input=True)
        # `_history_key_applies`: a focused text field's own native undo (e.g.
        # WrappedTextField's Text(undo=True)) must win over the app's undo, so correcting a
        # typo never silently undoes an unrelated app action; the keystroke then stays the
        # widget's. Exception: the Scan-Werkstatt and Zuschnitt fields, which have no undo of their own.
        b(_k("Ctrl+Z"), lambda _e: self._run_history_step(self._controller.undo), binding_id="global.undo",
          explains=KeyHelp(EVERYWHERE, "Rückgängig"),
          intent=UiIntent.GLOBAL_UNDO, modes=_ALL_EDITOR, allow_when_text_input=True, applies_when=self._history_key_applies)
        b(_k("Ctrl+Y"), lambda _e: self._run_history_step(self._controller.redo), binding_id="global.redo",
          explains=KeyHelp(EVERYWHERE, "Wiederholen"),
          intent=UiIntent.GLOBAL_REDO, modes=_ALL_EDITOR, allow_when_text_input=True, applies_when=self._history_key_applies)
        # Strg+←/→ = drehen in the Scan-Werkstatt; in Zuschnitt Schritt 2 the next Abgabe
        # with exactly this page (see `_on_ctrl_arrow_key`).
        b(_k("Ctrl+Left"), lambda _e: self._on_ctrl_arrow_key(-1), binding_id="scan.rotate_ccw",
          explains=(KeyHelp(SCAN_WORKSHOP, "Seite drehen, fein", "turn"), KeyHelp(ZUSCHNITT, "Vorherige, nächste Abgabe mit genau dieser Seite", "exact")),
          intent=UiIntent.SCAN_ROTATE_CCW, modes=(UI_MODE_PREVIEW,))
        b(_k("Ctrl+Right"), lambda _e: self._on_ctrl_arrow_key(1), binding_id="scan.rotate_cw",
          explains=(KeyHelp(SCAN_WORKSHOP, group="turn"), KeyHelp(ZUSCHNITT, group="exact")),
          intent=UiIntent.SCAN_ROTATE_CW, modes=(UI_MODE_PREVIEW,))
        # Shift+←/→ = 90° in the Scan-Werkstatt; in every other view they keep the
        # plain ←/→ behaviour (same modes as Left/Right, see `_on_shift_arrow_key`).
        b(_k("Shift+Left"), lambda event: self._on_shift_arrow_key(-1, event), binding_id="scan.rotate_90_ccw",
          explains=KeyHelp(SCAN_WORKSHOP, "Seite drehen, um 90°", "quarter"),
          intent=UiIntent.SCAN_ROTATE_90_CCW, modes=_DETAIL, allow_when_text_input=True)
        b(_k("Shift+Right"), lambda event: self._on_shift_arrow_key(1, event), binding_id="scan.rotate_90_cw",
          explains=KeyHelp(SCAN_WORKSHOP, group="quarter"),
          intent=UiIntent.SCAN_ROTATE_90_CW, modes=_DETAIL, allow_when_text_input=True)
        for notation, steps, binding_id, intent in (
            ("Ctrl+Shift+Left", (-1, 0), "scan.shift_left", UiIntent.SCAN_SHIFT_LEFT),
            ("Ctrl+Shift+Right", (1, 0), "scan.shift_right", UiIntent.SCAN_SHIFT_RIGHT),
            ("Ctrl+Shift+Up", (0, -1), "scan.shift_up", UiIntent.SCAN_SHIFT_UP),
            ("Ctrl+Shift+Down", (0, 1), "scan.shift_down", UiIntent.SCAN_SHIFT_DOWN),
        ):
            b(_k(notation), lambda _e, steps=steps: self._scan_shift_key(*steps), binding_id=binding_id,
              intent=intent, modes=(UI_MODE_PREVIEW,),
              explains=KeyHelp(SCAN_WORKSHOP, "Seite verschieben" if intent == UiIntent.SCAN_SHIFT_LEFT else "", "shift"))
        # Not Ctrl+0 (zoom), Ctrl+Shift+0 (is Ctrl+= on a German keyboard, zoom in) or
        # Ctrl+Alt+0 (AltGr, arrives as "}" without modifiers).
        b(_k("Alt+0"), lambda _e: self._scan_reset_position_key(), binding_id="scan.reset_position",
          explains=KeyHelp(SCAN_WORKSHOP, "Drehung und Verschiebung zurücksetzen"),
          intent=UiIntent.SCAN_RESET_POSITION, modes=(UI_MODE_PREVIEW,))
        b(_k("Ctrl+U"), self._toggle_scan_superpage, binding_id="scan.superpage_toggle",
          explains=KeyHelp(SCAN_WORKSHOP, "Superseite oder Einzelseite"),
          intent=UiIntent.SCAN_SUPERPAGE_TOGGLE, modes=(UI_MODE_PREVIEW,))
        b(_k("Insert"), lambda _e: self._scan_insert_missing(), binding_id="scan.insert_missing",
          explains=KeyHelp(SCAN_WORKSHOP, "Lücke für eine fehlende Seite einfügen"),
          intent=UiIntent.SCAN_INSERT_MISSING, modes=(UI_MODE_PREVIEW,))
        b(ACCEPT, self._on_accept_page_key, binding_id="detail.accept_page",
          explains=KeyHelp(ZUSCHNITT, "Alle Bereiche dieser Seite speichern und weiter"),
          intent=UiIntent.DETAIL_ACCEPT_PAGE, modes=_DETAIL, allow_when_text_input=True)
        # Entf was a raw, ungated bind_all; GLOBAL keeps it active in every mode and
        # dialog (the handler itself checks text input and the active view).
        b(_k("Delete (tolerate: Shift)"), self._on_delete_region_key, binding_id="detail.delete",
          explains=(KeyHelp(SCAN_WORKSHOP, "Seite entfernen oder zurückholen"),
                                          KeyHelp(ZUSCHNITT, "Bereich löschen; ohne Auswahl Seite ohne Bewertung"),
                                          KeyHelp(CORRECTION, "Markierung löschen")),
          intent=UiIntent.DETAIL_DELETE, modes=(UI_MODE_GLOBAL,), allow_when_text_input=True)
