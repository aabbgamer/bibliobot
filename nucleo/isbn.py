"""ISBN: validação, conversão e extração.

``canonical_isbn`` é uma cópia literal, sem nenhuma mudança, da função de mesmo
nome em ``src/biblio_cli/catalogue.py`` do Biblio (MIT, ver THIRD_PARTY_NOTICES.md).
Ela não é importada de lá porque ``catalogue.py`` importa, logo na primeira linha,
o cliente do Anna's Archive, que o bot não instala nem usa. O resto do arquivo é novo.
"""

from __future__ import annotations

import re

_CANDIDATE = re.compile(r"(?<![0-9])(?:97[89][\s-]?)?(?:[0-9][\s-]?){9}[0-9Xx](?![0-9])")


def canonical_isbn(value: str) -> str | None:
    """Ramène un ISBN valide à son ISBN-13 équivalent. (Biblio, catalogue.py)"""
    value = re.sub(r"[\s-]", "", value).upper()
    if re.fullmatch(r"[0-9]{9}[0-9X]", value):
        digits = [10 if digit == "X" else int(digit) for digit in value]
        if sum((10 - index) * digit for index, digit in enumerate(digits)) % 11:
            return None
        prefix = "978" + value[:9]
        total = sum((1, 3)[index % 2] * int(digit) for index, digit in enumerate(prefix))
        return prefix + str(-total % 10)
    if re.fullmatch(r"97[89][0-9]{10}", value):
        total = sum((1, 3)[index % 2] * int(digit) for index, digit in enumerate(value))
        if total % 10 == 0:
            return value
    return None


def to_isbn10(isbn13: str) -> str | None:
    """ISBN-13 com prefixo 978 -> ISBN-10. Prefixo 979 não tem equivalente."""
    isbn13 = canonical_isbn(isbn13) or ""
    if not isbn13.startswith("978"):
        return None
    core = isbn13[3:12]
    check = -sum((10 - i) * int(d) for i, d in enumerate(core)) % 11
    return core + ("X" if check == 10 else str(check))


def format_isbn13(isbn13: str) -> str:
    """978-85-359-0277-1 seria o ideal, mas a hifenização real depende de tabelas
    de agências; aqui separamos só prefixo e dígito verificador, que é sempre correto."""
    return f"{isbn13[:3]}-{isbn13[3:12]}-{isbn13[12]}"


def find_isbns(text: str) -> list[str]:
    """Todos os ISBNs válidos num texto, como ISBN-13, sem repetição."""
    found: list[str] = []
    for match in _CANDIDATE.finditer(text):
        if (isbn := canonical_isbn(match.group(0))) and isbn not in found:
            found.append(isbn)
    return found


def isbn_from_ean(code: str) -> str | None:
    """Código de barras EAN-13 de livro (978/979) -> ISBN-13."""
    code = re.sub(r"\D", "", code)
    return canonical_isbn(code) if code.startswith(("978", "979")) else None
