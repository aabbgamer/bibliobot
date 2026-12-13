"""Biblioteca: busca, metadados, cache de texto e downloads verificados."""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
import re
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path

import httpx

from nucleo import textkit
from nucleo.openaccess import Paper, open_access
from nucleo.sources.gutenberg import GBook, Gutendex, SearchPage
from nucleo.sources.openlibrary import OpenLibrary, Work
from nucleo.storage import Downloaded, DownloadError, verified_download

from ..config import Config
from ..db import Database

log = logging.getLogger(__name__)

FORMATS = {"epub": "EPUB", "mobi": "Kindle (MOBI)", "txt": "Texto (TXT)"}


class NotAllowed(RuntimeError):
    """O livro não pode ser baixado (direitos autorais ou regra local)."""


@dataclass
class BookText:
    key: str
    text: str
    pages: list[tuple[int, int]]
    language: str

    @property
    def total(self) -> int:
        return len(self.pages)

    def page(self, index: int) -> str:
        index = max(0, min(index, self.total - 1))
        a, b = self.pages[index]
        return self.text[a:b].strip()

    def page_of(self, offset: int) -> int:
        return textkit.page_of_offset(self.pages, offset)


class Library:
    def __init__(self, config: Config, db: Database, client: httpx.AsyncClient):
        self.config = config
        self.db = db
        self.client = client
        self.gutendex = Gutendex(client, config.gutendex_url)
        self.openlibrary = OpenLibrary(client, config.openlibrary_url)
        self._texts: OrderedDict[str, BookText] = OrderedDict()
        self._locks: dict[str, asyncio.Lock] = {}
        config.books_dir.mkdir(parents=True, exist_ok=True)
        config.files_dir.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------ metadados
    def remember_gbook(self, book: GBook) -> None:
        self.db.save_book(
            book.key, "gutenberg", book.title, book.author_names,
            languages=book.languages, subjects=book.subjects, cover_url=book.cover_url,
            pd_br=book.public_domain_in(self.config.public_domain_years),
            payload={
                "id": book.id, "title": book.title, "copyright": book.copyright, "formats": book.formats,
                "authors": [{"name": a.name, "birth_year": a.birth_year, "death_year": a.death_year} for a in book.authors],
                "subjects": list(book.subjects), "bookshelves": list(book.bookshelves),
                "languages": list(book.languages), "download_count": book.download_count,
            },
        )

    def remember_work(self, work: Work) -> None:
        self.db.save_book(
            work.key, "openlibrary", work.title, work.author_names,
            languages=work.languages, subjects=work.subjects, cover_url=work.cover_url,
            payload={
                "olid": work.olid, "title": work.title, "authors": list(work.authors), "year": work.year,
                "isbns": list(work.isbns), "cover_id": work.cover_id, "subjects": list(work.subjects),
                "ebook_access": work.ebook_access, "ia": list(work.ia), "pages": work.pages,
                "languages": list(work.languages), "rating": work.rating,
            },
        )

    def gbook(self, key: str) -> GBook | None:
        payload = self.db.book_payload(key)
        if not payload or not key.startswith("g"):
            return None
        return GBook.from_api(payload)

    def work(self, key: str) -> Work | None:
        payload = self.db.book_payload(key)
        if not payload or not key.startswith("o"):
            return None
        return Work(
            olid=payload["olid"], title=payload["title"], authors=tuple(payload.get("authors") or ()),
            year=payload.get("year"), isbns=tuple(payload.get("isbns") or ()), cover_id=payload.get("cover_id"),
            subjects=tuple(payload.get("subjects") or ()), ebook_access=payload.get("ebook_access") or "no_ebook",
            ia=tuple(payload.get("ia") or ()), pages=payload.get("pages"),
            languages=tuple(payload.get("languages") or ()), rating=payload.get("rating"),
        )

    async def fetch_gbook(self, key: str) -> GBook | None:
        if book := self.gbook(key):
            return book
        m = re.fullmatch(r"g(\d+)", key)
        if not m:
            return None
        book = await self.gutendex.get(int(m.group(1)))
        if book:
            self.remember_gbook(book)
        return book

    # ------------------------------------------------------------------ busca
    async def search_free(self, query: str | None, languages: list[str], page: int = 1, topic: str | None = None) -> SearchPage:
        result = await self.gutendex.search(query, languages=languages or None, page=page, topic=topic)
        for b in result.results:
            self.remember_gbook(b)
        return result

    async def search_catalogue(self, query: str, limit: int = 3) -> list[Work]:
        try:
            works = await self.openlibrary.search(query, limit=limit)
        except httpx.HTTPError as error:
            log.warning("Open Library indisponível: %s", error)
            return []
        for w in works:
            self.remember_work(w)
        return works

    async def lookup_isbn(self, isbn13: str) -> Work | None:
        work = await self.openlibrary.by_isbn(isbn13)
        if work:
            self.remember_work(work)
        return work

    async def similar(self, key: str, languages: list[str]) -> list[tuple[str, str, str]]:
        """(key, título, autor) de livros parecidos."""
        out: list[tuple[str, str, str]] = []
        if gb := self.gbook(key):
            topics = [s.split(" -- ")[0] for s in gb.subjects] + [b.replace("Browsing: ", "") for b in gb.bookshelves]
            for topic in topics[:3]:
                page = await self.search_free(None, languages, topic=topic)
                out += [(b.key, b.title, b.author_names) for b in page.results if b.key != key]
                if len(out) >= 6:
                    break
        elif w := self.work(key):
            for subject in w.subjects[:2]:
                works = await self.openlibrary.by_subject(subject)
                for x in works:
                    self.remember_work(x)
                out += [(x.key, x.title, x.author_names) for x in works if x.key != key]
                if len(out) >= 6:
                    break
        seen, unique = set(), []
        for item in out:
            if item[0] not in seen:
                seen.add(item[0])
                unique.append(item)
        return unique[:6]

    # ------------------------------------------------------------------ regras
    def can_download(self, book: GBook) -> tuple[bool, str]:
        if book.copyright is not False:
            return False, "Este livro não está em domínio público no Project Gutenberg."
        pd = book.public_domain_in(self.config.public_domain_years)
        if pd is False:
            return False, (
                f"Está em domínio público nos EUA, mas algum autor morreu há menos de "
                f"{self.config.public_domain_years} anos, então no Brasil ainda pode ter direitos autorais."
            )
        if pd is None and self.config.strict_public_domain and book.authors:
            return False, "Não sei o ano de morte de todos os autores, então não dá para confirmar o domínio público no Brasil."
        return True, ""

    # ------------------------------------------------------------------ texto
    def _text_path(self, key: str) -> Path:
        return self.config.books_dir / f"{key}.txt"

    def cached_text_keys(self) -> list[str]:
        return sorted(p.stem for p in self.config.books_dir.glob("g*.txt"))

    async def text(self, key: str) -> BookText:
        if key in self._texts:
            self._texts.move_to_end(key)
            return self._texts[key]
        lock = self._locks.setdefault(key, asyncio.Lock())
        async with lock:
            if key in self._texts:
                return self._texts[key]
            path = self._text_path(key)
            if not path.exists():
                book = await self.fetch_gbook(key)
                if not book:
                    raise NotAllowed("Livro não encontrado no Project Gutenberg.")
                ok, why = self.can_download(book)
                if not ok:
                    raise NotAllowed(why)
                if not book.text_url:
                    raise NotAllowed("Este livro não tem versão em texto para leitura no chat.")
                staging = self.config.books_dir / "_raw"
                got = await verified_download(
                    self.client, book.text_url, staging, name=f"{key}.raw.txt", kind="txt",
                    max_bytes=self.config.max_file_mb << 20,
                )
                try:
                    raw = got.path.read_bytes().decode("utf-8", "replace")
                    cleaned = textkit.clean_gutenberg(raw)
                    tmp = path.with_suffix(".tmp")
                    tmp.write_text(cleaned, encoding="utf-8")
                    tmp.replace(path)
                finally:
                    got.path.unlink(missing_ok=True)
            text = path.read_text(encoding="utf-8")
            bt = BookText(key, text, textkit.paginate(text, self.config.page_size), textkit.guess_language(text))
            self._texts[key] = bt
            while len(self._texts) > 24:
                self._texts.popitem(last=False)
            return bt

    # ------------------------------------------------------------------ arquivos
    async def download(self, book: GBook, fmt: str) -> Downloaded:
        ok, why = self.can_download(book)
        if not ok:
            raise NotAllowed(why)
        url = {"epub": book.epub_url, "mobi": book.mobi_url, "txt": book.text_url}.get(fmt)
        if not url:
            raise NotAllowed(f"Não há versão {FORMATS.get(fmt, fmt)} deste livro.")
        name = f"{textkit.strip_accents(book.title)[:80]} - {textkit.strip_accents(book.author_names)[:40]}.{fmt}"
        name = re.sub(r'[\\/:*?"<>|]+', " ", name)
        directory = self.config.files_dir / book.key
        return await verified_download(
            self.client, url, directory, name=name, kind=fmt, max_bytes=self.config.max_file_mb << 20,
        )

    async def paper(self, query: str) -> Paper | None:
        return await open_access(query)

    async def download_paper(self, paper: Paper) -> Downloaded:
        name = re.sub(r'[\\/:*?"<>|]+', " ", f"{paper.year} {paper.title}".strip())[:120] + ".pdf"
        return await verified_download(
            self.client, paper.pdf_url, self.config.files_dir / "papers", name=name, kind="pdf",
            max_bytes=self.config.max_file_mb << 20,
        )

    async def cover(self, url: str) -> bytes | None:
        try:
            r = await self.client.get(url, follow_redirects=True, timeout=15)
            if r.status_code == 200 and r.content[:2] == b"\xff\xd8":
                return r.content
        except httpx.HTTPError:
            pass
        return None

    def today(self, tz: str) -> dt.date:
        from zoneinfo import ZoneInfo
        try:
            return dt.datetime.now(ZoneInfo(tz)).date()
        except Exception:
            return dt.date.today()


__all__ = ["Library", "BookText", "NotAllowed", "DownloadError", "FORMATS"]
