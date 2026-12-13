"""Open Library (https://openlibrary.org): catálogo, capas, ISBN e empréstimo legal."""

from __future__ import annotations

import re
import urllib.parse
from dataclasses import dataclass

import httpx


@dataclass(frozen=True)
class Work:
    olid: str                      # OL45804W (obra) ou OL7353617M (edição)
    title: str
    authors: tuple[str, ...] = ()
    year: int | None = None
    isbns: tuple[str, ...] = ()
    cover_id: int | None = None
    subjects: tuple[str, ...] = ()
    ebook_access: str = "no_ebook"   # no_ebook | printdisabled | borrowable | public
    ia: tuple[str, ...] = ()
    pages: int | None = None
    languages: tuple[str, ...] = ()
    rating: float | None = None

    @property
    def key(self) -> str:
        return f"o{self.olid}"

    @property
    def url(self) -> str:
        kind = "works" if self.olid.endswith("W") else "books"
        return f"https://openlibrary.org/{kind}/{self.olid}"

    @property
    def cover_url(self) -> str | None:
        if self.cover_id:
            return f"https://covers.openlibrary.org/b/id/{self.cover_id}-L.jpg"
        if self.isbns:
            return f"https://covers.openlibrary.org/b/isbn/{self.isbns[0]}-L.jpg?default=false"
        return None

    @property
    def author_names(self) -> str:
        return ", ".join(self.authors) or "Autor desconhecido"

    def legal_links(self) -> list[tuple[str, str]]:
        """Onde conseguir o livro legalmente."""
        q = urllib.parse.quote_plus(self.isbns[0] if self.isbns else f"{self.title} {self.author_names}")
        links = []
        if self.ebook_access in ("borrowable", "public") and self.ia:
            label = "📖 Ler grátis (Internet Archive)" if self.ebook_access == "public" else "📚 Emprestar grátis"
            links.append((label, f"https://archive.org/details/{self.ia[0]}"))
        links.append(("🌐 Open Library", self.url))
        links.append(("🏛 Bibliotecas (WorldCat)", f"https://search.worldcat.org/search?q={q}"))
        links.append(("🛒 Estante Virtual", f"https://www.estantevirtual.com.br/busca?q={q}"))
        return links

    @classmethod
    def from_search(cls, d: dict) -> "Work":
        key = (d.get("key") or "").rsplit("/", 1)[-1]
        return cls(
            olid=key,
            title=(d.get("title") or "Sem título").strip(),
            authors=tuple(d.get("author_name") or ()),
            year=d.get("first_publish_year"),
            isbns=tuple(d.get("isbn") or ())[:5],
            cover_id=d.get("cover_i"),
            subjects=tuple(d.get("subject") or ())[:10],
            ebook_access=d.get("ebook_access") or "no_ebook",
            ia=tuple(d.get("ia") or ())[:3],
            pages=d.get("number_of_pages_median"),
            languages=tuple(d.get("language") or ()),
            rating=d.get("ratings_average"),
        )


FIELDS = ",".join([
    "key", "title", "author_name", "first_publish_year", "isbn", "cover_i", "subject",
    "ebook_access", "ia", "number_of_pages_median", "language", "ratings_average",
])


class OpenLibrary:
    def __init__(self, client: httpx.AsyncClient, base_url: str = "https://openlibrary.org"):
        self.client = client
        self.base_url = base_url.rstrip("/")

    async def _json(self, path: str, params: dict | None = None) -> dict:
        r = await self.client.get(
            f"{self.base_url}{path}", params=params, follow_redirects=True, timeout=20,
            headers={"User-Agent": "biblio-telegram-bot/1.0"},
        )
        r.raise_for_status()
        return r.json()

    async def search(self, query: str, limit: int = 5, language: str | None = None) -> list[Work]:
        params = {"q": query, "limit": limit, "fields": FIELDS}
        if language:
            params["language"] = language
        data = await self._json("/search.json", params)
        return [Work.from_search(d) for d in data.get("docs") or [] if d.get("key")]

    async def by_isbn(self, isbn13: str) -> Work | None:
        data = await self._json("/api/books", {"bibkeys": f"ISBN:{isbn13}", "format": "json", "jscmd": "data"})
        d = data.get(f"ISBN:{isbn13}")
        if not d:
            return None
        olid = (d.get("key") or d.get("url") or "").rstrip("/").split("/")[-1] or "OL0M"
        if "/" in olid or not re.fullmatch(r"OL\d+[MW]", olid):
            match = re.search(r"OL\d+[MW]", d.get("url", "") + d.get("key", ""))
            olid = match.group(0) if match else "OL0M"
        year = re.search(r"\d{4}", d.get("publish_date") or "")
        cover = (d.get("cover") or {}).get("large") or ""
        cover_id = re.search(r"/b/id/(\d+)", cover)
        ebooks = d.get("ebooks") or []
        availability = (ebooks[0].get("availability") if ebooks else None) or ""
        access = {"full": "public", "borrow": "borrowable", "restricted": "printdisabled"}.get(availability, "no_ebook")
        ia = tuple(d.get("identifiers", {}).get("internet_archive") or ())
        if not ia and ebooks and (preview := ebooks[0].get("preview_url")):
            ia = (preview.rstrip("/").split("/")[-1],)
        return Work(
            olid=olid,
            title=d.get("title") or "Sem título",
            authors=tuple(a.get("name", "") for a in d.get("authors") or ()),
            year=int(year.group(0)) if year else None,
            isbns=(isbn13,),
            cover_id=int(cover_id.group(1)) if cover_id else None,
            subjects=tuple(s.get("name", "") for s in d.get("subjects") or ())[:10],
            ebook_access=access,
            ia=ia,
            pages=d.get("number_of_pages"),
        )

    async def by_subject(self, subject: str, limit: int = 8) -> list[Work]:
        slug = re.sub(r"[^a-z0-9]+", "_", subject.lower()).strip("_")
        data = await self._json(f"/subjects/{slug}.json", {"limit": limit})
        works = []
        for w in data.get("works") or []:
            olid = (w.get("key") or "").rsplit("/", 1)[-1]
            if not olid:
                continue
            works.append(Work(
                olid=olid,
                title=w.get("title") or "Sem título",
                authors=tuple(a.get("name", "") for a in w.get("authors") or ()),
                year=w.get("first_publish_year"),
                cover_id=w.get("cover_id"),
                ebook_access=w.get("ebook_access") or "no_ebook",
                ia=tuple([w["ia"]] if isinstance(w.get("ia"), str) else w.get("ia") or ()),
            ))
        return works
