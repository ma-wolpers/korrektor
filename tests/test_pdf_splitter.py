from dataclasses import dataclass
from pathlib import Path

import fitz
import pytest
from bw_gui.files import FileAlreadyExistsError, FileLockedError

from korrektor.infrastructure.pdf import pdf_splitter as splitter_module
from korrektor.infrastructure.pdf.pdf_splitter import SplitWriteError, append_ranges, write_split_outputs


@dataclass(frozen=True)
class _Output:
    filename: str
    page_ranges: tuple[tuple[int, int], ...]


def _build_pdf(path: Path, page_count: int) -> None:
    document = fitz.open()
    for i in range(page_count):
        document.new_page(width=200, height=300).insert_text((20, 20), f"page {i + 1}")
    document.save(path)
    document.close()


@pytest.fixture
def source(tmp_path: Path):
    path = tmp_path / "combined.pdf"
    _build_pdf(path, page_count=6)
    document = fitz.open(path)
    yield document
    document.close()


def _page_texts(path: Path) -> list[str]:
    document = fitz.open(path)
    try:
        return [document.load_page(index).get_text().strip() for index in range(document.page_count)]
    finally:
        document.close()


def test_writes_one_file_per_output_with_its_pages(source, tmp_path: Path) -> None:
    created = write_split_outputs(
        source, [_Output("Anna.pdf", ((1, 3),)), _Output("Ben.pdf", ((4, 6),))], tmp_path / "out"
    )

    assert [path.name for path in created] == ["Anna.pdf", "Ben.pdf"]
    assert _page_texts(created[0]) == ["page 1", "page 2", "page 3"]
    assert _page_texts(created[1]) == ["page 4", "page 5", "page 6"]


def test_multi_range_output_keeps_given_order(source, tmp_path: Path) -> None:
    created = write_split_outputs(source, [_Output("Anna.pdf", ((2, 3), (6, 6)))], tmp_path / "out")

    assert _page_texts(created[0]) == ["page 2", "page 3", "page 6"]


def test_source_document_stays_open_and_unchanged(source, tmp_path: Path) -> None:
    write_split_outputs(source, [_Output("Anna.pdf", ((1, 6),))], tmp_path / "out")

    assert not source.is_closed
    assert source.page_count == 6


def test_rejects_existing_destination_and_writes_nothing(source, tmp_path: Path) -> None:
    output_dir = tmp_path / "out"
    output_dir.mkdir()
    (output_dir / "Anna.pdf").write_bytes(b"already here")

    with pytest.raises(FileAlreadyExistsError, match="Anna.pdf"):
        write_split_outputs(source, [_Output("Anna.pdf", ((1, 2),)), _Output("Ben.pdf", ((3, 4),))], output_dir)

    assert not (output_dir / "Ben.pdf").exists()
    assert (output_dir / "Anna.pdf").read_bytes() == b"already here"


@pytest.mark.parametrize(
    "outputs, message",
    [
        ([_Output("Anna.pdf", ((1, 2),)), _Output("anna.PDF", ((3, 4),))], "Doppelter"),
        ([_Output("Anna.pdf", ())], "Keine Seiten"),
        ([_Output("Anna.pdf", ((5, 7),))], "Ungültiger Seitenbereich"),
        ([_Output("Anna.pdf", ((0, 2),))], "Ungültiger Seitenbereich"),
    ],
)
def test_invalid_outputs_raise_before_anything_is_written(source, tmp_path: Path, outputs, message) -> None:
    output_dir = tmp_path / "out"

    with pytest.raises(ValueError, match=message):
        write_split_outputs(source, outputs, output_dir)

    assert not output_dir.exists() or list(output_dir.iterdir()) == []


