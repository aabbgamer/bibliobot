"""nucleo: código do bot em volta do Biblio original.

O Biblio (https://github.com/thomasetienne/biblio, MIT) é instalado como dependência,
fixado num commit e **sem nenhuma alteração** (ver ``requirements-biblio.txt``).
Este pacote só importa dele o módulo ``biblio_cli._vendor.folio`` (o downloader
Folio, MIT, Jonathan Prieto-Cubides), que usa apenas a biblioteca padrão:

  * ``safe_name`` e ``publish_download``: publicação do arquivo verificado sem
    sobrescrever (usados em ``nucleo.storage``);
  * ``open_access``, ``oa_landing``, ``normalize_query``, ``DOI`` e ``ARXIV``:
    busca de PDF de acesso aberto por DOI, arXiv ou link (``nucleo.openaccess``).

O bot nunca chama as partes do Biblio que buscam ou baixam do Anna's Archive,
LibGen ou IPFS, nem expõe isso por opção ou variável de ambiente: essas fontes
distribuem livros com direitos autorais sem autorização. Os livros vêm do Project
Gutenberg (domínio público), da Open Library e de artigos de acesso aberto, em
código próprio do bot (``nucleo.sources``).
"""

__version__ = "1.1.0"
