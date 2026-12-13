"""Internet falsa (httpx.MockTransport): Gutendex, Gutenberg, Open Library, arXiv e ElevenLabs."""

from __future__ import annotations

import io
import json
from pathlib import Path

import httpx
from PIL import Image

FIXTURES = Path(__file__).parent / "fixtures"
BOOK_TEXT = (FIXTURES / "livro_teste.txt").read_bytes()
EPUB = b"PK\x03\x04" + b"conteudo-epub-falso" * 50
PDF = b"%PDF-1.7\n" + b"0" * 4000


def _jpeg() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (60, 90), (120, 30, 30)).save(buf, "JPEG")
    return buf.getvalue()


JPEG = _jpeg()


def gbook(i: int, title: str, author: str, death: int | None, *, lang: str = "pt", copyright: bool = False,
          subjects: tuple[str, ...] = ("Lighthouses -- Fiction",), mobi: bool = True) -> dict:
    formats = {
        "text/plain; charset=utf-8": f"https://www.gutenberg.org/ebooks/{i}.txt.utf-8",
        "application/epub+zip": f"https://www.gutenberg.org/ebooks/{i}.epub3.images",
        "image/jpeg": f"https://www.gutenberg.org/cache/epub/{i}/pg{i}.cover.medium.jpg",
        "text/html": f"https://www.gutenberg.org/ebooks/{i}.html.images",
    }
    if mobi:
        formats["application/x-mobipocket-ebook"] = f"https://www.gutenberg.org/ebooks/{i}.kf8.images"
    return {
        "id": i, "title": title,
        "authors": [{"name": author, "birth_year": (death - 60) if death else None, "death_year": death}],
        "subjects": list(subjects), "bookshelves": ["Browsing: Fiction"], "languages": [lang],
        "copyright": copyright, "media_type": "Text", "formats": formats, "download_count": 1234 + i,
    }


BOOKS = [
    gbook(1001, "O Farol das Marés", "Andrade, Lucas", 1890),
    gbook(1002, "A Casa dos Ventos", "Ferreira, Joana", 1901),
    gbook(1003, "Memórias de um Relojoeiro", "Souza, Paulo", 1875),
    gbook(1004, "O Jardim Suspenso", "Lima, Clara", 1920),
    gbook(1005, "Viagem ao Fim do Rio", "Castro, Mário", 1910),
    gbook(1006, "Contos da Serra", "Ramos, Teresa", 1899),
    gbook(1007, "Livro Recente Demais", "Moderno, Autor", 1980),          # domínio público nos EUA, não no Brasil
    gbook(1008, "Sem Data de Morte", "Incerto, Fulano", None),          # morte desconhecida
]

OL_SEARCH = {
    "numFound": 1,
    "docs": [{
        "key": "/works/OL123W", "title": "Um Romance Moderno", "author_name": ["Autora Contemporânea"],
        "first_publish_year": 2015, "isbn": ["9788535902778"], "cover_i": 555, "subject": ["Romance", "Brasil"],
        "ebook_access": "borrowable", "ia": ["umromancemoderno00"], "number_of_pages_median": 320,
        "language": ["por"], "ratings_average": 4.25,
    }],
}

OL_ISBN = {
    "ISBN:9788535902778": {
        "url": "https://openlibrary.org/books/OL999M/Um_Romance_Moderno", "key": "/books/OL999M",
        "title": "Um Romance Moderno", "authors": [{"name": "Autora Contemporânea", "url": "x"}],
        "publish_date": "2015", "number_of_pages": 320, "cover": {"large": "https://covers.openlibrary.org/b/id/555-L.jpg"},
        "subjects": [{"name": "Romance"}], "ebooks": [{"availability": "borrow", "preview_url": "https://archive.org/details/umromance00"}],
        "identifiers": {"isbn_13": ["9788535902778"]},
    }
}

ARXIV_HTML = """<html><head>
<meta name="citation_title" content="Um Estudo Aberto sobre Faróis">
<meta name="citation_author" content="Silva, Ana">
<meta name="citation_author" content="Costa, Bruno">
<meta name="citation_date" content="2021/01/04">
<meta name="citation_pdf_url" content="https://arxiv.org/pdf/2101.00001">
</head><body>abstract</body></html>"""


class FakeWeb:
    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.fail_hosts: set[str] = set()
        self.bad_epub = False

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        url = request.url
        if url.host in self.fail_hosts:
            raise httpx.ConnectError("sem rede", request=request)
        if url.host == "gutendex.com":
            return self._gutendex(request)
        if url.host == "www.gutenberg.org":
            path = url.path
            if path.endswith(".txt.utf-8"):
                return httpx.Response(200, content=BOOK_TEXT, headers={"Content-Length": str(len(BOOK_TEXT))})
            if path.endswith(".epub3.images"):
                body = b"<html>erro</html>" if self.bad_epub else EPUB
                return httpx.Response(200, content=body, headers={"Content-Length": str(len(body))})
            if path.endswith(".kf8.images"):
                body = b"\0" * 60 + b"BOOKMOBI" + b"\0" * 100
                return httpx.Response(200, content=body)
            if path.endswith(".jpg"):
                return httpx.Response(200, content=JPEG)
        if url.host == "covers.openlibrary.org":
            return httpx.Response(200, content=JPEG)
        if url.host == "openlibrary.org":
            if url.path == "/search.json":
                return httpx.Response(200, json=OL_SEARCH)
            if url.path == "/api/books":
                key = url.params.get("bibkeys")
                return httpx.Response(200, json={key: OL_ISBN[key]} if key in OL_ISBN else {})
            if url.path.startswith("/subjects/"):
                return httpx.Response(200, json={"works": [
                    {"key": "/works/OL777W", "title": "Outro Romance", "authors": [{"name": "Alguém"}], "cover_id": 1},
                ]})
        if url.host == "doi.org" or url.host == "arxiv.org":
            if url.path.startswith("/abs/"):
                return httpx.Response(200, text=ARXIV_HTML, headers={"Content-Type": "text/html"})
            if url.path.startswith("/pdf/"):
                return httpx.Response(200, content=PDF, headers={"Content-Type": "application/pdf",
                                                                 "Content-Length": str(len(PDF))})
            if url.path.startswith("/10."):
                return httpx.Response(200, text="<html><head></head><body>paywall</body></html>")
        if url.host == "api.elevenlabs.io":
            assert request.headers.get("xi-api-key") == "chave-teste"
            return httpx.Response(200, content=b"ID3fake-mp3")
        return httpx.Response(404, text="não encontrado")

    def _gutendex(self, request: httpx.Request) -> httpx.Response:
        params = request.url.params
        books = BOOKS
        if ids := params.get("ids"):
            books = [b for b in BOOKS if str(b["id"]) in ids.split(",")]
        if search := params.get("search"):
            words = search.lower().split()
            books = [b for b in books if any(w in (b["title"] + b["authors"][0]["name"]).lower() for w in words)]
        if langs := params.get("languages"):
            books = [b for b in books if set(b["languages"]) & set(langs.split(","))]
        page = int(params.get("page", 1))
        per = 6
        chunk = books[(page - 1) * per: page * per]
        nxt = "https://gutendex.com/books/?page=%d" % (page + 1) if page * per < len(books) else None
        return httpx.Response(200, content=json.dumps({"count": len(books), "next": nxt, "previous": None,
                                                       "results": chunk}).encode(),
                              headers={"Content-Type": "application/json"})
