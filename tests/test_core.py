"""Núcleo (nucleo): ISBN, armazenamento verificado, fontes e texto."""

from __future__ import annotations

import datetime as dt
import hashlib
from pathlib import Path

import httpx
import pytest

from nucleo import isbn, storage, textkit
from nucleo.openaccess import looks_like_paper_id, oa_landing, open_access
from nucleo.sources.gutenberg import Author, GBook, Gutendex
from nucleo.sources.openlibrary import OpenLibrary
from fake_web import BOOK_TEXT, BOOKS, EPUB, PDF


# --------------------------------------------------------------------------- ISBN
def test_isbn_conversions():
    assert isbn.canonical_isbn("85-359-0277-5") == "9788535902778"
    assert isbn.canonical_isbn("978-85-359-0277-8") == "9788535902778"
    assert isbn.canonical_isbn("9788535902779") is None          # dígito errado
    assert isbn.canonical_isbn("080442957x") == "9780804429573"   # x minúsculo (caso do Biblio 0.3.1)
    assert isbn.to_isbn10("9788535902778") == "8535902775"
    assert isbn.to_isbn10("9791032305690") is None
    assert isbn.find_isbns("Meu livro: ISBN 978-85-359-0277-8, outro 0-8044-2957-X") == ["9788535902778", "9780804429573"]
    assert isbn.isbn_from_ean("9788535902778") == "9788535902778"
    assert isbn.isbn_from_ean("7891234567895") is None           # EAN de produto, não de livro


# --------------------------------------------------------------------------- armazenamento
async def _download(tmp_path, body, **kw):
    transport = httpx.MockTransport(lambda r: httpx.Response(200, content=body, headers={"Content-Length": str(len(body))}))
    async with httpx.AsyncClient(transport=transport) as c:
        return await storage.verified_download(c, "https://x.test/f", tmp_path, **kw)


async def test_verified_download_publishes_and_preserves_existing(tmp_path: Path):
    (tmp_path / "livro.epub").write_bytes(b"existente")
    got = await _download(tmp_path, EPUB, name="livro.epub", kind="epub", expected_md5=hashlib.md5(EPUB).hexdigest())
    assert got.path.name.startswith("livro (") and got.path.read_bytes() == EPUB
    assert (tmp_path / "livro.epub").read_bytes() == b"existente"
    assert not list(tmp_path.glob(".biblio-*"))      # nenhum temporário sobra


@pytest.mark.parametrize("kw, body", [
    ({"kind": "epub"}, b"<html>not an epub</html>"),
    ({"kind": "pdf"}, b"oi"),
    ({"expected_md5": "0" * 32}, EPUB),
    ({"max_bytes": 10}, EPUB),
])
async def test_verified_download_rejects(tmp_path: Path, kw, body):
    with pytest.raises(storage.DownloadError):
        await _download(tmp_path, body, name="x.bin", **kw)
    assert list(tmp_path.iterdir()) == []


def test_publish_never_overwrites(tmp_path: Path):
    temp = tmp_path / ".tmp"
    temp.write_bytes(b"dados")
    (tmp_path / "a.txt").write_bytes(b"velho")
    out = storage.publish_download(temp, tmp_path, "a.txt", "abcdef1234")
    assert Path(out).name == "a (abcdef12).txt" and Path(out).read_bytes() == b"dados"
    assert (tmp_path / "a.txt").read_bytes() == b"velho"


def test_biblio_is_the_original_untouched():
    import sys

    import biblio_cli
    from biblio_cli._vendor import folio

    import bot.app  # noqa: F401  (carrega o bot inteiro)

    # As funções vêm do pacote do Biblio, não de uma cópia.
    assert storage.publish_download is folio.publish_download and storage.safe_name is folio.safe_name
    assert Path(folio.__file__).is_relative_to(Path(biblio_cli.__file__).parent)
    # Nada do Anna's Archive é carregado pelo bot.
    loaded = set(sys.modules)
    assert not {"anna", "biblio_cli.catalogue", "biblio_cli.downloads", "biblio_cli.cli"} & loaded


