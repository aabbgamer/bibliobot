# 📚 BiblioBot

Uma biblioteca inteira dentro do Telegram: busca, leitura no chat, downloads verificados, clube de leitura em
grupo, oráculo literário, quiz, Raio-X do livro, cartões de citação, certificado de leitura, XP e conquistas.

Usa o [Biblio](https://github.com/thomasetienne/biblio) **original, sem nenhuma alteração**, instalado como
dependência e fixado num commit. Do Biblio, o bot usa só a publicação segura de arquivos e a busca de artigos de
acesso aberto. Os livros vêm **só de fontes legais**: Project Gutenberg (domínio público), Open Library (catálogo e
empréstimo gratuito) e artigos científicos abertos. As partes do Biblio que baixam do Anna's Archive, LibGen e IPFS
nunca são chamadas. Detalhes em [docs/COMO_O_BIBLIO_E_USADO.md](docs/COMO_O_BIBLIO_E_USADO.md).

---

## ✨ Funções

| | Função | Como usar |
| --- | --- | --- |
| 🔎 | **Busca inteligente**: mande título, autor, ISBN ou DOI e o bot descobre o que é | é só mandar o texto |
| 🆓 | **Download verificado** de EPUB, Kindle (MOBI) e TXT, conferido byte a byte antes de enviar | botões na ficha |
| ⚖️ | **Checagem de domínio público no Brasil** (vida do autor + 70 anos), não só nos EUA | automático |
| 📖 | **Leitor no chat**: páginas com ◀ ▶, saltos de 10%, barra de progresso e tempo que falta *no seu ritmo* | 📖 Ler aqui, /ler |
| ✍️ | **Marginália**: responda a qualquer página para anotar; 🔖 Destacar salva a melhor frase da página | /notas exporta em Markdown |
| 💧 | **Gotas diárias**: todo dia, na hora que você escolher, a continuação do livro no tamanho do seu tempo livre | /gotas |
| 🩻 | **Raio-X do livro**: palavras, legibilidade (Flesch adaptado ao português), diálogos, nomes mais citados, palavras raras e o **arco emocional** da história | /raiox |
| 🔮 | **Oráculo literário**: faça uma pergunta e um livro responde com uma frase (a mesma pergunta no mesmo dia dá a mesma resposta) | /oraculo |
| 🧩 | **Quiz nativo do Telegram**: "de que livro é este trecho?", "quem escreveu?", "complete a frase" | /quiz |
| ⏱ | **Teste de velocidade de leitura**: mede suas palavras por minuto e personaliza todas as estimativas | /velocidade |
| 🖼 | **Cartões de citação** 1080×1080 prontos para Instagram/Status, com 5 temas | /cartao, /tema |
| 🎓 | **Certificado de leitura** automático quando você chega à última página | automático |
| 🏆 | **XP, 7 níveis, sequência de dias e 19 conquistas** (Maratonista, Insone Literário, Sabichão…) | /perfil |
| 👥 | **Clube de leitura em grupo**: trecho diário, pergunta para debate, enquete e placar | /clube no grupo |
| 📷 | **Código de barras por foto**: fotografe o verso do livro e receba a ficha | mande a foto |
| 🎓 | **Artigos científicos abertos** por DOI, arXiv ou link | /artigo |
| 🎲 | **Roleta literária** e **livro pelo seu humor** (aventura, terror, romance…) | /surpresa, /humor |
| 🧭 | **Livros parecidos** por assunto | 🧭 na ficha |
| ✨ | **Modo inline**: digite `@seubot título` em qualquer conversa e compartilhe o livro | inline |
| 🎧 | **Narração das páginas** com ElevenLabs (opcional) | 🎧 no leitor |
| 🛒 | Para livros com direitos autorais: **links legais** (empréstimo no Internet Archive, bibliotecas no WorldCat, sebos na Estante Virtual) | ficha do livro |

---

## 🚀 Como rodar

### 1. Crie o bot no Telegram

1. Abra o [@BotFather](https://t.me/BotFather) e mande `/newbot`.
2. Escolha nome e @usuário. Ele te devolve o **token**.
3. Para o modo inline funcionar: no BotFather, `/setinline`, escolha o bot e escreva um texto de exemplo.
4. Para o clube em grupo ler os comandos: `/setprivacy` → **Disable** (opcional; comandos com `/` funcionam mesmo assim).

### 2. Configure

```bash
cp .env.example .env
# edite .env e cole o token em TELEGRAM_BOT_TOKEN
```

### 3a. Rodar com Python (3.11+)

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
pip install --no-deps -r requirements-biblio.txt   # Biblio original; precisa do git instalado
python -m bot
```

O `--no-deps` é importante: o bot usa só um módulo do Biblio que não precisa de nada além do Python, e assim o
cliente do Anna's Archive, que o Biblio declara como dependência, não é instalado.

### 3b. Ou com Docker

```bash
docker compose up -d --build
```

Os dados (SQLite, cache dos livros e estado) ficam em `./data`.

---

## ⚙️ Configuração (`.env`)

| Variável | Padrão | Para quê |
| --- | --- | --- |
| `TELEGRAM_BOT_TOKEN` | — | Token do BotFather (obrigatório) |
| `ADMIN_IDS` | vazio | IDs que podem usar `/admin` e não têm limite de downloads |
| `DEFAULT_TZ` | `America/Bahia` | Fuso das gotas e dos clubes (cada usuário muda com /fuso) |
| `DEFAULT_LANGUAGES` | `pt,en` | Idiomas da busca (cada usuário muda com /idioma) |
| `DOWNLOADS_PER_HOUR` | `15` | Limite por usuário |
| `MAX_FILE_MB` | `48` | O Telegram aceita até 50 MB por arquivo de bot |
| `PUBLIC_DOMAIN_YEARS` | `70` | Regra brasileira de domínio público |
| `STRICT_PUBLIC_DOMAIN` | `1` | Com `1`, só libera quando dá para confirmar o domínio público no Brasil |
| `PAGE_SIZE` | `1600` | Caracteres por página do leitor |
| `ELEVENLABS_API_KEY` / `ELEVENLABS_VOICE_ID` | vazio | Liga a narração 🎧 (a voz é um voice_id da sua conta) |

---

## 🧪 Testes

Os testes rodam sem token e sem internet: o Telegram e as bibliotecas são simulados, mas a pilha inteira do
`python-telegram-bot` é exercitada (handlers, botões, enquetes, agendamentos, persistência).

```bash
pip install -r requirements-dev.txt
pip install --no-deps -r requirements-biblio.txt
python -m pytest
```

---

## 🏗 Arquitetura

```
requirements-biblio.txt Biblio original fixado num commit (instalar com --no-deps)
nucleo/                 código do bot em volta do Biblio
  isbn.py               ISBN-10/13, extração, EAN-13
  storage.py            download verificado + publish_download do Biblio
  openaccess.py         artigos de acesso aberto (open_access do Biblio)
  textkit.py            limpeza, paginação, frases citáveis, Raio-X
  sources/gutenberg.py  Gutendex + regra de domínio público
  sources/openlibrary.py catálogo, ISBN, capas, links legais
bot/
  app.py                monta a aplicação, comandos e agendamentos
  db.py                 SQLite (usuários, estante, notas, clubes, gotas, quiz)
  services/             biblioteca, XP/conquistas, quiz, imagens, oráculo, narração
  handlers/             busca, leitor, diversão, gotas/clube, comuns
tests/                  Telegram e internet simulados + testes
```

Decisões principais:

- **Arquivo reaproveitado**: depois do primeiro envio, o bot guarda o `file_id` do Telegram e reenvia sem baixar de
  novo. Nada fica no disco além do texto limpo usado pelo leitor.
- **Nunca envia arquivo errado**: se o Gutenberg devolver HTML no lugar de EPUB, o download é descartado.
- **Persistência**: SQLite para dados e `PicklePersistence` para o estado das conversas. Gotas e clubes são
  reagendados quando o bot reinicia.

---

## ⚖️ Aviso legal

O BiblioBot só oferece download de obras em domínio público (Project Gutenberg) e de artigos que as próprias
editoras publicam em acesso aberto. Para livros com direitos autorais, mostra apenas a ficha e caminhos legais
(empréstimo, bibliotecas, sebos). Quem hospeda o bot é responsável pelo uso. Veja também
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
