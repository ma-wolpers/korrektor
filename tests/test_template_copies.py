"""`template_copies`: the printed exam PDF is copied into the exam folder once, by content, and never half (synthetic files)."""

from __future__ import annotations

import hashlib

import pytest
from catalog_fixtures import catalog_data

from korrektor.core.domain.catalog_link import CatalogLink
from korrektor.core.domain.print_layout import VARIANT_TASK, template_name
from korrektor.core.domain.validation import TemplateCopyError
from korrektor.infrastructure.repositories.template_copies import store_template_copies


def _link(source, name):
    return CatalogLink("C:/x/Klausur.kbw", "2026-12-30T10:00:00Z", catalog_data(), template_sources={name: str(source)})


def _pdf(tmp_path, content=b"%PDF-1.7 leer"):
    source = tmp_path / "blattwerk" / "Klausur.pdf"
    source.parent.mkdir(exist_ok=True)
    source.write_bytes(content)
    return source, template_name(hashlib.sha256(content).hexdigest(), VARIANT_TASK)


def test_the_copy_lands_under_its_name_and_the_link_forgets_where_it_came_from(tmp_path):
    source, name = _pdf(tmp_path)
    folder = tmp_path / "Klausur"
    link = _link(source, name)
    stored = store_template_copies(folder, link)
    assert (folder / name).read_bytes() == source.read_bytes()
    assert stored.template_sources == {} and stored == link  # pending copies are no part of the link's identity
    assert "template_sources" not in str(stored.to_dict())


def test_an_existing_copy_is_kept_and_nothing_pending_is_a_no_op(tmp_path):
    source, name = _pdf(tmp_path)
    folder = tmp_path / "Klausur"
    store_template_copies(folder, _link(source, name))
    source.unlink()  # the same content is there already: the source is not needed again
    store_template_copies(folder, _link(source, name))
    plain = CatalogLink("C:/x/Klausur.kbw", "t", catalog_data())
    assert store_template_copies(folder, plain) is plain and store_template_copies(folder, None) is None


def test_a_source_changed_since_reading_leaves_no_copy(tmp_path):
    source, name = _pdf(tmp_path)
    source.write_bytes(b"%PDF-1.7 neu exportiert")
    folder = tmp_path / "Klausur"
    with pytest.raises(TemplateCopyError, match="neu einlesen"):
        store_template_copies(folder, _link(source, name))
    assert not (folder / name).exists()


def test_a_missing_source_is_a_template_copy_error(tmp_path):
    _, name = _pdf(tmp_path)
    with pytest.raises(TemplateCopyError, match="Vorlage"):
        store_template_copies(tmp_path / "Klausur", _link(tmp_path / "fehlt.pdf", name))
