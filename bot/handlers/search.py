"""Busca, ficha do livro, downloads, ISBN, artigos, surpresa, humor e modo inline."""

from __future__ import annotations

import io
import logging
import random
import time
import uuid
from urllib.parse import quote

import httpx
from telegram import InlineKeyboardButton as Btn
from telegram import InlineKeyboardMarkup as Kb
from telegram import InlineQueryResultArticle, InputFile, InputTextMessageContent, Update
from telegram.ext import ContextTypes

from nucleo.isbn import find_isbns, format_isbn13, to_isbn10
from nucleo.openaccess import looks_like_paper_id
from nucleo.sources.gutenberg import GBook
from nucleo.sources.openlibrary import Work
from nucleo.storage import DownloadError, TooLarge

from ..services.extras import decode_isbn_from_image, human_minutes
from ..services.library import FORMATS, NotAllowed
from ..ui import MOODS, answer, esc, moods_keyboard, short, svc, user_of

log = logging.getLogger(__name__)
PER_PAGE = 5


# --------------------------------------------------------------------------- roteador de texto

async def on_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    text = (update.effective_message.text or "").strip()
    if not text:
        return
    if context.user_data.pop("awaiting", None) == "oraculo":
        from .fun import ask_oracle
        await ask_oracle(update, context, text)
        return
    if isbns := find_isbns(text):
        await show_isbn(update, context, isbns[0])
        return
    if looks_like_paper_id(text):
        await show_paper(update, context, text)
        return
    await do_search(update, context, text, page=1)