def test_rolls_back_all_files_on_mid_run_failure(source, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    output_dir = tmp_path / "out"
    real_open = fitz.open
    calls = {"n": 0}

    def _flaky_open(*args, **kwargs):
        if not args and not kwargs:
            calls["n"] += 1
            if calls["n"] == 3:
                raise RuntimeError("simulated failure")
        return real_open(*args, **kwargs)

    monkeypatch.setattr(fitz, "open", _flaky_open)

    with pytest.raises(SplitWriteError) as excinfo:
        write_split_outputs(
            source, [_Output("A.pdf", ((1, 2),)), _Output("B.pdf", ((3, 4),)), _Output("C.pdf", ((5, 6),))], output_dir
        )

    assert str(excinfo.value.cause) == "simulated failure"
    assert excinfo.value.leftover_files == []
    assert list(output_dir.glob("*.pdf")) == []


def _fail_save_for(monkeypatch: pytest.MonkeyPatch, name: str, error: Exception) -> None:
    """Let the splitter's `save_pdf` raise ``error`` for the output called ``name``; others are written for real."""
    real_save = splitter_module.save_pdf

    def _save(document, target, **kwargs):
        if Path(target).name == name:
            raise error
        return real_save(document, target, **kwargs)

    monkeypatch.setattr(splitter_module, "save_pdf", _save)


def test_failed_write_leaves_no_file_behind(source, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Atomic writes: a failed output leaves no half file and no hidden temp; earlier outputs are rolled back."""
    output_dir = tmp_path / "out"
    _fail_save_for(monkeypatch, "B.pdf", OSError("disk full"))

    with pytest.raises(SplitWriteError):
        write_split_outputs(source, [_Output("A.pdf", ((1, 2),)), _Output("B.pdf", ((3, 4),))], output_dir)

    assert list(output_dir.iterdir()) == []


def test_file_appearing_after_the_preflight_is_neither_overwritten_nor_deleted(
    source, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REFUSE per file: someone else's ``B.pdf`` created after the check stays as it is; only ``A.pdf`` is rolled back."""
    output_dir = tmp_path / "out"
    real_save = splitter_module.save_pdf

    def _someone_creates_b_first(document, target, **kwargs):
        if Path(target).name == "B.pdf":
            Path(target).write_bytes(b"fremd")
        return real_save(document, target, **kwargs)

    monkeypatch.setattr(splitter_module, "save_pdf", _someone_creates_b_first)

    with pytest.raises(SplitWriteError) as excinfo:
        write_split_outputs(source, [_Output("A.pdf", ((1, 2),)), _Output("B.pdf", ((3, 4),))], output_dir)

    assert isinstance(excinfo.value.cause, FileAlreadyExistsError)
    assert excinfo.value.leftover_files == []
    assert sorted(path.name for path in output_dir.iterdir()) == ["B.pdf"]
    assert (output_dir / "B.pdf").read_bytes() == b"fremd"


def test_files_that_cannot_be_removed_are_reported(source, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    output_dir = tmp_path / "out"
    real_delete = splitter_module.delete_file
    _fail_save_for(monkeypatch, "B.pdf", OSError("disk full"))

    def _locked_delete(path, **kwargs):
        if Path(path).name == "A.pdf":
            raise FileLockedError("locked", path=Path(path))
        return real_delete(path, **kwargs)

    monkeypatch.setattr(splitter_module, "delete_file", _locked_delete)

    with pytest.raises(SplitWriteError) as excinfo:
        write_split_outputs(source, [_Output("A.pdf", ((1, 2),)), _Output("B.pdf", ((3, 4),))], output_dir)

    assert [path.name for path in excinfo.value.leftover_files] == ["A.pdf"]



def test_writes_into_subfolders_one_per_exam(source, tmp_path: Path) -> None:
    created = write_split_outputs(
        source, [_Output("10a/Anna.pdf", ((1, 3),)), _Output("10b/Anna.pdf", ((4, 6),))], tmp_path / "out"
    )

    assert created == [tmp_path / "out" / "10a" / "Anna.pdf", tmp_path / "out" / "10b" / "Anna.pdf"]
    assert _page_texts(created[1]) == ["page 4", "page 5", "page 6"]


@pytest.mark.parametrize("filename", ["../Anna.pdf", "a/b/Anna.pdf", "C:/Anna.pdf", "/Anna.pdf", "./Anna.pdf"])
def test_rejects_paths_outside_one_subfolder(source, tmp_path: Path, filename: str) -> None:
    with pytest.raises(ValueError, match="Ungültiger Ziel-Pfad"):
        write_split_outputs(source, [_Output(filename, ((1, 2),))], tmp_path / "out")


def test_existing_file_in_a_subfolder_blocks_everything(source, tmp_path: Path) -> None:
    output_dir = tmp_path / "out"
    (output_dir / "10b").mkdir(parents=True)
    (output_dir / "10b" / "Ben.pdf").write_bytes(b"already here")

    with pytest.raises(FileAlreadyExistsError, match="10b/Ben.pdf"):
        write_split_outputs(source, [_Output("10a/Anna.pdf", ((1, 2),)), _Output("10b/Ben.pdf", ((3, 4),))], output_dir)

    assert not (output_dir / "10a").exists()


def test_rollback_removes_created_subfolders_but_keeps_existing_ones(
    source, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    output_dir = tmp_path / "out"
    (output_dir / "10a").mkdir(parents=True)
    _fail_save_for(monkeypatch, "Ben.pdf", OSError("disk full"))

    with pytest.raises(SplitWriteError):
        write_split_outputs(
            source,
            [_Output("10a/Anna.pdf", ((1, 2),)), _Output("10b/Cem.pdf", ((3, 4),)), _Output("10c/Ben.pdf", ((5, 6),))],
            output_dir,
        )

    assert sorted(path.name for path in output_dir.iterdir()) == ["10a"]
    assert list((output_dir / "10a").iterdir()) == []


def test_append_ranges_keeps_the_original_pages_with_their_marks(source, tmp_path):
    original = tmp_path / "Anna.pdf"
    _build_pdf(original, page_count=2)
    marked = fitz.open(original)
    marked[0].add_freetext_annot(fitz.Rect(10, 40, 90, 60), "mark")
    marked.saveIncr()
    marked.close()
    before = original.read_bytes()

    assert append_ranges(source, ((3, 3), (5, 6)), original, tmp_path / "new.pdf") == 5

    result = fitz.open(tmp_path / "new.pdf")
    texts = [page.get_text().strip().splitlines()[0] for page in result]
    assert texts == ["page 1", "page 2", "page 3", "page 5", "page 6"] and len(list(result[0].annots())) == 1
    result.close()
    assert original.read_bytes() == before
