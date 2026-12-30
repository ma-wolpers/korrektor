from __future__ import annotations

from pathlib import Path

from korrektor.adapters.bootstrap.wiring import GuiDependencies
from korrektor.app_info import APP_INFO
from korrektor.adapters.gui.canvas_zoom import zoom_text
from korrektor.adapters.gui.commit_guard import CommitGuard
from korrektor.adapters.gui.import_split_session import ImportSplitPending, ImportSplitSession
from korrektor.infrastructure.imaging.mark_reader import ReadPlaces
from korrektor.infrastructure.imaging.mark_reading_run import Place
from korrektor.infrastructure.pdf.pdf_document_cache import PdfDocumentCache
from korrektor.infrastructure.rendering.matplotlib_loader import matplotlib_kit
from korrektor.adapters.gui.main_window_constants import APP_ASSETS, CORRECTION_STEP_TASKS, RESULTS_KIND_BY_LABEL, SUPERPOSITION_WHOLE_EXAM_LABEL
from korrektor.adapters.gui.main_window_correction_markers_clipboard import CopiedMark
from korrektor.adapters.gui.main_window_region_gestures import DrawGesture, MoveGesture
from korrektor.adapters.gui.main_window_appearance import KORREKTOR_DEFAULT_THEME
from korrektor.adapters.gui.main_window_types import CorrectionTemplate, DraftRegion
from korrektor.adapters.gui.mark_gesture import DrawInk, MarkGesture, SelectArea
from korrektor.adapters.gui.mark_selection import MarkSelection
from korrektor.adapters.gui.sliced_run import SlicedRun
from korrektor.adapters.gui.key_help import KeyHelp
from korrektor.adapters.gui.ui_intents import UiIntent
from korrektor.adapters.gui.view_models import ExamOverviewRow
from korrektor.core.domain.mark_colors import normalized_mark_color, offered_mark_color
from korrektor.core.domain.mark_symbols import DEFAULT_SYMBOL_KEY
from korrektor.core.domain.mark_tools import TOOL_BY_KEY, Tool
from korrektor.core.domain.mark_transform import clamp_mark_size
from korrektor.core.domain.models import ExamProject
from korrektor.core.domain.text_fonts import STANDARD_TEXT_FONT, offered_text_font
from korrektor.infrastructure.rendering.mark_fonts import has_text_font
from bw_gui.contracts.hsm import build_ui_hsm_contract
from bw_gui.contracts.keybinding import KeybindingRegistry
from bw_gui.dialogs import ScrollablePopupWindow

from bw_gui.runtime import BwBaseWindow, preload_when_idle, ui, widgets
from bw_gui.widgets import Switch
from bw_gui.menu import section_spec
from bw_gui.theming import normalize_theme_key


