from pathlib import Path

import fitz
import pytest

from korrektor.infrastructure.pdf.pdf_document_writer import (
    KORREKTOR_STATS_PAGE_MARKER,
    append_marked_stats_page,
    flatten_annotations,
    read_trailing_page_bytes,
    read_trailing_page_marker,
    remove_trailing_page,
    rewrite_pdf_atomically,
    stamp_marked_stats_page,
    write_pdf_copy_atomically,
)


def _build_pdf(path: Path, page_count: int) -> None:
    document = fitz.open()
    for _ in range(page_count):
        document.new_page(width=200, height=300)
    document.save(path)
    document.close()


def _one_page_pdf_bytes(text: str = "stats") -> bytes:
    document = fitz.open()
    page = document.new_page(width=200, height=300)
    page.insert_text((20, 20), text)
    data = document.tobytes()
    document.close()
    return data


def _saved_and_reopened(document: fitz.Document, path: Path) -> fitz.Document:
    """Flattened content is only reliable in the saved file (`flatten_annotations`)."""
    document.save(path, garbage=4, deflate=True)
    document.close()
    return fitz.open(path)


def test_flatten_turns_comments_and_fields_into_page_content_exactly_once(tmp_path: Path) -> None:
    document = fitz.open()
    page = document.new_page(width=300, height=240)
    page.add_freetext_annot(fitz.Rect(50, 20, 250, 50), "Kommentar")
    widget = fitz.Widget()
    widget.rect = fitz.Rect(50, 140, 250, 170)
    widget.field_name = "feld"
    widget.field_type = fitz.PDF_WIDGET_TYPE_TEXT
    widget.field_value = "Formularwert"
    page.add_widget(widget)

    flatten_annotations(document)

    flattened = _saved_and_reopened(document, tmp_path / "flat.pdf")
    page = flattened.load_page(0)
    assert list(page.annots()) == []
    assert list(page.widgets()) == []
    assert not flattened.is_form_pdf
    assert page.get_text().split() == ["Kommentar", "Formularwert"]
    flattened.close()


def test_flatten_removes_stats_marker_instead_of_printing_its_note_icon(tmp_path: Path) -> None:
    blank = fitz.open()
    blank.new_page(width=200, height=300)
    document = fitz.open()
    document.new_page(width=200, height=300)
    stamp_marked_stats_page(document, blank.tobytes(), replace_existing=False)
    blank.close()

    flatten_annotations(document)

    flattened = _saved_and_reopened(document, tmp_path / "flat.pdf")
    samples = flattened.load_page(1).get_pixmap(alpha=False).samples
    flattened.close()
    assert set(samples) == {255}


def test_flatten_keeps_links_clickable(tmp_path: Path) -> None:
    source_path = tmp_path / "source.pdf"
    document = fitz.open()
    page = document.new_page(width=300, height=240)
    page.insert_link({"kind": fitz.LINK_URI, "from": fitz.Rect(50, 180, 200, 200), "uri": "https://example.org"})
    document.save(source_path)
    document.close()

    document = fitz.open(source_path)
    flatten_annotations(document)

    flattened = _saved_and_reopened(document, tmp_path / "flat.pdf")
    links = flattened.load_page(0).get_links()
    flattened.close()
    assert [link["uri"] for link in links] == ["https://example.org"]


def test_rewrite_pdf_atomically_applies_mutation(tmp_path: Path) -> None:
    pdf_path = tmp_path / "exam.pdf"
    _build_pdf(pdf_path, page_count=2)

    rewrite_pdf_atomically(pdf_path, lambda document: document.new_page(width=200, height=300))

    document = fitz.open(pdf_path)
    try:
        assert document.page_count == 3
    finally:
        document.close()


def test_rewrite_pdf_atomically_leaves_original_untouched_on_error(tmp_path: Path) -> None:
    pdf_path = tmp_path / "exam.pdf"
    _build_pdf(pdf_path, page_count=2)

    def _failing_mutate(document: fitz.Document) -> None:
        document.new_page(width=200, height=300)
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        rewrite_pdf_atomically(pdf_path, _failing_mutate)

    document = fitz.open(pdf_path)
    try:
        assert document.page_count == 2
    finally:
        document.close()
    assert [path.name for path in tmp_path.iterdir()] == ["exam.pdf"]  # no temp file left


def test_rewrite_pdf_atomically_closes_document_before_replace_no_stale_handle(tmp_path: Path) -> None:
    """Windows-relevant: a second rewrite on the same file must succeed immediately afterwards -
    if the first call left a handle open, os.replace (or this second open) would fail/lock."""
    pdf_path = tmp_path / "exam.pdf"
    _build_pdf(pdf_path, page_count=1)

    rewrite_pdf_atomically(pdf_path, lambda document: document.new_page(width=200, height=300))
    rewrite_pdf_atomically(pdf_path, lambda document: document.new_page(width=200, height=300))

    document = fitz.open(pdf_path)
    try:
        assert document.page_count == 3
    finally:
        document.close()


def test_read_trailing_page_bytes_extracts_last_page_only(tmp_path: Path) -> None:
    pdf_path = tmp_path / "exam.pdf"
    document = fitz.open()
    document.new_page(width=200, height=300).insert_text((20, 20), "first")
    document.new_page(width=200, height=300).insert_text((20, 20), "last")
    document.save(pdf_path)
    document.close()

    extracted = read_trailing_page_bytes(pdf_path)
    assert extracted is not None

    check = fitz.open(stream=extracted, filetype="pdf")
    try:
        assert check.page_count == 1
        assert "last" in check.load_page(0).get_text()
    finally:
        check.close()


