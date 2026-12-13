"""Artigos de acesso aberto por DOI, arXiv ou link.

Usa ``open_access`` do Biblio original (módulo Folio, MIT), sem alteração. Ele só
devolve um resultado quando a página da editora (ou do arXiv) aponta um PDF e esse
endereço realmente serve um PDF, ou seja, quando o acesso é aberto. Como a função
original é síncrona (urllib), o bot a roda numa thread para não travar.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass

from biblio_cli._vendor import folio  # Biblio original

DOI = folio.DOI
ARXIV = folio.ARXIV
normalize_query = folio.normalize_query
oa_landing = folio.oa_landing


@dataclass(frozen=True)
class Paper:
    title: str
    authors: list[str]
    year: str
    pdf_url: str
    landing: str
    size: str  # rótulo do Biblio, como "2 MB" ou "340 kB"; vazio se desconhecido


def looks_like_paper_id(text: str) -> bool:
    q = normalize_query(text).strip()
    return bool(ARXIV.fullmatch(q) or DOI.fullmatch(q))


async def open_access(query: str) -> Paper | None:
    row = await asyncio.to_thread(folio.open_access, query)
    if not row:
        return None
    authors = [a.strip() for a in row.get("author", "").split(";") if a.strip()]
    return Paper(
        title=row.get("title", ""),
        authors=authors,
        year=row.get("year", ""),
        pdf_url=row["url"],
        landing=row.get("page", ""),
        size=row.get("size", ""),
    )
