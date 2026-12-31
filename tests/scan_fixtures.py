"""Synthetic exam scans for the Scan-Werkstatt Auto-Justierung tests (no real student data).

`template_pdf` draws a small exam (vector PDF): every page has the same
header and a "Seite k von n" footer, but its own body - boxes, task text,
writing lines, a dot grid - so pages are alike yet distinguishable, like a
real Klausur. `scan_image` turns one template page into a "scan": rendered
to a grayscale image, scribbled on ("handwriting"), shifted, tilted and
optionally turned upside down. `image_pdf` stores such scans as an
image-only PDF, exactly the kind of file a scanner produces.

Angles: ``tilt_deg`` turns the scanned content counter-clockwise (Pillow
convention), so the correction the Auto-Justierung has to find is
``rotation_deg = +tilt_deg`` (clockwise positive, Scan-Werkstatt
convention). Shifts are in mm, right/down positive; the correcting
offset is the negative shift.
"""

from __future__ import annotations

import io
import random
from pathlib import Path

import fitz
from PIL import Image, ImageDraw, ImageFilter

A4 = (595.0, 842.0)
SCAN_DPI = 100
MM = 72.0 / 25.4


def _template_page(document: fitz.Document, index: int, count: int) -> None:
    """One exam page: shared header/footer plus a body that differs per page (index 0-based)."""
    page = document.new_page(width=A4[0], height=A4[1])
    page.insert_text((60, 50), "Klausur Nr. 9 - Testthema", fontsize=11)
    page.insert_text((420, 50), "Schuljahr 2026", fontsize=11)
    page.draw_line((60, 60), (535, 60), width=0.8)
    page.insert_text((440, 810), f"Seite {index + 1} von {count}", fontsize=12)
    rng = random.Random(1000 + index)
    y = 90.0 + 40 * index
    for task in range(2 + index % 2):
        page.insert_text((60, y), f"Aufgabe {index * 3 + task + 1}", fontsize=12)
        for line in range(2 + (index + task) % 3):
            words = " ".join(rng.choice(["Berechne", "Funktion", "Graph", "Median", "Wert", "zeige"]) for _ in range(8))
            page.insert_text((72, y + 18 + 14 * line), words, fontsize=10)
        y += 40 + 14 * (2 + (index + task) % 3)
        page.draw_rect(fitz.Rect(470, y - 30, 535, y - 12), width=1.0)
        y += 30
    if index % 3 == 1:
        for line_y in range(int(y), 770, 24):
            page.draw_line((60, line_y), (535, line_y), width=0.5)
    elif index % 3 == 2:
        dots = page.new_shape()  # one shape for all dots: drawing them one by one costs seconds
        for dot_y in range(int(y), 770, 14):
            for dot_x in range(60, 536, 14):
                dots.draw_circle((dot_x, dot_y), 0.8)
        dots.finish(fill=(0, 0, 0), width=0)
        dots.commit()
    else:
        page.draw_rect(fitz.Rect(60, y, 535, y + 120), width=1.2)


def template_pdf(path: Path, pages: int = 4) -> Path:
    """Write the blank exam template (vector PDF) with ``pages`` distinct pages."""
    document = fitz.open()
    for index in range(pages):
        _template_page(document, index, pages)
    document.save(path)
    document.close()
    return path


def render_gray(document: fitz.Document, page_number: int, dpi: int = SCAN_DPI) -> Image.Image:
    """Grayscale Pillow image of 1-based ``page_number`` at ``dpi``."""
    pixmap = document.load_page(page_number - 1).get_pixmap(dpi=dpi, colorspace=fitz.csGRAY, alpha=False)
    return Image.frombytes("L", (pixmap.width, pixmap.height), pixmap.samples)


def scribble(image: Image.Image, seed: int, strokes: int = 25) -> Image.Image:
    """Draw pseudo-handwriting (random short polylines) into the middle of the page."""
    image = image.copy()
    draw = ImageDraw.Draw(image)
    rng = random.Random(seed)
    width, height = image.size
    for _ in range(strokes):
        x, y = rng.uniform(0.15, 0.8) * width, rng.uniform(0.2, 0.85) * height
        points = [(x, y)]
        for _ in range(6):
            x += rng.uniform(-12, 18)
            y += rng.uniform(-8, 8)
            points.append((x, y))
        draw.line(points, fill=rng.randint(20, 90), width=2)
    return image


