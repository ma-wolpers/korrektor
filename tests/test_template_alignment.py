"""Do the edited scans lie on the printed exam? (synthetic exam and scans only)"""

from __future__ import annotations

from pathlib import Path

import fitz

from korrektor.core.domain.models import StudentExam
from korrektor.infrastructure.imaging.template_alignment import OnPrintReport, check_on_print, places_of, template_pages
from tests.scan_fixtures import blank_image, image_pdf, render_gray, scan_image, scribble, shrunk_print, template_pdf


def _run(generator) -> OnPrintReport:
    try:
        while True:
            next(generator)
    except StopIteration as stop:
        return stop.value


def test_white_template_pages_are_no_grundseiten_and_places_count_the_others(tmp_path: Path):
    document = fitz.open(template_pdf(tmp_path / "t.pdf", pages=2))
    document.insert_page(1)  # a white page between the two
    document.save(tmp_path / "with_white.pdf")
    pages = template_pages(tmp_path / "with_white.pdf")
    assert [page.number for page in pages] == [1, 3] and places_of(pages) == {1: 1, 3: 2}


def test_only_pages_laid_onto_the_print_pass_and_gaps_are_skipped(tmp_path: Path):
    template = template_pdf(tmp_path / "vorlage.pdf", pages=2)
    document = fitz.open(template)
    written = [scribble(render_gray(document, number), seed=number) for number in (1, 2)]
    document.close()
    scans = {
        "gut.pdf": written,
        "verschoben.pdf": [written[0], scan_image(written[1], shift_mm=(5.0, 0.0))],
        "klein.pdf": [shrunk_print(written[0], 0.96), written[1]],
        "luecke.pdf": [written[1]],  # place 1 is missing in the scan
        "leer.pdf": [blank_image(), written[1]],
    }
    students = []
    for pdf, images in scans.items():
        missing = (1,) if pdf == "luecke.pdf" else ()
        student = StudentExam(student_id=pdf, display_name=pdf, pdf_filename=pdf, pdf_page_count=len(images), missing_pages=missing)
        students.append((student, image_pdf(tmp_path / pdf, images)))
    report = _run(check_on_print(students, template_pages(template), [1, 2]))
    assert report.on_print == ("gut.pdf", "luecke.pdf")
    assert dict(report.off) == {"verschoben.pdf": (2,), "klein.pdf": (1,), "leer.pdf": (1,)}