def test_read_trailing_page_marker_none_when_absent(tmp_path: Path) -> None:
    pdf_path = tmp_path / "exam.pdf"
    _build_pdf(pdf_path, page_count=1)

    assert read_trailing_page_marker(pdf_path) is None


def test_append_marked_stats_page_grows_page_count_and_stamps(tmp_path: Path) -> None:
    pdf_path = tmp_path / "exam.pdf"
    _build_pdf(pdf_path, page_count=2)

    append_marked_stats_page(pdf_path, _one_page_pdf_bytes("v1"), replace_existing=False)

    document = fitz.open(pdf_path)
    try:
        assert document.page_count == 3
        assert "v1" in document.load_page(2).get_text()
    finally:
        document.close()
    assert read_trailing_page_marker(pdf_path) == KORREKTOR_STATS_PAGE_MARKER


def test_append_marked_stats_page_replace_existing_keeps_page_count(tmp_path: Path) -> None:
    pdf_path = tmp_path / "exam.pdf"
    _build_pdf(pdf_path, page_count=2)
    append_marked_stats_page(pdf_path, _one_page_pdf_bytes("v1"), replace_existing=False)

    append_marked_stats_page(pdf_path, _one_page_pdf_bytes("v2"), replace_existing=True)

    document = fitz.open(pdf_path)
    try:
        assert document.page_count == 3
        text = document.load_page(2).get_text()
        assert "v2" in text
        assert "v1" not in text
    finally:
        document.close()
    assert read_trailing_page_marker(pdf_path) == KORREKTOR_STATS_PAGE_MARKER


def test_write_pdf_copy_atomically_copies_without_touching_source(tmp_path: Path) -> None:
    source_path = tmp_path / "exam.pdf"
    destination_path = tmp_path / "export" / "Alice.pdf"
    _build_pdf(source_path, page_count=2)
    source_bytes_before = source_path.read_bytes()

    write_pdf_copy_atomically(source_path, destination_path)

    assert destination_path.exists()
    document = fitz.open(destination_path)
    try:
        assert document.page_count == 2
    finally:
        document.close()
    assert source_path.read_bytes() == source_bytes_before


def test_write_pdf_copy_atomically_applies_mutation_to_the_copy_only(tmp_path: Path) -> None:
    source_path = tmp_path / "exam.pdf"
    destination_path = tmp_path / "Alice.pdf"
    _build_pdf(source_path, page_count=1)

    write_pdf_copy_atomically(
        source_path, destination_path, mutate=lambda document: document.new_page(width=200, height=300)
    )

    document = fitz.open(destination_path)
    try:
        assert document.page_count == 2
    finally:
        document.close()
    source_document = fitz.open(source_path)
    try:
        assert source_document.page_count == 1
    finally:
        source_document.close()


def test_write_pdf_copy_atomically_leaves_no_destination_or_temp_file_on_mutation_error(tmp_path: Path) -> None:
    source_path = tmp_path / "exam.pdf"
    destination_path = tmp_path / "Alice.pdf"
    _build_pdf(source_path, page_count=1)

    def _failing_mutate(document: fitz.Document) -> None:
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        write_pdf_copy_atomically(source_path, destination_path, mutate=_failing_mutate)

    assert not destination_path.exists()
    assert not [path for path in tmp_path.iterdir() if ".tmp" in path.name]


def test_write_pdf_copy_atomically_does_not_overwrite_destination_on_mutation_error(tmp_path: Path) -> None:
    """A pre-existing destination file (e.g. from a prior successful export) must survive a failed re-export."""
    source_path = tmp_path / "exam.pdf"
    destination_path = tmp_path / "Alice.pdf"
    _build_pdf(source_path, page_count=1)
    _build_pdf(destination_path, page_count=5)

    def _failing_mutate(document: fitz.Document) -> None:
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        write_pdf_copy_atomically(source_path, destination_path, mutate=_failing_mutate)

    document = fitz.open(destination_path)
    try:
        assert document.page_count == 5
    finally:
        document.close()


def test_stamp_marked_stats_page_replace_existing_swaps_last_page(tmp_path: Path) -> None:
    document = fitz.open()
    document.new_page(width=200, height=300).insert_text((20, 20), "body")
    document.new_page(width=200, height=300).insert_text((20, 20), "v1")

    stamp_marked_stats_page(document, _one_page_pdf_bytes("v2"), replace_existing=True)

    assert document.page_count == 2
    text = document.load_page(1).get_text()
    assert "v2" in text
    assert "v1" not in text
    document.close()


def test_remove_trailing_page(tmp_path: Path) -> None:
    pdf_path = tmp_path / "exam.pdf"
    _build_pdf(pdf_path, page_count=2)
    append_marked_stats_page(pdf_path, _one_page_pdf_bytes(), replace_existing=False)

    remove_trailing_page(pdf_path)

    document = fitz.open(pdf_path)
    try:
        assert document.page_count == 2
    finally:
        document.close()
    assert read_trailing_page_marker(pdf_path) is None