def write_lines(image: Image.Image, seed: int, *, lines: int = 18, left: float = 0.1, top: float = 0.06, centred: bool = False) -> Image.Image:
    """Write pseudo-handwriting like a person does: words of loops, line by line from the left margin and from the top.

    The left margin is almost even, the lines end anywhere - or, ``centred``,
    every line is centred like a poem. ``left``/``top`` are shares of the page.
    """
    image = image.copy()
    draw = ImageDraw.Draw(image)
    rng = random.Random(seed)
    width, height = image.size
    pitch = 0.034 * height
    for line in range(lines):
        length = rng.uniform(0.45, 0.85) * width
        x = (width - length) / 2 if centred else left * width + rng.gauss(0, 0.006 * width)
        baseline, end = top * height + line * pitch, x + length
        while x < end:
            word_end = min(x + rng.uniform(0.04, 0.13) * width, end)
            points = []
            while x < word_end:
                points += [(x, baseline), (x + 2, baseline - rng.choice([6, 6, 7, 14]))]
                x += 5
            draw.line(points, fill=60, width=2)
            x += 0.02 * width
    return image


def shrunk_print(image: Image.Image, scale: float) -> Image.Image:
    """Simulate a printer that scales the page ("an Seite anpassen"): content ``scale`` times as large around the center.

    The paper keeps its size; what the shrink leaves free stays white.
    """
    centre_x, centre_y = image.size[0] / 2, image.size[1] / 2
    inverse = 1.0 / scale
    coefficients = (inverse, 0, centre_x - centre_x * inverse, 0, inverse, centre_y - centre_y * inverse)
    return image.transform(image.size, Image.Transform.AFFINE, coefficients, resample=Image.Resampling.BILINEAR, fillcolor=255)


def scan_image(
    image: Image.Image, *, tilt_deg: float = 0.0, shift_mm: tuple[float, float] = (0.0, 0.0), upside_down: bool = False, dpi: int = SCAN_DPI
) -> Image.Image:
    """Simulate the scanner: shift, tilt (counter-clockwise positive), optional 180°; paper outside stays white."""
    px_per_mm = dpi / 25.4
    shifted = image.transform(
        image.size, Image.Transform.AFFINE, (1, 0, -shift_mm[0] * px_per_mm, 0, 1, -shift_mm[1] * px_per_mm), fillcolor=255
    )
    tilted = shifted.rotate(tilt_deg, resample=Image.Resampling.BILINEAR, fillcolor=255)
    return tilted.rotate(180) if upside_down else tilted


def other_scanner(image: Image.Image) -> Image.Image:
    """The same sheet as another scanner sees it: 1 % larger, a little blurred, gray paper and weaker black."""
    larger = shrunk_print(image, 1.01)
    return larger.filter(ImageFilter.GaussianBlur(0.6)).point(lambda value: int(30 + value * 0.82))


def blank_image(dpi: int = SCAN_DPI) -> Image.Image:
    """An empty back side: white with faint scanner noise and a gray edge shadow at the top."""
    width, height = round(A4[0] / 72 * dpi), round(A4[1] / 72 * dpi)
    image = Image.effect_noise((width, height), 6).point(lambda value: min(255, 235 + value // 8))
    ImageDraw.Draw(image).rectangle((0, 0, width - 1, 3), fill=150)
    return image


def grid_image(*, written: bool, seed: int = 0, dpi: int = SCAN_DPI, tilt_deg: float = 0.0) -> Image.Image:
    """A Karopapier sheet (5 mm, light gray lines), empty or with scribbles."""
    width, height = round(A4[0] / 72 * dpi), round(A4[1] / 72 * dpi)
    image = Image.new("L", (width, height), 250)
    draw = ImageDraw.Draw(image)
    step = 5 * dpi / 25.4
    position = step
    while position < max(width, height):
        if position < height:
            draw.line((0, position, width, position), fill=170, width=1)
        if position < width:
            draw.line((position, 0, position, height), fill=170, width=1)
        position += step
    if written:
        image = scribble(image, seed, strokes=40)
    return image.rotate(tilt_deg, resample=Image.Resampling.BILINEAR, fillcolor=250) if tilt_deg else image


def image_pdf(path: Path, images: list[Image.Image], dpi: int = SCAN_DPI) -> Path:
    """Store scans as an image-only PDF, one page per image, page size = image size at ``dpi``."""
    document = fitz.open()
    for image in images:
        width, height = image.size[0] * 72 / dpi, image.size[1] * 72 / dpi
        page = document.new_page(width=width, height=height)
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        page.insert_image(page.rect, stream=buffer.getvalue())
    document.save(path)
    document.close()
    return path
