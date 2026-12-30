"""Window „Originalseiten“ of the Scan-Werkstatt: small previews of one person's original.

Ticked pages are appended to the pages the person has now, or the whole Abgabe
is reset to this original. The window changes nothing itself: it reports the
choice and closes; the Werkstatt makes pending edits of it.

If there are several backups, a selection above the pages switches between
them. That matters after a Nachscan: the added sheets are not in the oldest one.
The previews are drawn in slices (`SlicedRun`), so the window opens at once.
"""

from __future__ import annotations

from collections.abc import Callable, Generator, Sequence
from pathlib import Path

import fitz

from korrektor.adapters.gui.nav_dropdown import NavDropdown
from korrektor.adapters.gui.pixmap_photo import photo_from_pixmap
from korrektor.adapters.gui.sliced_run import SlicedRun
from korrektor.infrastructure.pdf.page_editing import PageEdit, PageSource, render_edited_page, source_transform
from korrektor.infrastructure.pdf.restore_points import SavedVersion

from bw_gui.dialogs import ScrollablePopupWindow
from bw_gui.runtime import bind_click, on_resize, ui, widgets
from bw_gui.widgets import Checkbox, FlowFrame, HoverTooltip, ScrollableFrame

_THUMB_SIZE = (170, 240)
"""Largest width and height of a preview in pixels (A4 upright fills it)."""
_EDGE = (140, 140, 140)
"""Paper edge, drawn into the preview: white paper would vanish on a light surface."""
_HINT = "Angehakte Seiten kommen hinter die vorhandenen. Gespeichert wird erst mit „Änderungen übernehmen“."
_RESET_HELP = (
    "Alle jetzigen Seiten dieser Person durch dieses Original ersetzen. Rahmen, Symbole und „ohne Bewertung“ auf den "
    "jetzigen Seiten entfallen beim Übernehmen. Gemeinsame Bereiche, Punkte und Kommentare bleiben."
)


def version_label(version: SavedVersion) -> str:
    """Entry of the selection: the untouched original, or the state before a step."""
    return "Unbearbeitetes Original" if version.untouched else f"Stand vor {version.point.label()}"


def append_label(count: int) -> str:
    """Text of the button for ``count`` ticked pages."""
    return f"{count} Seiten anhängen" if count > 1 else "Seite anhängen"


