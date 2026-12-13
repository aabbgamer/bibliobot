"""Leitor no chat, estante, notas, Raio-X, cartões e certificado."""

from __future__ import annotations

import asyncio
import datetime as dt
import io
import logging
from collections import OrderedDict
from zoneinfo import ZoneInfo

import httpx
from telegram import InlineKeyboardButton as Btn
from telegram import InlineKeyboardMarkup as Kb
from telegram import InputFile, Update
from telegram.error import BadRequest
from telegram.ext import ContextTypes

from nucleo import textkit
from nucleo.storage import DownloadError

from ..services import cards
from ..services.extras import human_minutes
from ..services.gamification import XP_BOOK, XP_PAGE, progress_bar
from ..services.library import BookText, NotAllowed
from ..ui import answer, esc, short, svc, user_of

log = logging.getLogger(__name__)

_XRAYS: OrderedDict[str, textkit.XRay] = OrderedDict()
STATUS = {"reading": "📖 Lendo", "want": "🔖 Quero ler", "done": "✅ Lido"}


# --------------------------------------------------------------------------- render

def reader_markup(key: str, page: int, total: int, *, tts: bool) -> Kb:
    last = total - 1
    nav = [
        Btn("⏪", callback_data=f"r:{key}:{max(0, page - 10)}"),
        Btn("◀", callback_data=f"r:{key}:{max(0, page - 1)}"),
        Btn(f"{page + 1}/{total}", callback_data=f"rj:{key}"),
        Btn("▶", callback_data=f"r:{key}:{min(last, page + 1)}"),
        Btn("⏩", callback_data=f"r:{key}:{min(last, page + 10)}"),
    ]
    tools = [Btn("🖼 Cartão", callback_data=f"rc:{key}:{page}"), Btn("🔖 Destacar", callback_data=f"rh:{key}:{page}")]
    if tts:
        tools.append(Btn("🎧 Ouvir", callback_data=f"ra:{key}:{page}"))
    return Kb([nav, tools, [Btn("🩻 Raio-X", callback_data=f"rx:{key}"), Btn("✖ Fechar", callback_data="rq")]])


def jump_markup(key: str, total: int) -> Kb:
    pcts = [0, 10, 25, 50, 75, 90, 100]
    row = [Btn(f"{p}%", callback_data=f"r:{key}:{min(total - 1, round((total - 1) * p / 100))}") for p in pcts]
    return Kb([row[:4], row[4:], [Btn("↩ Voltar", callback_data=f"r:{key}:-1")]])


def render(context: ContextTypes.DEFAULT_TYPE, user_id: int, bt: BookText, page: int) -> tuple[str, Kb]:
    s = svc(context)
    row = s.db.book(bt.key)
    title, author = (row["title"], row["authors"]) if row else (bt.key, "")
    u = s.db.user(user_id)
    remaining_words = len(textkit.words(bt.text[bt.pages[page][0]:])) if page < bt.total else 0
    pct = round(100 * (page + 1) / bt.total)
    header = (
        f"📖 <b>{esc(short(title, 70))}</b> · {esc(short(author, 40))}\n"
        f"<i>{progress_bar(page + 1, bt.total)} {pct}% · faltam ~{human_minutes(remaining_words // max(u.wpm, 1))}</i>\n\n"
    )
    return header + esc(bt.page(page)), reader_markup(bt.key, page, bt.total, tts=s.narrator.enabled)


def _remember_message(context: ContextTypes.DEFAULT_TYPE, message_id: int, key: str, page: int) -> None:
    msgs = context.user_data.setdefault("reader_msgs", {})
    msgs[message_id] = (key, page)
    while len(msgs) > 60:
        msgs.pop(next(iter(msgs)))


async def _progress(update: Update, context: ContextTypes.DEFAULT_TYPE, user_id: int, bt: BookText, page: int) -> None:
    """Grava a posição, dá XP, atualiza streak e comemora conquistas."""
    s = svc(context)
    new_pages, finished = s.db.shelf_progress(user_id, bt.key, page, bt.total)
    notes = []
    u = s.db.user(user_id)
    tz = ZoneInfo(u.tz) if u.tz else None
    now = dt.datetime.now(tz)
    if new_pages:
        s.db.register_reading(user_id, new_pages, now.date())
        before, after = s.db.add_xp(user_id, new_pages * XP_PAGE)
        notes.append(s.game.level_up(before, after))
        notes.append(s.game.announce(s.game.after_reading(user_id, hour=now.hour)))
    if finished:
        before, after = s.db.add_xp(user_id, XP_BOOK)
        notes.append(s.game.level_up(before, after))
        notes.append(s.game.announce(s.game.after_finishing(user_id)))
        await _certificate(update, context, user_id, bt)
    text = "\n".join(n for n in notes if n)
    if text:
        await update.effective_chat.send_message(text)


