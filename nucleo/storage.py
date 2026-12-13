"""Download verificado e publicação sem sobrescrever.

``safe_name`` e ``publish_download`` vêm do Biblio original (módulo Folio, MIT),
importados sem alteração. O download em si é do bot: assíncrono (httpx), com
limite de tamanho (o Telegram aceita até 50 MB por arquivo de bot) e verificação
por MD5, SHA-256 ou assinatura do formato antes de publicar.
"""

from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile

import httpx
from biblio_cli._vendor.folio import publish_download, safe_name  # Biblio original


class DownloadError(RuntimeError):
    """Falha esperada de download (tamanho, formato, checksum, HTTP)."""


class TooLarge(DownloadError):
    pass


@dataclass(frozen=True)
class Downloaded:
    path: Path
    size: int
    md5: str
    sha256: str


SIGNATURES = {
    "epub": lambda head: head.startswith(b"PK\x03\x04"),
    "pdf": lambda head: b"%PDF" in head[:1024],
    "mobi": lambda head: head[60:68] == b"BOOKMOBI",
    "txt": lambda head: not re.search(rb"<!doctype html|<html", head[:2048].lower()),
    "jpg": lambda head: head.startswith(b"\xff\xd8"),
}


async def verified_download(
    client: httpx.AsyncClient,
    url: str,
    outdir: str | os.PathLike,
    *,
    name: str,
    kind: str | None = None,
    expected_md5: str | None = None,
    expected_sha256: str | None = None,
    max_bytes: int = 50 << 20,
    headers: dict[str, str] | None = None,
) -> Downloaded:
    """Baixa ``url`` para um temporário privado em ``outdir``, verifica e publica.

    Nada aparece em ``outdir`` com o nome final se qualquer verificação falhar.
    """
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    md5, sha, head, done = hashlib.md5(), hashlib.sha256(), b"", 0
    temporary: str | None = None
    try:
        async with client.stream("GET", url, headers=headers, follow_redirects=True) as response:
            if response.status_code >= 400:
                raise DownloadError(f"HTTP {response.status_code} em {response.url.host}")
            declared = int(response.headers.get("Content-Length") or 0)
            if declared > max_bytes:
                raise TooLarge(f"arquivo de {declared >> 20} MB passa do limite de {max_bytes >> 20} MB")
            with NamedTemporaryFile(dir=outdir, prefix=".biblio-", suffix=".part", delete=False) as f:
                temporary = f.name
                async for chunk in response.aiter_bytes(1 << 16):
                    if len(head) < 4096:
                        head += chunk[: 4096 - len(head)]
                    done += len(chunk)
                    if done > max_bytes:
                        raise TooLarge(f"arquivo passa do limite de {max_bytes >> 20} MB")
                    md5.update(chunk)
                    sha.update(chunk)
                    f.write(chunk)
        encoded = response.headers.get("Content-Encoding", "identity")
        if declared and encoded == "identity" and declared != done:
            raise DownloadError("download incompleto")
        if done == 0:
            raise DownloadError("arquivo vazio")
        if expected_md5 and md5.hexdigest() != expected_md5.lower():
            raise DownloadError("MD5 não confere")
        if expected_sha256 and sha.hexdigest() != expected_sha256.lower():
            raise DownloadError("SHA-256 não confere")
        if kind and kind in SIGNATURES and not SIGNATURES[kind](head):
            raise DownloadError(f"o servidor não devolveu um arquivo {kind.upper()}")
        digest = md5.hexdigest()
        path = publish_download(temporary, outdir, safe_name(name, digest), digest)
        return Downloaded(Path(path), done, digest, sha.hexdigest())
    finally:
        if temporary is not None:
            Path(temporary).unlink(missing_ok=True)
