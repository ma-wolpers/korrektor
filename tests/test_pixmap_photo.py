"""The one PPM hand-over: a rendered pixmap becomes a Tk image of the right size and interpreter."""

from __future__ import annotations

import fitz

from korrektor.adapters.gui.pixmap_photo import photo_from_pixmap, photo_from_ppm


def test_a_pixmap_becomes_an_image_of_its_size_in_the_window_interpreter(korrektor_window):
    pixmap = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 7, 3), False)
    pixmap.clear_with(200)

    photo = photo_from_pixmap(korrektor_window.tk_root, pixmap)

    assert (photo.width(), photo.height()) == (7, 3)
    assert photo.tk is korrektor_window.tk_root.tk


def test_ready_made_ppm_bytes_are_shown_unchanged(korrektor_window):
    data = b"P6\n2 1\n255\n" + bytes((255, 0, 0, 0, 0, 255))

    photo = photo_from_ppm(korrektor_window.tk_root, data)

    assert (photo.width(), photo.height()) == (2, 1)
    assert tuple(photo.get(0, 0)) == (255, 0, 0)
    assert tuple(photo.get(1, 0)) == (0, 0, 255)
