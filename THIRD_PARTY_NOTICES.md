# Avisos de terceiros

## Biblio (dependência, sem alteração)

O [Biblio](https://github.com/thomasetienne/biblio) (licença MIT, © 2026 Biblio contributors) é instalado como
dependência, fixado no commit `db0cffc5bb1d892afc100f3d11f89a95fdc2fa04` e **sem nenhuma alteração** no seu código
(ver `requirements-biblio.txt`). A licença dele vai junto com o pacote instalado.

O bot importa do Biblio apenas o módulo `biblio_cli._vendor.folio`: `safe_name`, `publish_download`,
`open_access`, `oa_landing`, `normalize_query`, `DOI` e `ARXIV`. As partes que buscam ou baixam do Anna's Archive,
LibGen e IPFS nunca são chamadas.

A função `canonical_isbn` em `nucleo/isbn.py` é uma cópia literal da função de mesmo nome em
`src/biblio_cli/catalogue.py`. Ela foi copiada, e não importada, porque esse arquivo importa o cliente do Anna's
Archive logo no início. A notice MIT do Biblio está em [LICENSE](LICENSE).

## Folio (dentro do Biblio)

O módulo `biblio_cli._vendor.folio` é o [Folio](https://github.com/jonaprieto/folio) (licença MIT,
© 2026 Jonathan Prieto-Cubides), na versão que o próprio Biblio inclui, com a notice MIT no cabeçalho do arquivo.

## Fontes de dados

- [Gutendex](https://gutendex.com) e [Project Gutenberg](https://www.gutenberg.org): os livros são de domínio público
  nos EUA. O bot confere também a regra brasileira (vida do autor + 70 anos) antes de liberar leitura ou download.
  O Project Gutenberg limita acesso automatizado ao site. O bot baixa só o que cada usuário pede, guarda o texto
  em cache e reaproveita o arquivo já enviado no Telegram. Se o bot ficar grande, leia a política de robôs do
  Gutenberg e considere usar um dos espelhos oficiais.
- [Open Library](https://openlibrary.org): metadados e capas sob os termos da Internet Archive.
- [ElevenLabs](https://elevenlabs.io) (opcional): narração, usando a chave e a conta de quem hospeda o bot.