async def cmd_search(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = " ".join(context.args or []).strip()
    if not query:
        await answer(update, "🔎 Me diga o que procurar, por exemplo: <code>/buscar Machado de Assis</code>.\nOu só mande o título direto aqui.")
        return
    await do_search(update, context, query, page=1)


def _languages(context: ContextTypes.DEFAULT_TYPE, user_id: int) -> list[str]:
    return [lang for lang in svc(context).db.user(user_id).languages if lang]


def _search_text(query: str, page: int, free: list[GBook], works: list[Work], count: int) -> str:
    lines = [f"🔎 <b>{esc(short(query, 60))}</b>"]
    if free:
        lines.append(f"\n🆓 <b>Para ler e baixar grátis</b> (domínio público) · {count} no total")
        for i, b in enumerate(free, 1 + (page - 1) * PER_PAGE):
            langs = "/".join(b.languages).upper()
            lines.append(f"{i}. <b>{esc(short(b.title, 70))}</b>\n    {esc(short(b.author_names, 50))} · {langs}")
    if works:
        lines.append("\n📚 <b>No catálogo mundial</b> (Open Library)")
        for w in works:
            year = f" · {w.year}" if w.year else ""
            access = {"public": " · 📖 leitura grátis", "borrowable": " · 📚 empréstimo grátis"}.get(w.ebook_access, "")
            lines.append(f"• <b>{esc(short(w.title, 70))}</b>\n    {esc(short(w.author_names, 50))}{year}{access}")
    if not free and not works:
        lines.append("\nNão achei nada. Tente o sobrenome do autor ou o título em inglês. 🙂")
    return "\n".join(lines)


async def do_search(update: Update, context: ContextTypes.DEFAULT_TYPE, query: str, page: int) -> None:
    s = svc(context)
    user_id, name = user_of(update)
    s.db.user(user_id, name)
    await update.effective_chat.send_chat_action("typing")
    try:
        result = await s.library.search_free(query, _languages(context, user_id), page=page)
    except httpx.HTTPError as error:
        log.warning("Gutendex indisponível: %s", error)
        result = None
    works = await s.library.search_catalogue(query, limit=3) if page == 1 else []
    free = result.results[:PER_PAGE] if result else []
    context.user_data["last_query"] = query
    buttons = [[Btn(f"{i}. {short(b.title, 34)}", callback_data=f"b:{b.key}")]
               for i, b in enumerate(free, 1 + (page - 1) * PER_PAGE)]
    buttons += [[Btn(f"📚 {short(w.title, 34)}", callback_data=f"b:{w.key}")] for w in works]
    nav = []
    if page > 1:
        nav.append(Btn("◀ Anterior", callback_data=f"s:{page - 1}"))
    if result and (result.has_next or len(result.results) > PER_PAGE):
        nav.append(Btn("Próxima ▶", callback_data=f"s:{page + 1}"))
    if nav:
        buttons.append(nav)
    text = _search_text(query, page, free, works, result.count if result else 0)
    if result is None and not works:
        text = "😕 As bibliotecas não responderam agora. Tente de novo em instantes."
    if update.callback_query:
        await update.callback_query.answer()
        await update.callback_query.edit_message_text(text, reply_markup=Kb(buttons) if buttons else None)
    else:
        await answer(update, text, Kb(buttons) if buttons else None)


async def on_search_page(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = context.user_data.get("last_query")
    if not query:
        await update.callback_query.answer("A busca expirou. Mande o título de novo.", show_alert=True)
        return
    await do_search(update, context, query, int(update.callback_query.data.split(":")[1]))


# --------------------------------------------------------------------------- ficha

def gbook_card(book: GBook, wpm: int, pd_years: int, words: int | None = None) -> str:
    authors = []
    for a in book.authors:
        life = f" ({a.birth_year or '?'}–{a.death_year or '?'})" if a.birth_year or a.death_year else ""
        authors.append(f"{esc(a.display)}{life}")
    pd = book.public_domain_in(pd_years)
    br = {True: "✅ domínio público também no Brasil", False: "⚠️ ainda protegido no Brasil",
          None: "❔ domínio público no Brasil não confirmado"}[pd]
    subjects = ", ".join(esc(s.split(" -- ")[0]) for s in book.subjects[:4])
    lines = [
        f"📖 <b>{esc(short(book.title, 180))}</b>",
        f"✍️ {', '.join(authors) or 'Autor desconhecido'}",
        f"🌐 {'/'.join(book.languages).upper()} · ⬇️ {book.download_count:,} downloads no Gutenberg".replace(",", "."),
        f"⚖️ {br}",
    ]
    if subjects:
        lines.append(f"🏷 {subjects}")
    if words:
        lines.append(f"⏱ ~{human_minutes(words // max(wpm, 1))} no seu ritmo")
    return "\n".join(lines)


def gbook_markup(book: GBook, allowed: bool) -> Kb:
    rows = []
    if allowed:
        rows.append([Btn("📖 Ler aqui", callback_data=f"ro:{book.key}"), Btn("🔖 Quero ler", callback_data=f"sh:{book.key}:want")])
        dl = [Btn(f"⬇️ {label.split(' ')[0]}", callback_data=f"d:{book.key}:{fmt}")
              for fmt, label in FORMATS.items()
              if {"epub": book.epub_url, "mobi": book.mobi_url, "txt": book.text_url}[fmt]]
        if dl:
            rows.append(dl)
        rows.append([Btn("🩻 Raio-X", callback_data=f"rx:{book.key}"), Btn("🔮 Oráculo", callback_data=f"or:{book.key}")])
    else:
        rows.append([Btn("🔖 Quero ler", callback_data=f"sh:{book.key}:want")])
    rows.append([Btn("🧭 Parecidos", callback_data=f"sim:{book.key}"), Btn("🌐 Gutenberg", url=book.page_url)])
    return Kb(rows)


def work_card(work: Work) -> str:
    access = {
        "public": "📖 Leitura grátis no Internet Archive",
        "borrowable": "📚 Empréstimo digital grátis (conta Open Library)",
        "printdisabled": "♿ Acesso para pessoas com deficiência visual",
    }.get(work.ebook_access, "🛒 Sem e-book gratuito: veja bibliotecas e sebos")
    lines = [
        f"📚 <b>{esc(short(work.title, 180))}</b>",
        f"✍️ {esc(work.author_names)}" + (f" · {work.year}" if work.year else ""),
    ]
    if work.pages:
        lines.append(f"📄 {work.pages} páginas")
    if work.rating:
        lines.append(f"⭐ {work.rating:.1f}/5 na Open Library".replace(".", ","))
    if work.isbns:
        lines.append(f"🏷 ISBN {format_isbn13(work.isbns[0]) if len(work.isbns[0]) == 13 else work.isbns[0]}")
    if work.subjects:
        lines.append("🗂 " + ", ".join(esc(x) for x in work.subjects[:4]))
    lines.append(access)
    return "\n".join(lines)


def work_markup(work: Work) -> Kb:
    links = work.legal_links()
    rows = [[Btn(label, url=url)] for label, url in links[:2]]
    rows.append([Btn(links[2][0], url=links[2][1]), Btn(links[3][0], url=links[3][1])])
    rows.append([Btn("🔖 Quero ler", callback_data=f"sh:{work.key}:want"), Btn("🧭 Parecidos", callback_data=f"sim:{work.key}")])
    rows.append([Btn("🆓 Procurar versão grátis", callback_data=f"pd:{work.key}")])
    return Kb(rows)


async def show_book(update: Update, context: ContextTypes.DEFAULT_TYPE, key: str) -> None:
    s = svc(context)
    user_id, name = user_of(update)
    u = s.db.user(user_id, name)
    if update.callback_query:
        await update.callback_query.answer()
    if key.startswith("g"):
        try:
            book = await s.library.fetch_gbook(key)
        except httpx.HTTPError:
            book = None
        if not book:
            await answer(update, "😕 Não encontrei esse livro agora.")
            return
        allowed, why = s.library.can_download(book)
        text = gbook_card(book, u.wpm, s.config.public_domain_years)
        if not allowed:
            text += f"\n\n🚫 <i>{esc(why)}</i>"
        markup, cover = gbook_markup(book, allowed), book.cover_url
    else:
        work = s.library.work(key)
        if not work:
            await answer(update, "😕 Essa ficha expirou. Busque o livro de novo.")
            return
        text, markup, cover = work_card(work), work_markup(work), work.cover_url
    chat = update.effective_chat
    image = await s.library.cover(cover) if cover else None
    if image and len(text) <= 1000:
        await chat.send_photo(InputFile(io.BytesIO(image), filename="capa.jpg"), caption=text, reply_markup=markup)
    else:
        await chat.send_message(text, reply_markup=markup)


async def on_book(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await show_book(update, context, update.callback_query.data.split(":", 1)[1])


async def on_find_free(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """De uma obra do catálogo, procura edição em domínio público no Gutenberg."""
    s = svc(context)
    key = update.callback_query.data.split(":", 1)[1]
    work = s.library.work(key)
    if not work:
        await update.callback_query.answer("A ficha expirou.", show_alert=True)
        return
    query = f"{work.title} {work.authors[0] if work.authors else ''}".strip()
    try:
        result = await s.library.search_free(query, [])
    except httpx.HTTPError:
        result = None
    if not result or not result.results:
        await update.callback_query.answer("Não há versão em domínio público deste livro. 📚", show_alert=True)
        return
    await do_search(update, context, query, 1)


# --------------------------------------------------------------------------- download

def _rate_ok(context: ContextTypes.DEFAULT_TYPE, user_id: int) -> bool:
    s = svc(context)
    if user_id in s.config.admin_ids:
        return True
    return s.db.count_events(user_id, "download", time.time() - 3600) < s.config.downloads_per_hour


async def on_download(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    s = svc(context)
    q = update.callback_query
    _, key, fmt = q.data.split(":")
    user_id, _ = user_of(update)
    if not _rate_ok(context, user_id):
        await q.answer(f"Limite de {s.config.downloads_per_hour} downloads por hora. Volte daqui a pouco. ☕", show_alert=True)
        return
    book = await s.library.fetch_gbook(key)
    if not book:
        await q.answer("Livro não encontrado.", show_alert=True)
        return
    ok, why = s.library.can_download(book)
    if not ok:
        await q.answer(why[:190], show_alert=True)
        return
    await q.answer(f"Preparando {FORMATS.get(fmt, fmt)}…")
    chat = update.effective_chat
    caption = f"📘 <b>{esc(short(book.title, 120))}</b>\n{esc(book.author_names)}\n<i>Domínio público · Project Gutenberg</i>"
    s.db.log(user_id, "download")
    if cached := s.db.file_id(key, fmt):
        await chat.send_document(cached, caption=caption)
        return
    await chat.send_chat_action("upload_document")
    try:
        got = await s.library.download(book, fmt)
    except TooLarge:
        await chat.send_message(f"📦 O arquivo passa do limite do Telegram. Baixe direto no Gutenberg: {book.page_url}")
        return
    except (NotAllowed, DownloadError, httpx.HTTPError) as error:
        log.warning("download falhou %s %s: %s", key, fmt, error)
        await chat.send_message("😕 O Gutenberg não entregou um arquivo válido agora. Tente outro formato ou mais tarde.")
        return
    try:
        with got.path.open("rb") as fh:
            msg = await chat.send_document(InputFile(fh, filename=got.path.name), caption=caption)
    finally:
        got.path.unlink(missing_ok=True)
    if msg.document:
        s.db.save_file(key, fmt, msg.document.file_id, got.sha256, got.size)


# --------------------------------------------------------------------------- estante e parecidos

async def on_shelf_add(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    s = svc(context)
    q = update.callback_query
    _, key, status = q.data.split(":")
    user_id, name = user_of(update)
    s.db.user(user_id, name)
    s.db.shelf_set(user_id, key, status)
    extra = s.game.announce(s.game.after_shelf(user_id))
    await q.answer("🔖 Adicionado à estante!")
    if extra:
        await update.effective_chat.send_message(extra)


async def on_similar(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    s = svc(context)
    q = update.callback_query
    key = q.data.split(":", 1)[1]
    user_id, _ = user_of(update)
    await q.answer("🧭 Procurando parecidos…")
    try:
        items = await s.library.similar(key, _languages(context, user_id))
    except httpx.HTTPError:
        items = []
    if not items:
        await update.effective_chat.send_message("🧭 Não achei livros parecidos agora.")
        return
    rows = [[Btn(f"{short(t, 30)} · {short(a, 18)}", callback_data=f"b:{k}")] for k, t, a in items]
    await update.effective_chat.send_message("🧭 <b>Se você gostou desse, talvez goste de:</b>", reply_markup=Kb(rows))


# --------------------------------------------------------------------------- surpresa e humor

async def _random_free(context: ContextTypes.DEFAULT_TYPE, user_id: int, topic: str | None) -> GBook | None:
    s = svc(context)
    rng = random.Random()
    langs = _languages(context, user_id)
    for page in (rng.randint(1, 6), 1):
        try:
            result = await s.library.search_free(None, langs, page=page, topic=topic)
        except httpx.HTTPError:
            return None
        candidates = [b for b in result.results if s.library.can_download(b)[0]]
        if candidates:
            return rng.choice(candidates)
    return None


async def cmd_surprise(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user_id, name = user_of(update)
    svc(context).db.user(user_id, name)
    if update.callback_query:
        await update.callback_query.answer("🎲 Sorteando…")
    book = await _random_free(context, user_id, None)
    if not book:
        await update.effective_chat.send_message("🎲 A roleta emperrou. Tente de novo!")
        return
    await update.effective_chat.send_message("🎲 <b>A roleta literária escolheu:</b>")
    await show_book(update, context, book.key)


async def cmd_mood(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await answer(update, "🎭 <b>Qual o seu humor hoje?</b> Eu escolho um clássico que combine.", moods_keyboard())


async def on_mood(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    q = update.callback_query
    mood = q.data.split(":", 1)[1]
    label, topic = MOODS.get(mood, ("🎲", None))
    user_id, _ = user_of(update)
    await q.answer(f"{label}…")
    book = await _random_free(context, user_id, topic)
    if not book:
        await update.effective_chat.send_message("😕 Não achei nada com esse humor agora. Tente outro!")
        return
    await update.effective_chat.send_message(f"{label} · <b>escolhi para você:</b>")
    await show_book(update, context, book.key)


# --------------------------------------------------------------------------- ISBN e código de barras

async def show_isbn(update: Update, context: ContextTypes.DEFAULT_TYPE, isbn13: str) -> None:
    s = svc(context)
    await update.effective_chat.send_chat_action("typing")
    isbn10 = to_isbn10(isbn13)
    head = f"🏷 <b>ISBN-13:</b> <code>{isbn13}</code>" + (f" · <b>ISBN-10:</b> <code>{isbn10}</code>" if isbn10 else "")
    try:
        work = await s.library.lookup_isbn(isbn13)
    except httpx.HTTPError:
        work = None
    if not work:
        await answer(update, head + "\n\nNão achei esse ISBN na Open Library. Tente buscar pelo título.")
        return
    await answer(update, head)
    await show_book(update, context, work.key)


async def on_photo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    s = svc(context)
    msg = update.effective_message
    photo = msg.photo[-1] if msg.photo else None
    if not photo:
        return
    file = await photo.get_file()
    data = bytes(await file.download_as_bytearray())
    import asyncio
    isbn = await asyncio.to_thread(decode_isbn_from_image, data)
    if not isbn:
        await msg.reply_text("📷 Não consegui ler um código de barras de livro nessa foto. Tente mais perto e com boa luz, ou digite o ISBN.")
        return
    user_id, _ = user_of(update)
    extra = s.game.announce(s.game.grant(user_id, "cacador"))
    if extra:
        await update.effective_chat.send_message(extra)
    await show_isbn(update, context, isbn)


# --------------------------------------------------------------------------- artigos

async def cmd_paper(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = " ".join(context.args or []).strip()
    if not query:
        await answer(update, "🎓 Mande o DOI, o ID do arXiv ou o link do artigo, por exemplo:\n<code>/artigo arXiv:1706.03762</code>")
        return
    await show_paper(update, context, query)


async def show_paper(update: Update, context: ContextTypes.DEFAULT_TYPE, query: str) -> None:
    s = svc(context)
    await update.effective_chat.send_chat_action("typing")
    paper = await s.library.paper(query)
    if not paper:
        await answer(update, "🎓 Não achei uma versão de acesso aberto desse artigo. Tente o link do arXiv ou do repositório da universidade.")
        return
    context.user_data.setdefault("papers", {})
    token = uuid.uuid4().hex[:10]
    context.user_data["papers"][token] = {"title": paper.title, "pdf_url": paper.pdf_url, "year": paper.year,
                                          "landing": paper.landing, "authors": paper.authors, "size": paper.size}
    while len(context.user_data["papers"]) > 20:
        context.user_data["papers"].pop(next(iter(context.user_data["papers"])))
    authors = ", ".join(paper.authors[:4]) + (" et al." if len(paper.authors) > 4 else "")
    size = f" · {paper.size}" if paper.size else ""
    text = f"🎓 <b>{esc(paper.title)}</b>\n✍️ {esc(authors or 'Autoria não informada')}" + (f" · {paper.year}" if paper.year else "") + f"\n🔓 Acesso aberto{size}"
    await answer(update, text, Kb([[Btn("⬇️ Baixar PDF", callback_data=f"pa:{token}"), Btn("🌐 Página", url=paper.landing)]]))


async def on_paper_download(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    from nucleo.openaccess import Paper
    s = svc(context)
    q = update.callback_query
    token = q.data.split(":", 1)[1]
    data = context.user_data.get("papers", {}).get(token)
    user_id, _ = user_of(update)
    if not data:
        await q.answer("Esse link expirou. Mande o DOI de novo.", show_alert=True)
        return
    if not _rate_ok(context, user_id):
        await q.answer("Limite de downloads por hora atingido. ☕", show_alert=True)
        return
    await q.answer("⬇️ Baixando e verificando o PDF…")
    await update.effective_chat.send_chat_action("upload_document")
    paper = Paper(data["title"], data["authors"], data["year"], data["pdf_url"], data["landing"], data["size"])
    try:
        got = await s.library.download_paper(paper)
    except (DownloadError, httpx.HTTPError) as error:
        log.warning("artigo falhou: %s", error)
        await update.effective_chat.send_message(f"😕 Não consegui baixar o PDF. Ele está aqui: {paper.landing}")
        return
    s.db.log(user_id, "download")
    try:
        with got.path.open("rb") as fh:
            await update.effective_chat.send_document(InputFile(fh, filename=got.path.name), caption=f"🎓 {esc(short(paper.title, 200))}")
    finally:
        got.path.unlink(missing_ok=True)
    extra = s.game.announce(s.game.grant(user_id, "cientista"))
    if extra:
        await update.effective_chat.send_message(extra)


# --------------------------------------------------------------------------- inline

async def on_inline(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    s = svc(context)
    iq = update.inline_query
    query = (iq.query or "").strip()
    if len(query) < 3:
        await iq.answer([], cache_time=5, is_personal=True)
        return
    try:
        result = await s.library.search_free(query, [], page=1)
    except httpx.HTTPError:
        await iq.answer([], cache_time=5)
        return
    me = context.bot.username
    items = []
    for b in result.results[:10]:
        deep = f"https://t.me/{me}?start={b.key}"
        text = (f"📖 <b>{esc(b.title)}</b>\n✍️ {esc(b.author_names)}\n🆓 Domínio público, leia grátis no "
                f"<a href=\"{deep}\">@{esc(me)}</a>")
        items.append(InlineQueryResultArticle(
            id=b.key, title=short(b.title, 60), description=short(b.author_names, 60),
            input_message_content=InputTextMessageContent(text, parse_mode="HTML"),
            reply_markup=Kb([[Btn("📖 Ler grátis", url=deep)]]),
            thumbnail_url=b.cover_url,
        ))
    await iq.answer(items, cache_time=300)


def deep_link(username: str, key: str) -> str:
    return f"https://t.me/{username}?start={quote(key)}"
