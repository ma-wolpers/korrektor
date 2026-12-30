from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from korrektor.adapters.gui.dialog_services import messagebox
from korrektor.adapters.gui.key_help import key_help_lines
from korrektor.adapters.gui.main_window_correction_tool_bar import BAR_SIDES, bar_side_name
from korrektor.core.domain.mark_colors import MARK_COLORS, mark_color, mark_color_name, normalized_mark_color, offered_mark_color
from korrektor.core.domain.mark_transform import clamp_mark_size
from korrektor.adapters.gui.ui_intents import UiIntent
from korrektor.app_info import APP_INFO
from korrektor.infrastructure.repositories.json_app_settings_repository import clamp_scan_rotation_step, clamp_scan_shift_step
from bw_gui.files import query
from bw_gui.dialogs import SettingsDialogSpec as SharedSettingsDialogSpec
from bw_gui.dialogs import SettingsFieldSpec as SharedSettingsFieldSpec
from bw_gui.dialogs import SettingsSectionSpec as SharedSettingsSectionSpec
from bw_gui.dialogs import open_tabbed_settings_dialog
from bw_gui.menu import MenuItem as SharedMenuItem
from bw_gui.shortcuts import compose_hover_text, compose_hover_text_for_intent, compose_menu_label
from bw_gui.shortcuts.label_formatter import ShortcutHint
from bw_gui.widgets import HoverTooltip as SharedHoverTooltip

from bw_gui.runtime import on_destroy, ui


