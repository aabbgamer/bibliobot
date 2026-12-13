# Como o BiblioBot usa o Biblio

O [Biblio](https://github.com/thomasetienne/biblio) é uma CLI que busca livros no Anna's Archive e baixa os arquivos
pelo LibGen, por gateways IPFS e pelos servidores HTTP do Anna's Archive. Essas fontes distribuem, na maior parte,
livros com direitos autorais sem autorização. Num bot de Telegram isso viraria redistribuição em massa de obras
protegidas, então o bot não usa essa parte, nem por opção escondida.

## O Biblio fica igual ao original

- Instalado como dependência, fixado no commit `db0cffc5bb1d892afc100f3d11f89a95fdc2fa04`
  (`requirements-biblio.txt`). Nenhuma linha dele é alterada.
- Instalado com `pip install --no-deps`, porque o bot usa só um módulo que depende apenas da biblioteca padrão.
  Assim o cliente do Anna's Archive (`annas-archive-cli`), que o Biblio declara como dependência, não é instalado.
- Para atualizar, troque o commit em `requirements-biblio.txt` e rode os testes.

## O que o bot usa do Biblio

| Do Biblio | Usado em | Para quê |
| --- | --- | --- |
| `folio.safe_name`, `folio.publish_download` (import) | `nucleo/storage.py` | Nome de arquivo seguro e publicação sem sobrescrever (`livro.epub`, `livro (md5).epub`…). |
| `folio.open_access`, `oa_landing`, `normalize_query`, `DOI`, `ARXIV` (import) | `nucleo/openaccess.py` | PDF de acesso aberto por DOI, arXiv ou link. A função original é síncrona, então o bot a roda numa thread. |
| `catalogue.canonical_isbn` (cópia literal) | `nucleo/isbn.py` | Validar ISBN e converter para ISBN-13. Copiada porque `catalogue.py` importa o cliente do Anna's Archive. |

## O que é do bot

- `nucleo/storage.verified_download`: download assíncrono com limite de tamanho, checagem de MD5, SHA-256 ou
  assinatura do formato antes de publicar com o `publish_download` do Biblio.
- `nucleo/isbn.py` (fora `canonical_isbn`): ISBN-10, extração de ISBNs de um texto, EAN-13 do código de barras.
- `nucleo/sources/gutenberg.py`: Project Gutenberg via Gutendex, com a regra de domínio público do Brasil.
- `nucleo/sources/openlibrary.py`: catálogo, ISBN, capas, assuntos e links legais.
- `nucleo/textkit.py`: limpeza do texto, paginação, frases citáveis e o Raio-X do livro.
