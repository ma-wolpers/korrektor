from __future__ import annotations

from korrektor.adapters.gui.page_origin_label import colour_origin_labels

from bw_gui.theming import apply_window_theme
from bw_gui.theming import configure_ttk_theme
from bw_gui.theming import theme_canvas


class MainWindowThemeMixin:
    def _build_styles(self) -> None:
        """Apply the bw-gui theme to the window, all ttk styles and the app's canvases.

        Korrektor defines no ttk styles and reads no theme colours of its own: every
        style (plain ``TFrame`` for the window shell, ``Surface.TFrame`` for views)
        and every canvas colour comes from bw-gui (``configure_ttk_theme``,
        ``theme_canvas``), so a theme switch and the bw-gui theme audit cover the
        whole window. Called at start-up and after every theme switch.
        """
        apply_window_theme(self.root, self._tooltip_theme_key)
        configure_ttk_theme(self.root, self._tooltip_theme_key)
        self._apply_canvas_theme_tokens()

    def _apply_canvas_theme_tokens(self) -> None:
        """Re-theme all canvas widgets to match the current theme."""
        tk = self._tooltip_theme_key
        for attr in ("_reading_canvas", "_correction_canvas"):
            canvas = getattr(self, attr, None)
            if canvas is not None:
                try:
                    theme_canvas(canvas, tk)
                    colour_origin_labels(canvas)
                except Exception:
                    pass
        if getattr(self, "_scan_view", None) is not None:
            colour_origin_labels(self._scan_view.canvas)
        if getattr(self, "_correction_canvas", None) is not None:
            self._color_correction_notes()
        if self._extra_popup_preview is not None:
            try:
                theme_canvas(self._extra_popup_preview.canvas, tk)
            except Exception:
                pass
        try:
            self._apply_import_split_theme()
        except Exception:
            pass
