"""How a highlighter meets the page in the preview: the same as the blend mode *Multiply* in the PDF.

Tk can only lay an image over another one. So the piece of page under a highlighter is computed
into its image (`multiplied`), and the canvas shows the result. `PageImages` keeps the page
images of one canvas for that.
"""

from __future__ import annotations

from PIL import Image, ImageChops

_PAPER = "#ffffff"


class PageImages:
    """The page images on a canvas and where they lie (whole canvas pixels)."""

    def __init__(self) -> None:
        """No page yet."""
        self._images: list[tuple[int, int, Image.Image]] = []

    def add(self, image: Image.Image, left: int, top: int) -> None:
        """Remember a page image with its top left corner."""
        self._images.append((left, top, image))

    def clear(self) -> None:
        """Forget every page image."""
        self._images.clear()

    def patch(self, left: int, top: int, size: tuple[int, int]) -> Image.Image:
        """What the pages show in this area (RGB); white where there is no page."""
        patch = Image.new("RGB", size, _PAPER)
        for page_left, page_top, image in self._images:
            patch.paste(image, (page_left - left, page_top - top))
        return patch


def multiplied(mark: Image.Image, below: Image.Image) -> Image.Image:
    """``mark`` (RGBA) with its colours multiplied by ``below`` (RGB, same size); its transparency stays."""
    blended = ImageChops.multiply(mark.convert("RGB"), below)
    blended.putalpha(mark.getchannel("A"))
    return blended