class MainWindowMenuMixin:
    def _attach_hover_help(
        self,
        widget: ui.Widget,
        *,
        label: str,
        intent: str | None = None,
        shortcut: ShortcutHint = None,
        detail: Callable[[], str] | None = None,
    ) -> None:
        """Attach hover help; shortcut details are shown here, not in button labels.

        The key is never written as text: with *intent* the tooltip reads it from the
        runtime registry each time it appears (shortcuts are registered in
        ``set_controller``, after the layout); otherwise *shortcut* is the ``KeySpec`` of
        the local binding itself (``local_keys.ENTER``, wizard key constants).
        *detail* adds a changing second line, read each time the tooltip appears
        (e.g. why a switch is still disabled) - instead of a permanent hint label.
        """
        def base() -> str:
            if intent is not None:
                return compose_hover_text_for_intent(label, intent=intent, shortcuts=self._runtime_shortcuts)
            return compose_hover_text(label, shortcut)

        provider = None
        if intent is not None or detail is not None:

            def provider() -> str:
                extra = detail() if detail is not None else ""
                return f"{base()}\n{extra}" if extra else base()

        text = compose_hover_text(label, shortcut)
        tooltip = SharedHoverTooltip(widget, text, theme_key=self._tooltip_theme_key, text_provider=provider)
        self._hover_tooltips.append(tooltip)
        on_destroy(widget, lambda _widget: self._hover_tooltips.remove(tooltip))  # a drawer of the tool bar is built at every opening

    def _menu_label(self, text: str, intent: str) -> str:
        """Menu text with the key of *intent*'s binding (registry, same source as the tooltips)."""
        return compose_menu_label(text, self._runtime_shortcuts.shortcut_for_intent(intent))

    def _menu_create_exam(self) -> None:
        if self._controller is not None and not self._scan_edits_pending("Neue Klausur"):
            self._controller.create_exam()

    def _menu_open_selected_exam(self) -> None:
        if self._controller is not None and not self._scan_edits_pending("Klausur öffnen"):
            self._controller.open_selected_exam()

    def _menu_export_scores(self) -> None:
        if self._controller is None:
            return
        exam = self._exam_for_menu_action()
        if exam is not None:
            self._controller.export_scores_for_exam(exam=exam)

    def _menu_undo(self) -> None:
        """Menu "Rückgängig": commit the points form first, then undo the newest action.

        Unlike Strg+Z (left to a focused text field, `_history_key_applies`), a menu click
        leaves the focus in the points/comment field, so typed but unsaved
        input would otherwise be overwritten by the reload after the undo
        (`refresh_exam_content_in_place`). Committing first makes that input
        its own undo step - the one this click then undoes. A rejected input
        (message shown) cancels the undo.
        """
        if self._controller is not None and self._commit_points_if_possible():
            self._run_history_step(self._controller.undo)

    def _menu_redo(self) -> None:
        """Menu "Wiederholen": commit the points form first (see `_menu_undo`), then redo."""
        if self._controller is not None and self._commit_points_if_possible():
            self._run_history_step(self._controller.redo)

    def _menu_items_file(self):
        return (
            SharedMenuItem(type="command", label=self._menu_label("Neue Klausur", UiIntent.GLOBAL_CREATE_EXAM), command=self._menu_create_exam),
            SharedMenuItem(type="command", label="Ausgewählte Klausur öffnen", command=self._menu_open_selected_exam),
            SharedMenuItem(type="command", label=self._menu_label("Punkte exportieren", UiIntent.GLOBAL_EXPORT), command=self._menu_export_scores),
            SharedMenuItem(
                type="command",
                label="PDF importieren & aufteilen...",
                command=lambda: self.open_import_split_wizard(),
            ),
            SharedMenuItem(type="command", label="Löschfristen…", command=self._menu_retention),
            # "Einstellungen" und "Beenden" hängt BwBaseWindow an.
        )

    def _menu_items_edit(self):
        can_undo = self._controller is not None and self._controller.can_undo()
        can_redo = self._controller is not None and self._controller.can_redo()
        undo_label = self._controller.undo_label() if self._controller is not None else None
        redo_label = self._controller.redo_label() if self._controller is not None else None

        undo_text = self._menu_label(f"Rückgängig: {undo_label}" if undo_label else "Rückgängig", UiIntent.GLOBAL_UNDO)
        redo_text = self._menu_label(f"Wiederholen: {redo_label}" if redo_label else "Wiederholen", UiIntent.GLOBAL_REDO)

        undo_item = (
            SharedMenuItem(type="command", label=undo_text, command=self._menu_undo)
            if can_undo
            else SharedMenuItem(type="disabled", label="Rückgängig (leer)")
        )
        redo_item = (
            SharedMenuItem(type="command", label=redo_text, command=self._menu_redo)
            if can_redo
            else SharedMenuItem(type="disabled", label="Wiederholen (leer)")
        )
        return (undo_item, redo_item)

    def _menu_items_exam(self):
        """Menü "Klausur": actions on the open exam (the former Namenmodus lives here as a window).

        "Aus Blattwerk neu einlesen" only with a catalog source (Schulpilot, `CatalogSource`).
        """
        reload_items = (
            (SharedMenuItem(type="command", label="Aus Blattwerk neu einlesen", command=self._menu_reload_blattwerk),)
            if self.deps.catalog_source is not None
            else ()
        )
        return (
            SharedMenuItem(type="command", label="Klausurdaten bearbeiten…", command=self._menu_edit_exam_details),
            *reload_items,
            SharedMenuItem(type="command", label="Namen erfassen & umbenennen…", command=self.open_naming_window),
            SharedMenuItem(type="command", label="Noten aus CSV einlesen…", command=self._import_course_grades),
            SharedMenuItem(type="separator"),
            SharedMenuItem(type="command", label="Neue Abgaben aus dem Ordner übernehmen…", command=self._menu_add_submissions_from_folder),
            SharedMenuItem(type="command", label="Sammel-PDF in diese Klausur aufteilen…", command=self._menu_split_into_exam),
            SharedMenuItem(type="command", label="Leere Abgaben löschen…", command=self._menu_delete_submissions),
            SharedMenuItem(type="separator"),
            SharedMenuItem(type="command", label=self._learn_menu_label(), command=self._menu_learn_from_exams),
            SharedMenuItem(type="command", label="Gelernte Handschrift löschen…", command=self._menu_forget_learned),
        )

    def _menu_items_mode(self):
        return (
            SharedMenuItem(type="command", label="Scan-Werkstatt starten", command=self._start_scan_workshop),
            SharedMenuItem(type="command", label="Zuschnitt starten", command=self._start_reading_mode),
            SharedMenuItem(type="command", label="Korrektur starten", command=self._start_correction_mode),
            SharedMenuItem(type="separator"),
            SharedMenuItem(type="command", label="Zur Übersicht", command=self._return_to_overview),
        )

    def _menu_items_debug(self):
        return (
            SharedMenuItem(
                type="command",
                label=self._menu_label("Shortcut-Runtime-Debug anzeigen", UiIntent.DEBUG_RUNTIME_OVERLAY),
                command=self._open_shortcut_runtime_debug_dialog,
            ),
            SharedMenuItem(
                type="switch",
                label=self._menu_label("Offline simulieren", UiIntent.DEBUG_RUNTIME_OFFLINE),
                checked=bool(self._shortcut_debug_offline_var.get()),
                # The handler toggles itself; the requested value is always "not checked".
                on_toggle=lambda _offline: self._toggle_runtime_offline(),
            ),
        )

    def _menu_items_help(self):
        """Menu "Hilfe": every key of the main window, view by view, and the version."""
        lines = key_help_lines(self._runtime_shortcuts.all(), self._key_help)
        areas = tuple(
            SharedMenuItem(type="submenu", label=area, items=tuple(SharedMenuItem(type="disabled", label=line) for line in rows))
            for area, rows in lines.items()
        )
        return (
            SharedMenuItem(type="submenu", label="Tastenkürzel", items=areas),
            SharedMenuItem(type="command", label="Über Korrektor", command=self._menu_show_about),
        )

    def _menu_show_about(self) -> None:
        messagebox.showinfo(
            "Über Korrektor",
            f"{APP_INFO.name}\nVersion: {APP_INFO.version}",
            parent=self.root,
        )

    def _build_settings_dialog_spec(self):
        """Build shared settings schema for Korrektor runtime options."""

        return SharedSettingsDialogSpec(
            sections=(
                SharedSettingsSectionSpec(
                    key="ui",
                    label="UI",
                    fields=(
                        SharedSettingsFieldSpec(
                            key="assignment_mode",
                            label="Zuordnungsmodus (Detailansicht)",
                            field_type="enum",
                            enum_values=("quick", "form"),
                            default=self._assignment_mode_var.get(),
                        ),
                        SharedSettingsFieldSpec(
                            key="exam_index_dir",
                            label="Ablageordner Klausurliste",
                            field_type="string",
                            default=self._exam_index_dir_value,
                            hint="Ordner für die Liste der bekannten Klausuren. Die Klausurdaten selbst liegen im jeweiligen Klausurordner.",
                        ),
                        SharedSettingsFieldSpec(
                            key="default_annotation_color",
                            label="Standardfarbe Markierungen",
                            field_type="enum",
                            enum_values=tuple(MARK_COLORS),
                            default=mark_color_name(self._default_annotation_color_hex),
                        ),
                        SharedSettingsFieldSpec(
                            key="default_annotation_pdf_font_size",
                            label="Standardgröße Markierungen (pt im PDF)",
                            field_type="string",
                            default=f"{self._default_annotation_font_size:.0f}",
                            hint="Gültiger Bereich: 8 bis 96 pt.",
                        ),
                        SharedSettingsFieldSpec(
                            key="correction_bar_side",
                            label="Werkzeugleiste in der Korrektur",
                            field_type="enum",
                            enum_values=tuple(BAR_SIDES),
                            default=bar_side_name(self._tool_bar.side),
                            hint="Seite des Scans, an der die Leiste steht. Geht auch per Rechtsklick auf die Leiste.",
                        ),
                        SharedSettingsFieldSpec(
                            key="scan_rotation_step_deg",
                            label="Drehschritt Scan-Werkstatt (°)",
                            field_type="string",
                            default=f"{self._scan_rotation_step_deg:g}",
                            hint="Schritt für Strg+←/→ in der Scan-Werkstatt. Gültiger Bereich: 0,1 bis 45°.",
                        ),
                        SharedSettingsFieldSpec(
                            key="scan_shift_step_cm",
                            label="Verschiebeschritt Scan-Werkstatt (cm)",
                            field_type="string",
                            default=f"{self._scan_shift_step_cm:g}",
                            hint="Schritt für Strg+Shift+Pfeile in der Scan-Werkstatt. Gültiger Bereich: 0,1 bis 5 cm.",
                        ),
                    ),
                ),
                self._point_step_section(),
                *self._appearance_sections(),
                self._export_settings_section(),
                *self._retention_sections(),
                SharedSettingsSectionSpec(
                    key="debug",
                    label="Debug",
                    fields=(
                        SharedSettingsFieldSpec(
                            key="runtime_offline",
                            label="Runtime offline simulieren",
                            field_type="bool",
                            default=bool(self._shortcut_debug_offline_var.get()),
                        ),
                    ),
                ),
            )
        )

    def _settings_dialog_values(self) -> dict[str, object]:
        """Collect current runtime values for shared settings dialog defaults."""

        return {
            "assignment_mode": self._assignment_mode_var.get(),
            "exam_index_dir": self._exam_index_dir_value,
            "default_annotation_color": mark_color_name(self._default_annotation_color_hex),
            "default_annotation_pdf_font_size": f"{self._default_annotation_font_size:.0f}",
            "correction_bar_side": bar_side_name(self._tool_bar.side),
            "scan_rotation_step_deg": f"{self._scan_rotation_step_deg:g}",
            "scan_shift_step_cm": f"{self._scan_shift_step_cm:g}",
            "runtime_offline": bool(self._shortcut_debug_offline_var.get()),
            **self._appearance_dialog_values(),
            **self._point_step_dialog_values(),
            **self._export_settings_dialog_values(),
            **self._retention_dialog_values(),
        }

    def _apply_settings_dialog_payload(self, payload: dict[str, object]) -> None:
        """Apply committed settings payload to runtime state."""

        if not isinstance(payload, dict):
            return

        self._build_styles()

        assignment_mode = str(payload.get("assignment_mode", self._assignment_mode_var.get()) or "quick")
        if assignment_mode not in {"quick", "form"}:
            assignment_mode = "quick"
        self._assignment_mode_var.set(assignment_mode)

        requested_exam_index_dir = str(payload.get("exam_index_dir", self._exam_index_dir_value) or "").strip()
        if requested_exam_index_dir and self._controller is not None:
            normalized = self._controller.update_exam_index_dir(requested_exam_index_dir)
            if normalized is not None:
                self._exam_index_dir_value = str(normalized)

        if "default_annotation_color" in payload:
            self._default_annotation_color_hex = mark_color(str(payload["default_annotation_color"] or "").strip())
        self._show_mark_color(offered_mark_color(self._default_annotation_color_hex))
        self._set_tool_bar_side(BAR_SIDES.get(str(payload.get("correction_bar_side")), self._tool_bar.side))

        requested_size = payload.get("default_annotation_pdf_font_size", self._default_annotation_font_size)
        self._default_annotation_font_size = clamp_mark_size(requested_size)
        self._refresh_selection_commands()  # the bar shows the size
        self._scan_rotation_step_deg = clamp_scan_rotation_step(
            payload.get("scan_rotation_step_deg", self._scan_rotation_step_deg)
        )
        self._scan_shift_step_cm = clamp_scan_shift_step(payload.get("scan_shift_step_cm", self._scan_shift_step_cm))
        self._take_appearance_from_payload(payload)
        self._take_point_step_from_payload(payload)
        self._take_export_settings_from_payload(payload)
        self._take_retention_from_payload(payload)

        try:
            current_index_dir = query.real_path(Path(self._exam_index_dir_value))
            # replace() on the stored settings: values this dialog does not own (e.g. the
            # correction panel arrangement) are kept instead of being reset to defaults.
            persisted_settings = self.deps.settings_repository.save(
                replace(
                    self.deps.settings_repository.load(),
                    exam_index_dir=current_index_dir,
                    default_annotation_color=self._default_annotation_color_hex,
                    default_annotation_pdf_font_size=self._default_annotation_font_size,
                    scan_rotation_step_deg=self._scan_rotation_step_deg,
                    scan_shift_step_cm=self._scan_shift_step_cm,
                    appearance=dict(self._appearance),
                    export_open_after=self._export_open_after,
                    export_locked_target_policy=self._export_locked_target_policy,
                    retention=dict(self._retention),
                    point_step=self._point_step_raw,
                )
            )
            self._default_annotation_color_hex = normalized_mark_color(persisted_settings.default_annotation_color)
            self._default_annotation_font_size = clamp_mark_size(persisted_settings.default_annotation_pdf_font_size)
            self._exam_index_dir_value = str(persisted_settings.exam_index_dir)
        except Exception as exc:
            messagebox.showerror("Fehler", f"Einstellungen konnten nicht gespeichert werden: {exc}")
            return

        self._shortcut_debug_offline_var.set(bool(payload.get("runtime_offline", self._shortcut_debug_offline_var.get())))
        self._refresh_shortcut_runtime_debug_dialog()
        self._show_retention_hint()
        self.set_status("Einstellungen aktualisiert")

    def _change_settings(self, **values: object) -> None:
        """Store these fields of `AppRuntimeSettings`; if that fails, what is shown stays and the status line says so."""
        try:
            self.deps.settings_repository.change(**values)
        except Exception as exc:
            self._status_var.set(f"Einstellung nicht gespeichert: {exc}")

    def _open_settings_dialog(self) -> None:
        """Open shared tabbed settings dialog for runtime UI options.

        The live fields of the section „Darstellung“ (theme, intensity, text font) act while
        the user picks (``on_live_apply``); ``on_commit`` (also sent by Cancel after a live
        change) stores the section with the other settings.
        """

        spec = self._build_settings_dialog_spec()

        open_tabbed_settings_dialog(
            self.root,
            title="Einstellungen",
            theme_key=self._tooltip_theme_key,
            spec=spec,
            initial_values=self._settings_dialog_values(),
            on_live_apply=self._apply_appearance_live,
            on_commit=self._apply_settings_dialog_payload,
        )
