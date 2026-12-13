"""Project Gutenberg via Gutendex (https://gutendex.com), só obras em domínio público."""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field

import httpx


@dataclass(frozen=True)
class Author:
    name: str
    birth_year: int | None = None
    death_year: int | None = None

    @property
    def display(self) -> str:
        """'Assis, Machado de' -> 'Machado de Assis'."""
        name = re.sub(r"\s*\(.*?\)", "", self.name).strip()
        if name.count(",") == 1:
            last, first = (p.strip() for p in name.split(","))
            return f"{first} {last}".strip()
        return name


@dataclass(frozen=True)
class GBook:
    id: int
    title: str
    authors: tuple[Author, ...] = ()
    subjects: tuple[str, ...] = ()
    bookshelves: tuple[str, ...] = ()
    languages: tuple[str, ...] = ()
    copyright: bool | None = None
    formats: dict[str, str] = field(default_factory=dict)
    download_count: int = 0

    @property
    def key(self) -> str:
        return f"g{self.id}"

    @property
    def author_names(self) -> str:
        return ", ".join(a.display for a in self.authors) or "Autor desconhecido"

    @property
    def page_url(self) -> str:
        return f"https://www.gutenberg.org/ebooks/{self.id}"

    def _format(self, *prefixes: str) -> str | None:
        for prefix in prefixes:
            for mime, url in self.formats.items():
                if mime.startswith(prefix) and not url.endswith(".zip"):
                    return url
        return None

    @property
    def epub_url(self) -> str | None:
        return self._format("application/epub+zip")

    @property
    def mobi_url(self) -> str | None:
        return self._format("application/x-mobipocket-ebook")

    @property
    def text_url(self) -> str | None:
        return self._format("text/plain; charset=utf-8", "text/plain; charset=us-ascii", "text/plain")

    @property
    def cover_url(self) -> str | None:
        return self._format("image/jpeg")

    def public_domain_in(self, years_after_death: int = 70, today: dt.date | None = None) -> bool | None:
        """Domínio público pela regra "vida + N anos" (Brasil: 70, Lei 9.610/98 art. 41).

        True: todos os autores morreram há mais de N anos (conta a partir de 1º de
        janeiro do ano seguinte à morte). None: falta o ano de morte de alguém.
        Obra sem autor conhecido conta como None.
        """
        if self.copyright:
            return False
        if not self.authors:
            return None
        year = (today or dt.date.today()).year
        deaths = [a.death_year for a in self.authors]
        if any(d is None for d in deaths):
            return None
        return all(d + years_after_death < year for d in deaths)

    @classmethod
    def from_api(cls, data: dict) -> "GBook":
        return cls(
            id=int(data["id"]),
            title=(data.get("title") or "Sem título").strip(),
            authors=tuple(
                Author(a.get("name", ""), a.get("birth_year"), a.get("death_year"))
                for a in data.get("authors") or []
            ),
            subjects=tuple(data.get("subjects") or ()),
            bookshelves=tuple(data.get("bookshelves") or ()),
            languages=tuple(data.get("languages") or ()),
            copyright=data.get("copyright"),
            formats=dict(data.get("formats") or {}),
            download_count=int(data.get("download_count") or 0),
        )


@dataclass(frozen=True)
class SearchPage:
    results: list[GBook]
    count: int
    has_next: bool


class Gutendex:
    def __init__(self, client: httpx.AsyncClient, base_url: str = "https://gutendex.com"):
        self.client = client
        self.base_url = base_url.rstrip("/")

    async def _get(self, params: dict) -> dict:
        r = await self.client.get(f"{self.base_url}/books/", params=params, follow_redirects=True, timeout=20)
        r.raise_for_status()
        return r.json()

    async def search(
        self,
        query: str | None = None,
        *,
        languages: list[str] | None = None,
        topic: str | None = None,
        page: int = 1,
        sort: str = "popular",
    ) -> SearchPage:
        params: dict = {"page": page, "sort": sort, "copyright": "false", "mime_type": "text/"}
        if query:
            params["search"] = query
        if languages:
            params["languages"] = ",".join(languages)
        if topic:
            params["topic"] = topic
        data = await self._get(params)
        books = [GBook.from_api(b) for b in data.get("results") or []]
        # Defesa extra: a API já filtra, mas um livro com copyright nunca passa.
        books = [b for b in books if b.copyright is False]
        return SearchPage(books, int(data.get("count") or 0), bool(data.get("next")))

    async def get(self, book_id: int) -> GBook | None:
        data = await self._get({"ids": str(book_id)})
        results = data.get("results") or []
        return GBook.from_api(results[0]) if results else None