async def _certificate(update: Update, context: ContextTypes.DEFAULT_TYPE, user_id: int, bt: BookText) -> None:
    from .schedule import send_certificate
    s = svc(context)
    row, shelf = s.db.book(bt.key), s.db.shelf_get(user_id, bt.key)
    name = update.effective_user.full_name if update.effective_user else ""
    await send_certificate(context.bot, update.effective_chat.id, name, row["title"] if row else bt.key,
                           row["authors"] if row else "", bt.total, shelf["started_at"] if shelf else None)


async def open_book(update: Update, context: ContextTypes.DEFAULT_TYPE, key: str, page: int | None = None) -> None:
    s = svc(context)
    user_id, name = user_of(update)
    s.db.user(user_id, name)
    if update.callback_query:
        await update.callback_query.answer("Abrindo…")
    waiting = await update.effective_chat.send_message("⏳ Preparando o livro para leitura…")
    try:
        bt = await s.library.text(key)
    except NotAllowed as why:
        await waiting.edit_text(f"🚫 {esc(why)}")
        return
    except (DownloadError, httpx.HTTPError) as error:
        log.warning("texto indisponível %s: %s", key, error)
        await waiting.edit_text("😕 Não consegui baixar o texto agora. Tente de novo em alguns minutos.")
        return
    shelf = s.db.shelf_get(user_id, key)
    if page is None:
        page = shelf["page"] if shelf else 0
    page = max(0, min(page, bt.total - 1))
    if not shelf or shelf["status"] != "reading":
        s.db.shelf_set(user_id, key, "reading")
    text, markup = render(context, user_id, bt, page)
    msg = await waiting.edit_text(text, reply_markup=markup)
    _remember_message(context, msg.message_id if hasattr(msg, "message_id") else waiting.message_id, key, page)
    await _progress(update, context, user_id, bt, page)


# --------------------------------------------------------------------------- callbacks

async def on_read_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    q = update.callback_query
    kind, *rest = q.data.split(":")
    s = svc(context)
    user_id, _ = user_of(update)

    if kind == "ro":
        await open_book(update, context, rest[0])
        return
    if kind == "rq":
        await q.answer("Marcador salvo 🔖")
        try:
            await q.message.edit_reply_markup(None)
        except BadRequest:
            pass
        return

    key = rest[0]
    try:
        bt = await s.library.text(key)
    except (NotAllowed, DownloadError, httpx.HTTPError):
        await q.answer("Este livro não está disponível agora.", show_alert=True)
        return

    if kind == "rj":
        await q.answer()
        await q.edit_message_reply_markup(jump_markup(key, bt.total))
        return
    if kind == "r":
        page = int(rest[1])
        if page < 0:
            shelf = s.db.shelf_get(user_id, key)
            page = shelf["page"] if shelf else 0
        page = max(0, min(page, bt.total - 1))
        await q.answer()
        text, markup = render(context, user_id, bt, page)
        try:
            await q.edit_message_text(text, reply_markup=markup)
        except BadRequest as error:
            if "not modified" not in str(error).lower():
                raise
        _remember_message(context, q.message.message_id, key, page)
        await _progress(update, context, user_id, bt, page)
        return

    page = int(rest[1]) if len(rest) > 1 else 0
    if kind == "rh":
        quote = textkit.best_quote(bt.page(page), bt.language) or short(bt.page(page), 300)
        s.db.add_note(user_id, key, page, quote)
        await q.answer("🔖 Destaque salvo em /notas")
        extra = s.game.announce(s.game.after_note(user_id))
        await update.effective_chat.send_message(f"🔖 <i>“{esc(quote)}”</i>\nSalvo em /notas." + (f"\n\n{extra}" if extra else ""))
        return
    if kind == "rc":
        await q.answer("🎨 Desenhando…")
        quote = textkit.best_quote(bt.page(page), bt.language) or short(bt.page(page), 280)
        await send_card(update, context, quote, key)
        return
    if kind == "ra":
        if not s.narrator.enabled:
            await q.answer("Narração não configurada.", show_alert=True)
            return
        await q.answer("🎧 Gravando a narração…")
        await update.effective_chat.send_chat_action("record_voice")
        try:
            audio = await s.narrator.speak(bt.page(page))
        except httpx.HTTPError as error:
            log.warning("TTS falhou: %s", error)
            await update.effective_chat.send_message("😕 A narração falhou agora. Tente de novo mais tarde.")
            return
        row = s.db.book(key)
        await update.effective_chat.send_audio(
            InputFile(io.BytesIO(audio), filename=f"{key}-p{page + 1}.mp3"),
            title=f"{row['title'] if row else key} · página {page + 1}", performer=row["authors"] if row else None,
        )
        return
    if kind == "rx":
        await q.answer("🩻 Analisando o livro…")
        await send_xray(update, context, key)