def test_safe_name():
    assert storage.safe_name("../../etc/.passwd", "md5") == "passwd"
    assert storage.safe_name("a\x1bb.epub", "m") == "ab.epub"


# --------------------------------------------------------------------------- fontes
def test_gbook_public_domain_rules():
    today = dt.date(2026, 12, 12)
    old = GBook.from_api(BOOKS[0])
    assert old.key == "g1001" and old.author_names == "Lucas Andrade"
    assert old.public_domain_in(70, today) is True
    assert GBook.from_api(BOOKS[6]).public_domain_in(70, today) is False   # morreu em 1980
    assert GBook.from_api(BOOKS[7]).public_domain_in(70, today) is None
    # Lei 9.610/98: protegido por 70 anos contados de 1º de janeiro do ano seguinte à morte.
    assert GBook(1, "x", (Author("A", None, 1956),)).public_domain_in(70, today) is False
    assert GBook(1, "x", (Author("A", None, 1955),)).public_domain_in(70, dt.date(2026, 1, 1)) is True


async def test_gutendex_and_openlibrary(client):
    g = Gutendex(client)
    page = await g.search("farol", languages=["pt"])
    assert [b.title for b in page.results] == ["O Farol das Marés"]
    assert page.results[0].epub_url.endswith(".epub3.images")
    assert (await g.get(1003)).title == "Memórias de um Relojoeiro"
    ol = OpenLibrary(client)
    works = await ol.search("romance")
    assert works[0].key == "oOL123W" and works[0].ebook_access == "borrowable"
    assert any("archive.org" in url for _, url in works[0].legal_links())
    w = await ol.by_isbn("9788535902778")
    assert w.olid == "OL999M" and w.ebook_access == "borrowable" and w.cover_id == 555


async def test_open_access():
    assert looks_like_paper_id("arXiv:2101.00001") and looks_like_paper_id("https://doi.org/10.1000/xyz")
    assert not looks_like_paper_id("Dom Casmurro")
    assert oa_landing("2101.00001") == "https://arxiv.org/abs/2101.00001"
    paper = await open_access("arXiv:2101.00001")
    assert paper.title == "Um Estudo Aberto sobre Faróis" and paper.year == "2021"
    assert paper.authors == ["Silva, Ana", "Costa, Bruno"] and paper.size == f"{len(PDF) >> 10} kB"
    assert await open_access("10.1000/fechado") is None


# --------------------------------------------------------------------------- texto
def test_clean_and_paginate():
    text = textkit.clean_gutenberg(BOOK_TEXT.decode())
    assert text.startswith("O FAROL DAS MARÉS") and "START OF" not in text and "Updated editions" not in text
    assert "Na vila de Pedra Alta, o inverno chegou cedo e trouxe" in text   # linhas desfeitas
    pages = textkit.paginate(text, 500)
    assert len(pages) > 5
    assert all(b - a <= 500 for a, b in pages)
    assert "".join(text[a:b] for a, b in pages).replace(" ", "").replace("\n", "") == text.replace(" ", "").replace("\n", "")


def test_xray_and_quotes():
    text = textkit.clean_gutenberg(BOOK_TEXT.decode())
    x = textkit.xray(text)
    assert x.language == "pt"
    assert x.words > 700
    names = [n for n, _ in x.characters]
    assert "Helena" in names and "Benedito" in names
    assert 0 <= x.readability <= 100
    assert len(x.emotional_arc) == 12
    assert x.emotional_arc[-1] > x.emotional_arc[0]          # a história termina mais luminosa
    assert x.dialogue_ratio > 0.05
    q = textkit.best_quote(text)
    assert q and 8 <= len(textkit.words(q)) <= 40
    assert textkit.sparkline([0, 1, 2]) == "▁▅█"