class ScanOriginalsWindow:
    """The window for one person (see module docstring).

    Args:
        master: Main window.
        theme_key: Active theme.
        name: The person's display name.
        versions: Earlier versions of the PDF, oldest first, at least one; the oldest is shown first.
        document_of: Opens a PDF (the shared document cache).
        on_append: Called with the ticked pages in page order.
        on_replace: Called with the shown version when the whole Abgabe is to be reset.
    """

    def __init__(
        self,
        master,
        *,
        theme_key: str | None,
        name: str,
        versions: Sequence[SavedVersion],
        document_of: Callable[[Path], fitz.Document],
        on_append: Callable[[Sequence[PageSource]], None],
        on_replace: Callable[[SavedVersion], None],
    ) -> None:
        self._versions, self._document_of = list(versions), document_of
        self._on_append, self._on_replace = on_append, on_replace
        self.version = self._versions[0]
        self.ticks: list[ui.BooleanVar] = []
        self._photos: list[ui.PhotoImage] = []
        self._run: SlicedRun | None = None
        self.popup = ScrollablePopupWindow(
            master, title=f"Originalseiten: {name}", geometry="800x640", minsize=(560, 380), theme_key=theme_key,
            scrollable=False, request_close_confirmation=self._stop,
        )
        self.hint_var = ui.StringVar(value=_HINT)
        self._build(theme_key)
        self._show_version()

    def _build(self, theme_key: str | None) -> None:
        """Selection and hint on top, buttons at the bottom, the previews between them."""
        header = widgets.Frame(self.popup.content, padding=(12, 10, 12, 6))
        header.pack(side=ui.TOP, fill=ui.X)
        if len(self._versions) > 1:
            self.dropdown = NavDropdown(header, width=36, on_pick=self._on_version_picked)
            self.dropdown.widget.pack(anchor=ui.W, pady=(0, 6))
            self.dropdown.set_items([(index, version_label(version)) for index, version in enumerate(self._versions)], 0)
        hint = widgets.Label(header, textvariable=self.hint_var, style="Muted.TLabel", justify=ui.LEFT)
        hint.pack(anchor=ui.W, fill=ui.X)
        on_resize(hint, lambda event: hint.configure(wraplength=max(200, event.width - 12)))
        footer = widgets.Frame(self.popup.content, padding=(12, 8))
        footer.pack(side=ui.BOTTOM, fill=ui.X)
        self.reset_button = widgets.Button(footer, text="Ganze Abgabe zurücksetzen", style="Dialog.TButton", command=self.reset)
        self.reset_button.pack(side=ui.LEFT)
        HoverTooltip(self.reset_button, _RESET_HELP, theme_key=theme_key)
        self.append_button = widgets.Button(footer, text=append_label(0), style="Dialog.Action.Primary.TButton", command=self.append)
        self.append_button.pack(side=ui.RIGHT)
        widgets.Button(footer, text="Abbrechen", style="Dialog.TButton", command=self.popup._request_close).pack(side=ui.RIGHT, padx=(0, 8))
        self._scroll = ScrollableFrame(self.popup.content, padding=(12, 0))
        self._scroll.pack(side=ui.TOP, fill=ui.BOTH, expand=True)
        self.pages = FlowFrame(self._scroll.content, gap_x=16, gap_y=16)
        self.pages.pack(fill=ui.X, expand=True)

    # --- pages ------------------------------------------------------------------------

    def _on_version_picked(self, index) -> None:
        """Show another backup; ticks belong to the pages shown and are gone."""
        self.version = self._versions[index]
        self._show_version()

    def _show_version(self) -> None:
        """Draw the pages of the version from the start."""
        self._stop()
        self.pages.clear()
        self._scroll.canvas.yview_moveto(0)
        self._photos.clear()
        self.ticks = [ui.BooleanVar(master=self.pages, value=False) for _page in self.version.pages]
        self.hint_var.set(_HINT)
        self._refresh_append_button()
        self._run = SlicedRun(self.popup, self._draw_pages(), on_progress=lambda _page: None, on_done=lambda _result: None, on_failed=self._on_failed)
        self._run.start()

    def _draw_pages(self) -> Generator[int, None, None]:
        """One preview with its tick box per step."""
        for source, tick in zip(self.version.pages, self.ticks):
            document = self._document_of(source.path)
            page_width, page_height = source_transform(document, source.page_number, PageEdit()).target_size
            zoom = min(_THUMB_SIZE[0] / page_width, _THUMB_SIZE[1] / page_height)
            picture = render_edited_page(document, source.page_number, PageEdit(), zoom)
            width, height = picture.width, picture.height
            for edge in ((0, 0, width, 1), (0, height - 1, width, height), (0, 0, 1, height), (width - 1, 0, width, height)):
                picture.set_rect(fitz.IRect(*edge), _EDGE)
            photo = photo_from_pixmap(self.pages, picture)
            self._photos.append(photo)
            cell = widgets.Frame(self.pages)
            image = widgets.Label(cell, image=photo)
            image.pack()
            box = Checkbox(cell, text=f"Seite {source.page_number}", variable=tick, on_select=lambda _on: self._refresh_append_button())
            box.pack(pady=(4, 0))
            bind_click(image, lambda _event, box=box: box.invoke())
            self.pages.add(cell)
            yield source.page_number

    def _on_failed(self, error: Exception) -> None:
        """A page cannot be drawn: say so and offer nothing that would fail later as well."""
        self.hint_var.set(f"Die Sicherung ist nicht lesbar: {error}")
        self.ticks = []
        self._refresh_append_button()
        self.reset_button.state(["disabled"])

    def _ticked(self) -> list[PageSource]:
        """The ticked pages in page order."""
        return [source for source, tick in zip(self.version.pages, self.ticks) if tick.get()]

    def _refresh_append_button(self) -> None:
        """Say how many pages would be appended; without any there is nothing to do."""
        count = len(self._ticked())
        self.append_button.configure(text=append_label(count))
        self.append_button.state(["!disabled" if count else "disabled"])
        self.reset_button.state(["!disabled"])

    # --- end --------------------------------------------------------------------------

    def append(self) -> None:
        """Report the ticked pages and close."""
        if pages := self._ticked():
            self.popup._request_close()
            self._on_append(pages)

    def reset(self) -> None:
        """Report the shown version as the new Abgabe and close."""
        self.popup._request_close()
        self._on_replace(self.version)

    def _stop(self) -> bool:
        """Stop drawing (before another version and before the window closes, which is always allowed)."""
        if self._run is not None:
            self._run.cancel()
            self._run = None
        return True