class MainWindowBase(BwBaseWindow):
    """`__init__`/`build_menu`/`build_content` + the `BwBaseWindow` override
    pair (`open_settings`/`apply_theme`) - the one class with an `__init__`
    in the whole hierarchy (see docs/ARCHITEKTUR.md: mixins never define
    their own `__init__`, since `BwBaseWindow.__init__` invokes
    `build_menu()`/`build_content()` synchronously and all state must exist
    before that call).
    """

    def __init__(self, deps: GuiDependencies) -> None:
        self.deps = deps
        _cfg = getattr(
            deps,
            "shell_config",
            None,
        )
        _title = _cfg.title if _cfg else APP_INFO.window_title
        _geometry = _cfg.geometry if _cfg else "1180x740"
        _min_width = _cfg.min_width if _cfg else 980
        _min_height = _cfg.min_height if _cfg else 640
        self._tooltip_theme_key = KORREKTOR_DEFAULT_THEME  # until the window exists (then: its theme)

        self._rows_by_tree_id: dict[str, ExamOverviewRow] = {}
        self._controller = None
        self._correction_controls_frame: widgets.Frame | None = None
        self._in_detail_mode = False
        self._active_view = "overview"
        self._selected_region_id: str | None = None
        self._selected_region_kind: str | None = None
        self._region_tree_rows: dict[str, tuple[str, str]] = {}
        self._draft_regions: dict[str, DraftRegion] = {}
        # "Aufgaben erkennen": the running analysis, what it read per PDF and page, and what each person's texts were derived from.
        self._auto_run: SlicedRun | None = None
        self._template_regions_run: SlicedRun | None = None
        self._learn_run: SlicedRun | None = None  # "aus bisherigen Klausuren lernen", goes on in any view
        self._learn_progress = ""
        self._read_pages: dict[Place, ReadPlaces] = {}
        self._derived_from: dict[str, tuple] = {}
        # One guard per field commit path: its own dialogs take the focus and
        # must not re-enter the commit via <FocusOut> (see `CommitGuard`).
        self._reading_commit_guard = CommitGuard()
        self._points_commit_guard = CommitGuard()
        self._correction_score_guard = CommitGuard()

        self._detail_exam_file: Path | None = None
        self._current_exam: ExamProject | None = None
        self._student_cursor = 0
        self._correction_mode_active = False
        self._correction_student_indices: list[int] = []
        self._correction_cursor = 0
        self._detail_submode = "reading"

        self._reading_active = False
        self._reading_student_cursor = 0
        self._reading_page = 1
        self._extra_mode_active = False
        self._extra_sequence: list[tuple[int, int]] = []
        self._extra_cursor = 0
        self._naming_window_view = None
        # Scan-Werkstatt: pending edits (Tk-free session) and its widgets.
        self._scan_session = None
        self._scan_auto_run = None
        self._scan_mismatches = []
        self._scan_view = None
        self._pending_student_names: dict[str, str] = {}
        self._pdf_documents = PdfDocumentCache()  # every view opens student PDFs through this (S2)
        self._render_photo: ui.PhotoImage | None = None
        self._reading_zoom_percent = 100
        self._x_factor = 1.0
        self._y_factor = 1.0
        self._region_gesture: DrawGesture | MoveGesture | None = None  # running drag on the Zuschnitt page
        self._extra_popup: ui.Toplevel | None = None
        self._extra_popup_preview = None
        self._extra_popup_info_var: ui.StringVar | None = None
        self._extra_popup_student_index: int | None = None
        self._extra_popup_cursor = 0
        # PDF import wizard: at most one of pending (order dialog) / session is set.
        self._import_split_pending: ImportSplitPending | None = None
        self._import_split_session: ImportSplitSession | None = None
        self._import_split_view = None
        self._grading_scale_popup: ScrollablePopupWindow | None = None
        self._grading_scale_tree: widgets.Treeview | None = None
        self._grading_scale_selected_id: str | None = None
        self._grading_scale_assignment_var: ui.StringVar | None = None
        self._grading_scale_assign_id_by_label: dict[str, str] = {}
        self._task_category_popup: ScrollablePopupWindow | None = None
        self._task_category_tasks_frame: widgets.Frame | None = None
        self._task_category_categories_frame: widgets.Frame | None = None
        self._task_category_drag_drop = None
        # "Auswertung" window (main_window_evaluation*.py): one popup, four views.
        self._evaluation_popup: ScrollablePopupWindow | None = None
        self._evaluation_view = ""
        self._evaluation_views: dict = {}
        self._evaluation_scores: dict[str, dict[str, float]] | None = None
        self._evaluation_data = None  # ExamEvaluation of the last refresh
        self._evaluation_person_cursor = 0
        self._evaluation_task_cursor = 0
        self._evaluation_photos: dict[str, ui.PhotoImage] = {}
        self._batch_export_popup: ScrollablePopupWindow | None = None
        self._course_grade_popup: ScrollablePopupWindow | None = None  # Zuordnungsdialog "Noten einlesen"
        self._batch_export_scores: dict[str, dict[str, float]] | None = None
        self._batch_export_list: ui.Listbox | None = None
        self._batch_export_section_vars: dict[str, ui.BooleanVar] = {}
        self._batch_export_export_button: widgets.Button | None = None
        self._canvas_image_id: int | None = None
        self._redraw_target_region_id: str | None = None  # "Bereich neu ziehen" is armed for this region or draft
        self._correction_templates: dict[str, CorrectionTemplate] = {}
        self._correction_task_items: list[tuple[str, float]] = []
        self._correction_task_code: str | None = None
        self._correction_zoom_percent = 100
        self._correction_tool: Tool = TOOL_BY_KEY[DEFAULT_SYMBOL_KEY]
        self._supersymbol_filter_active = False
        self._supersymbol_matched_student_ids: list[str] = []
        # Korrektur-Schritt (main_window_correction_steps.py) and the page shown in Schritt 2.
        self._correction_step = CORRECTION_STEP_TASKS
        self._results_page = 1
        settings = self.deps.runtime_settings
        self._default_annotation_color_hex = normalized_mark_color(settings.default_annotation_color)
        self._default_annotation_font_size = clamp_mark_size(settings.default_annotation_pdf_font_size)
        stored_font = offered_text_font(settings.default_annotation_text_font)
        self._new_text_font = stored_font if has_text_font(stored_font) else STANDARD_TEXT_FONT
        self._scan_rotation_step_deg = settings.scan_rotation_step_deg
        self._scan_shift_step_cm = settings.scan_shift_step_cm
        self._appearance = dict(settings.appearance)  # raw; normalized by bw-gui on apply
        self._retention = dict(settings.retention)  # raw; read by stammbuch
        self._point_step_raw = settings.point_step  # raw; read by stammbuch (main_window_point_step)
        self._export_open_after = settings.export_open_after  # raw; normalized by bw-gui on apply
        self._export_locked_target_policy = settings.export_locked_target_policy
        self._mark_selection = MarkSelection()
        self._mark_gesture: MarkGesture | DrawInk | SelectArea | None = None  # what the held mouse button does (main_window_correction_gestures)
        self._correction_live_texts: dict[str, str] = {}  # current texts of the shown inserted values, by mark id
        # Task-centric correction: one segment per region of the current task (stacked).
        self._correction_segments: list = []
        self._correction_photos: list = []  # page images; Tk shows an image only while Python holds a reference
        self._annotation_clipboard: tuple[CopiedMark, ...] | None = None
        self._correction_finished_check: Switch | None = None
        self._correction_finished_all_check: Switch | None = None
        self._save_correction_button: widgets.Button | None = None
        self._runtime_shortcuts = KeybindingRegistry()
        self._key_help: dict[str, tuple[KeyHelp, ...]] = {}
        self._shortcut_runtime_debug_window: ui.Toplevel | None = None
        self._shortcut_runtime_debug_table: widgets.Treeview | None = None
        self._laufkern_tracking_run_id = "runtime-shortcuts"
        self._laufkern_tracking_sequence = 0
        self._laufkern_tracking_step_ids: dict[str, str] = {}
        self._laufkern_tracking_artifacts = []
        self._menu_bar = None
        self._hover_tooltips: list[object] = []
        self._exam_index_dir_value = str(self.deps.exam_repository.index_root)
        self._hsm_contract = build_ui_hsm_contract(
            intents=[
                UiIntent.GLOBAL_CREATE_EXAM,
                UiIntent.GLOBAL_EXPORT,
                UiIntent.GLOBAL_ESCAPE,
                UiIntent.GLOBAL_UNDO,
                UiIntent.GLOBAL_REDO,
                UiIntent.DETAIL_NAVIGATE_LEFT,
                UiIntent.DETAIL_NAVIGATE_RIGHT,
                UiIntent.DETAIL_NAVIGATE_UP,
                UiIntent.DETAIL_NAVIGATE_DOWN,
                UiIntent.DETAIL_NAVIGATE_CTRL_UP,
                UiIntent.DETAIL_NAVIGATE_CTRL_DOWN,
                UiIntent.DETAIL_DELETE,
                UiIntent.CORRECTION_TOGGLE_FINISHED,
                UiIntent.CORRECTION_TOGGLE_FINISHED_ALL,
                UiIntent.CORRECTION_FINISH_AND_GO_ON,
                UiIntent.CORRECTION_SELECT_MARKER_TOOL,
                UiIntent.CORRECTION_DIGIT_TO_POINTS,
                UiIntent.CORRECTION_CHECKLIST_ALL,
                UiIntent.CORRECTION_FULL_POINTS,
                UiIntent.CORRECTION_ZERO_POINTS,
                UiIntent.CORRECTION_ZOOM_IN,
                UiIntent.CORRECTION_ZOOM_OUT,
                UiIntent.CORRECTION_ZOOM_RESET,
                UiIntent.CORRECTION_COPY_ANNOTATION,
                UiIntent.CORRECTION_CUT_ANNOTATION,
                UiIntent.CORRECTION_PASTE_ANNOTATION,
                UiIntent.CORRECTION_DUPLICATE_ANNOTATION,
                UiIntent.DEBUG_RUNTIME_OVERLAY,
                UiIntent.DEBUG_RUNTIME_OFFLINE,
                UiIntent.SCAN_ROTATE_CW,
                UiIntent.SCAN_ROTATE_CCW,
                UiIntent.SCAN_ROTATE_90_CW,
                UiIntent.SCAN_ROTATE_90_CCW,
                UiIntent.SCAN_SHIFT_LEFT,
                UiIntent.SCAN_SHIFT_RIGHT,
                UiIntent.SCAN_SHIFT_UP,
                UiIntent.SCAN_SHIFT_DOWN,
                UiIntent.SCAN_RESET_POSITION,
                UiIntent.SCAN_SUPERPAGE_TOGGLE,
                UiIntent.SCAN_INSERT_MISSING,
                UiIntent.DETAIL_ACCEPT_PAGE,
                UiIntent.NAMING_PREV_PERSON,
                UiIntent.NAMING_NEXT_PERSON,
                UiIntent.NAMING_COMMIT,
                UiIntent.NAMING_PREV_PAGE,
                UiIntent.NAMING_NEXT_PAGE,
                UiIntent.IMPORT_SPLIT_PAGE_PREV,
                UiIntent.IMPORT_SPLIT_PAGE_NEXT,
                UiIntent.IMPORT_SPLIT_MARK,
                UiIntent.IMPORT_SPLIT_UNMARK,
                UiIntent.IMPORT_SPLIT_SCROLL_UP,
                UiIntent.IMPORT_SPLIT_SCROLL_DOWN,
                UiIntent.IMPORT_SPLIT_GROUP_ASSIGN,
                UiIntent.IMPORT_SPLIT_GROUP_PREV,
                UiIntent.IMPORT_SPLIT_GROUP_NEXT,
                UiIntent.IMPORT_SPLIT_GROUP_RENAME,
                UiIntent.IMPORT_SPLIT_ORDER_MOVE_UP,
                UiIntent.IMPORT_SPLIT_ORDER_MOVE_DOWN,
                UiIntent.IMPORT_SPLIT_ORDER_CONFIRM,
                UiIntent.EXTRA_POPUP_PAGE_PREV,
                UiIntent.EXTRA_POPUP_PAGE_NEXT,
                UiIntent.EXPECTATION_EDITOR_SAVE,
                UiIntent.RETENTION_REVIEW_PREV,
                UiIntent.RETENTION_REVIEW_NEXT,
            ]
        )

        super().__init__(
            title=_title,
            geometry=_geometry,
            theme_key=self._stored_theme_key(),
            appearance=self._appearance,  # scaling, intensity, text font, motion: before the first style
            min_width=_min_width,
            min_height=_min_height,
            on_close=self._on_close_requested,  # open drafts first, then the PDF flush
            icon=APP_ASSETS.path_for_library("app.ico"),
        )

    def build_menu(self) -> list:
        return [
            section_spec("file", self._menu_items_file, label="Datei", alt="d"),
            section_spec("edit", self._menu_items_edit, label="Bearbeiten", alt="e"),
            section_spec("exam", self._menu_items_exam, label="Klausur", alt="k"),
            section_spec("view", self._menu_items_mode, label="Ansicht", alt="a"),
            section_spec("debug", self._menu_items_debug, label="Debug", alt="b"),
            section_spec("help", self._menu_items_help, label="Hilfe", alt="h"),
        ]

    def build_content(self, frame) -> None:
        self.root = self
        self._status_var = ui.StringVar(value="Bereit")
        self._reading_mode_title_var = ui.StringVar(value="Zuschnitt")
        self._reading_info_var = ui.StringVar(value="Zuschnitt: nicht aktiv")
        self._assignment_mode_var = ui.StringVar(value="quick")
        self._superpage_var = ui.BooleanVar(value=False)
        # Zuschnitt Schritt 2: also walk pages that carry a Superseiten-Bereich.
        self._extra_all_pages_var = ui.BooleanVar(value=False)
        self._correction_zoom_info_var = ui.StringVar(value=zoom_text(self._correction_zoom_percent))
        self._reading_zoom_info_var = ui.StringVar(value=zoom_text(self._reading_zoom_percent))
        self._mark_color_hex = offered_mark_color(self._default_annotation_color_hex)
        self._new_text_paper = False
        self._text_paper_var = ui.BooleanVar(value=False)
        self._mark_size_var = ui.StringVar(value="")
        self._correction_sync_info_var = ui.StringVar(value="Keine Markierung ausgewählt")
        self._correction_finished_var = ui.BooleanVar(value=False)
        self._correction_finished_hint_var = ui.StringVar(value="Fertigstatus nicht aktiv")
        self._correction_finished_all_var = ui.BooleanVar(value=False)
        self._correction_finished_all_hint_var = ui.StringVar(value="")
        self._results_kind_var = ui.StringVar(value=next(iter(RESULTS_KIND_BY_LABEL)))
        self._results_scope_var = ui.StringVar(value=SUPERPOSITION_WHOLE_EXAM_LABEL)
        self._results_show_max_var = ui.BooleanVar(value=False)
        self._results_superpage_var = ui.BooleanVar(value=True)
        self._shortcut_debug_offline_var = ui.BooleanVar(value=False)
        self._shortcut_runtime_debug_context_var = ui.StringVar(value="")
        self._shortcut_runtime_debug_summary_var = ui.StringVar(value="")
        self._init_pdf_mark_background()  # before the layout: the correction header shows its status
        # The window's actual theme: the one requested above when standalone, the host's when
        # embedded in Schulpilot's ModuleHost (one window, one theme; bw-gui contract invariant 5).
        self._tooltip_theme_key = normalize_theme_key(self.theme_key)
        self._build_styles()
        self._apply_stored_export_settings()
        self._build_layout(frame)
        self._start_window_geometry_memory()
        self.after_idle(self._initial_load)
        # matplotlib loads at the first mark/chart; warm it up once the user is idle (matplotlib_loader).
        preload_when_idle(frame, "korrektor.matplotlib", matplotlib_kit)

    def open_settings(self) -> None:
        self._open_settings_dialog()

    def apply_theme(self, theme_key: str) -> None:
        super().apply_theme(theme_key)
        self._tooltip_theme_key = normalize_theme_key(theme_key)
        self._remember_theme(self._tooltip_theme_key)  # menu and settings dialog alike; standalone only
        self._build_styles()