# --------------------------------------------------------------------------- comandos

async def cmd_read(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    s = svc(context)
    user_id, name = user_of(update)
    s.db.user(user_id, name)
    current = s.db.current_book(user_id)
    if not current or not current["book_key"].startswith("g"):
        await answer(update, "Você ainda não está lendo nada aqui. Mande o nome de um clássico ou toque em /surpresa. 📚")
        return
    await open_book(update, context, current["book_key"])


async def on_reply_note(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Resposta a uma página do leitor vira anotação."""
    msg = update.effective_message
    ref = msg.reply_to_message
    target = context.user_data.get("reader_msgs", {}).get(ref.message_id) if ref else None
    if not target:
        return
    s = svc(context)
    user_id, _ = user_of(update)
    key, page = target
    bt = await s.library.text(key)
    quote = textkit.best_quote(bt.page(page), bt.language) or ""
    s.db.add_note(user_id, key, page, quote, msg.text or "")
    extra = s.game.announce(s.game.after_note(user_id))
    await msg.reply_text(f"✍️ Anotação salva na página {page + 1}. Veja tudo em /notas." + (f"\n\n{extra}" if extra else ""))


async def cmd_shelf(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    s = svc(context)
    user_id, name = user_of(update)
    s.db.user(user_id, name)
    rows = s.db.shelf_list(user_id)
    if not rows:
        await answer(update, "📚 Sua estante está vazia. Busque um livro e toque em <b>🔖 Quero ler</b> ou <b>📖 Ler aqui</b>.")
        return
    lines, buttons = ["📚 <b>Sua estante</b>\n"], []
    for r in rows[:20]:
        title = short(r["title"] or r["book_key"], 45)
        bar = ""
        if r["total_pages"]:
            bar = f" {progress_bar(r['page'] + 1, r['total_pages'], 8)} {round(100 * (r['page'] + 1) / r['total_pages'])}%"
        lines.append(f"{STATUS.get(r['status'], r['status'])} · {esc(title)}{bar}")
        if len(buttons) < 10:
            target = f"ro:{r['book_key']}" if r["book_key"].startswith("g") and r["status"] != "want" else f"b:{r['book_key']}"
            buttons.append([Btn(f"{'▶' if target.startswith('ro') else 'ℹ'} {short(r['title'] or r['book_key'], 40)}", callback_data=target)])
    done = sum(r["status"] == "done" for r in rows)
    lines.append(f"\n<i>{len(rows)} livros · {done} lidos</i>")
    await answer(update, "\n".join(lines), Kb(buttons) if buttons else None)


async def cmd_notes(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    s = svc(context)
    user_id, name = user_of(update)
    notes = s.db.notes(user_id)
    if not notes:
        await answer(update, "✍️ Nenhuma nota ainda. No leitor, toque em <b>🔖 Destacar</b> ou responda a uma página com seu comentário.")
        return
    out, current = [f"# Minhas notas de leitura\n\n_Exportado pelo BiblioBot em {dt.date.today():%d/%m/%Y}_\n"], None
    for n in notes:
        if n["book_key"] != current:
            current = n["book_key"]
            out.append(f"\n## {n['title'] or current}\n_{n['authors'] or ''}_\n")
        if n["quote"]:
            out.append(f"> {n['quote']}\n")
        if n["comment"]:
            out.append(f"**Minha nota:** {n['comment']}\n")
        out.append(f"— página {n['page'] + 1}\n")
    data = "\n".join(out).encode("utf-8")
    preview = "\n".join(f"• <i>“{esc(short(n['quote'] or n['comment'], 90))}”</i>" for n in notes[-3:])
    await answer(update, f"✍️ <b>{len(notes)} notas</b>. As mais recentes:\n{preview}")
    await update.effective_chat.send_document(InputFile(io.BytesIO(data), filename="minhas-notas.md"),
                                              caption="📝 Suas notas em Markdown (abre no Obsidian, Notion, etc.)")


async def send_xray(update: Update, context: ContextTypes.DEFAULT_TYPE, key: str) -> None:
    s = svc(context)
    user_id, _ = user_of(update)
    try:
        bt = await s.library.text(key)
    except (NotAllowed, DownloadError, httpx.HTTPError) as error:
        await update.effective_chat.send_message(f"😕 Não consegui analisar: {esc(error)}")
        return
    x = _XRAYS.get(key)
    if x is None:
        x = await asyncio.to_thread(textkit.xray, bt.text)
        _XRAYS[key] = x
        while len(_XRAYS) > 32:
            _XRAYS.popitem(last=False)
    u = s.db.user(user_id)
    row = s.db.book(key)
    chars = ", ".join(f"{esc(n)} ({c})" for n, c in x.characters) or "—"
    top = ", ".join(esc(w) for w, _ in x.top_words[:8]) or "—"
    rare = ", ".join(esc(w) for w in x.hapax_sample) or "—"
    text = (
        f"🩻 <b>Raio-X · {esc(short(row['title'] if row else key, 60))}</b>\n\n"
        f"📏 <b>{_n(x.words)}</b> palavras · {_n(x.unique_words)} diferentes · {_n(x.sentences)} frases\n"
        f"⏱ Leitura no seu ritmo ({u.wpm} ppm): <b>{human_minutes(x.minutes(u.wpm))}</b>\n"
        f"📐 Frase média: {str(x.avg_sentence_words).replace('.', ',')} palavras\n"
        f"🧮 Legibilidade (Flesch): <b>{str(x.readability).replace('.', ',')}</b>, {x.readability_label}\n"
        f"💬 Diálogos: {round(x.dialogue_ratio * 100)}% dos parágrafos\n"
        f"🌈 Riqueza de vocabulário: {round(x.lexical_diversity * 100)}%\n\n"
        f"🎭 <b>Nomes mais citados:</b> {chars}\n"
        f"🔤 <b>Palavras-chave:</b> {top}\n"
        f"💎 <b>Palavras que aparecem uma única vez:</b> {rare}\n\n"
        f"📈 <b>Arco emocional</b> (início → fim)\n<code>{textkit.sparkline(x.emotional_arc)}</code>\n"
        f"<i>Estimativa pelo vocabulário de emoções: mais alto é trecho mais luminoso.</i>\n\n"
        f"🏔 <b>Frase mais longa</b> ({len(textkit.words(x.longest_sentence))} palavras):\n"
        f"<i>“{esc(short(x.longest_sentence, 350))}”</i>"
    )
    extra = s.game.announce(s.game.grant(user_id, "radiologista"))
    await update.effective_chat.send_message(text + (f"\n\n{extra}" if extra else ""))


def _n(value: int) -> str:
    return f"{value:,}".replace(",", ".")


async def cmd_xray(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    s = svc(context)
    user_id, _ = user_of(update)
    current = s.db.current_book(user_id)
    if not current or not current["book_key"].startswith("g"):
        await answer(update, "🩻 Abra um livro do Gutenberg primeiro (mande o título) e depois use /raiox.")
        return
    await send_xray(update, context, current["book_key"])


async def send_card(update: Update, context: ContextTypes.DEFAULT_TYPE, quote: str, key: str | None,
                    title: str | None = None, author: str | None = None) -> None:
    s = svc(context)
    user_id, _ = user_of(update)
    u = s.db.user(user_id)
    if key and (row := s.db.book(key)):
        title, author = row["title"], row["authors"]
    me = context.bot.username or "BiblioBot"
    png = await asyncio.to_thread(cards.quote_card, quote, title or "", author or "", u.card_theme, f"@{me}")
    await update.effective_chat.send_photo(InputFile(io.BytesIO(png), filename="citacao.png"),
                                           caption="🖼 Pronto para compartilhar. Mude as cores com /tema.")


async def cmd_card(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    text = " ".join(context.args or []).strip()
    if not text:
        await answer(update, "🖼 Use assim: <code>/cartao Sua frase favorita aqui — Autor</code>\nNo leitor, o botão <b>🖼 Cartão</b> escolhe a melhor frase da página.")
        return
    author = ""
    for sep in (" — ", " - ", " – "):
        if sep in text:
            text, author = text.rsplit(sep, 1)
            break
    await send_card(update, context, short(text, 600), None, title="", author=author or (update.effective_user.full_name or ""))


async def cmd_theme(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    rows = [[Btn(name.capitalize(), callback_data=f"tema:{name}")] for name in cards.THEMES]
    await answer(update, "🎨 Escolha as cores dos seus cartões:", Kb(rows))


async def on_theme(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    q = update.callback_query
    theme = q.data.split(":", 1)[1]
    if theme not in cards.THEMES:
        await q.answer()
        return
    user_id, _ = user_of(update)
    svc(context).db.set_user(user_id, card_theme=theme)
    await q.answer(f"Tema {theme} ativado ✨")
    await q.edit_message_text(f"🎨 Tema <b>{theme}</b> ativado para os próximos cartões.")
