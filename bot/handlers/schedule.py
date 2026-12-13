"""Gotas diárias (leitura em doses) e clubes de leitura em grupo."""

from __future__ import annotations

import datetime as dt
import io
import logging
import random
import re
import time
from zoneinfo import ZoneInfo

import httpx
from telegram import InlineKeyboardButton as Btn
from telegram import InlineKeyboardMarkup as Kb
from telegram import InputFile, Update
from telegram.constants import ChatType
from telegram.error import Forbidden
from telegram.ext import Application, ContextTypes

from nucleo.storage import DownloadError

from ..services import cards
from ..services.gamification import XP_BOOK, XP_DRIP, XP_PAGE
from ..services.library import BookText, NotAllowed
from ..ui import answer, esc, short, svc, user_of

log = logging.getLogger(__name__)

HOURS = ["06:00", "07:00", "08:00", "12:00", "19:00", "21:00", "22:00", "23:00"]
MINUTES = [5, 10, 15, 30]
CHARS_PER_WORD = 6

QUESTIONS = [
    "Que frase do trecho de hoje você levaria para a vida?",
    "Qual personagem você entendeu melhor hoje? Por quê?",
    "O que você acha que vai acontecer no próximo trecho?",
    "Se pudesse mudar uma decisão de alguém neste trecho, qual seria?",
    "O trecho de hoje lembrou algum filme, música ou situação real?",
    "Qual palavra resume o clima do trecho de hoje?",
    "Com quem do grupo você acha que tal personagem se daria bem? 😄",
    "Algum detalhe do texto te surpreendeu hoje?",
]


def _time(hhmm: str, tz: str) -> dt.time:
    h, m = (int(x) for x in hhmm.split(":"))
    try:
        zone = ZoneInfo(tz)
    except Exception:
        zone = ZoneInfo("UTC")
    return dt.time(h, m, tzinfo=zone)


def _chunks(text: str, limit: int = 3800) -> list[str]:
    out, current = [], ""
    for para in text.split("\n\n"):
        if len(current) + len(para) + 2 > limit and current:
            out.append(current)
            current = ""
        while len(para) > limit:
            cut = para.rfind(" ", 0, limit)  # entidades HTML (&amp;) nunca têm espaço
            cut = cut if cut > 0 else limit
            out.append(para[:cut])
            para = para[cut:].lstrip()
        current = f"{current}\n\n{para}" if current else para
    if current:
        out.append(current)
    return out


async def send_certificate(bot, chat_id: int, name: str, title: str, author: str, pages: int, started: float | None) -> None:
    import asyncio
    days = max(1, round((time.time() - (started or time.time())) / 86400))
    png = await asyncio.to_thread(cards.certificate, name, title, author, pages, days)
    await bot.send_photo(chat_id, InputFile(io.BytesIO(png), filename="certificado.png"),
                         caption=f"🎓 <b>Fim de {esc(title)}!</b> +{XP_BOOK} XP. Aqui está seu certificado.")


# =========================================================================== gotas

def schedule_drip(app: Application, user_id: int, hhmm: str, tz: str) -> None:
    if app.job_queue is None:
        return
    for job in app.job_queue.get_jobs_by_name(f"drip:{user_id}"):
        job.schedule_removal()
    app.job_queue.run_daily(drip_job, time=_time(hhmm, tz), name=f"drip:{user_id}", data=user_id,
                            chat_id=user_id, user_id=user_id)


def unschedule_drip(app: Application, user_id: int) -> None:
    if app.job_queue is None:
        return
    for job in app.job_queue.get_jobs_by_name(f"drip:{user_id}"):
        job.schedule_removal()


def _drip_text(context: ContextTypes.DEFAULT_TYPE, user_id: int) -> tuple[str, Kb]:
    s = svc(context)
    d = s.db.drip(user_id)
    u = s.db.user(user_id)
    current = s.db.current_book(user_id)
    key = d["book_key"] or (current["book_key"] if current else None)
    row = s.db.book(key) if key else None
    status = "✅ ativas" if d["active"] else "⏸ pausadas"
    words = d["minutes"] * u.wpm
    text = (
        "💧 <b>Gotas diárias</b>\n\nTodo dia, no horário escolhido, eu te mando a continuação do seu livro "
        f"no tamanho certo para o seu tempo.\n\n<b>Status:</b> {status}\n"
        f"<b>Livro:</b> {esc(short(row['title'], 60)) if row else '— (abra um livro do Gutenberg primeiro)'}\n"
        f"<b>Horário:</b> {d['hhmm']} ({esc(u.tz)})\n<b>Dose:</b> {d['minutes']} min ≈ {words} palavras"
    )
    rows = [
        [Btn(("• " if d["hhmm"] == h else "") + h, callback_data=f"gt:h:{h.replace(':', '')}") for h in HOURS[:4]],
        [Btn(("• " if d["hhmm"] == h else "") + h, callback_data=f"gt:h:{h.replace(':', '')}") for h in HOURS[4:]],
        [Btn(("• " if d["minutes"] == m else "") + f"{m} min", callback_data=f"gt:m:{m}") for m in MINUTES],
        [Btn("⏸ Pausar" if d["active"] else "▶ Ativar", callback_data="gt:off" if d["active"] else "gt:on"),
         Btn("💧 Uma gota agora", callback_data="gt:now")],
    ]
    return text, Kb(rows)


async def cmd_drip(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user_id, name = user_of(update)
    svc(context).db.user(user_id, name)
    text, markup = _drip_text(context, user_id)
    await answer(update, text, markup)


async def on_drip(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    s = svc(context)
    q = update.callback_query
    parts = q.data.split(":")
    user_id, _ = user_of(update)
    d = s.db.drip(user_id)
    u = s.db.user(user_id)
    action = parts[1]
    if action == "h":
        s.db.set_drip(user_id, hhmm=f"{parts[2][:2]}:{parts[2][2:]}")
    elif action == "m":
        s.db.set_drip(user_id, minutes=int(parts[2]))
    elif action in ("on", "now"):
        current = s.db.current_book(user_id)
        key = d["book_key"] if action == "now" and d["book_key"] else (current["book_key"] if current else None)
        if not key or not key.startswith("g"):
            await q.answer("Abra um livro do Gutenberg no leitor primeiro (📖 Ler aqui).", show_alert=True)
            return
        s.db.set_drip(user_id, book_key=key)
        if action == "on":
            s.db.set_drip(user_id, active=1)
            extra = s.game.announce(s.game.grant(user_id, "gotas"))
            if extra:
                await update.effective_chat.send_message(extra)
        else:
            await q.answer("💧 Pingando…")
            await deliver_drip(context, user_id)
            return
    elif action == "off":
        s.db.set_drip(user_id, active=0)
    d = s.db.drip(user_id)
    if d["active"]:
        schedule_drip(context.application, user_id, d["hhmm"], u.tz)
    else:
        unschedule_drip(context.application, user_id)
    await q.answer("Salvo ✅")
    text, markup = _drip_text(context, user_id)
    await q.edit_message_text(text, reply_markup=markup)


async def drip_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    await deliver_drip(context, context.job.data)


async def deliver_drip(context: ContextTypes.DEFAULT_TYPE, user_id: int) -> None:
    s = svc(context)
    d = s.db.drip(user_id)
    key = d["book_key"]
    if not key:
        return
    try:
        bt = await s.library.text(key)
    except (NotAllowed, DownloadError, httpx.HTTPError) as error:
        log.warning("gota sem texto %s: %s", key, error)
        return
    u = s.db.user(user_id)
    shelf = s.db.shelf_get(user_id, key)
    start = (shelf["page"] + 1) if shelf else 0
    if start >= bt.total:
        await context.bot.send_message(user_id, "💧 Você já terminou este livro! Escolha outro e reative em /gotas.")
        s.db.set_drip(user_id, active=0)
        unschedule_drip(context.application, user_id)
        return
    budget = d["minutes"] * u.wpm * CHARS_PER_WORD
    pages, size, p = [], 0, start
    while p < bt.total and (size < budget or not pages):
        pages.append(bt.page(p))
        size += len(pages[-1])
        p += 1
    last = p - 1
    row = s.db.book(key)
    header = f"💧 <b>Sua gota de hoje</b> · {esc(short(row['title'] if row else key, 60))}\n<i>Páginas {start + 1}–{last + 1} de {bt.total}</i>\n\n"
    chunks = _chunks(esc("\n\n".join(pages)))
    try:
        for i, chunk in enumerate(chunks):
            markup = None
            if i == len(chunks) - 1:
                markup = Kb([[Btn("▶ Continuar no leitor", callback_data=f"rp:{key}:{min(last + 1, bt.total - 1)}")]])
            await context.bot.send_message(user_id, (header if i == 0 else "") + chunk, reply_markup=markup)
    except Forbidden:
        s.db.set_drip(user_id, active=0)
        unschedule_drip(context.application, user_id)
        return
    await _record_job_reading(context, user_id, bt, last, bonus=XP_DRIP)


async def _record_job_reading(context: ContextTypes.DEFAULT_TYPE, user_id: int, bt: BookText, last: int, bonus: int = 0) -> None:
    s = svc(context)
    new_pages, finished = s.db.shelf_progress(user_id, bt.key, last, bt.total)
    u = s.db.user(user_id)
    try:
        now = dt.datetime.now(ZoneInfo(u.tz))
    except Exception:
        now = dt.datetime.now()
    notes = []
    if new_pages:
        s.db.register_reading(user_id, new_pages, now.date())
    before, after = s.db.add_xp(user_id, new_pages * XP_PAGE + bonus + (XP_BOOK if finished else 0))
    notes.append(s.game.level_up(before, after))
    notes.append(s.game.announce(s.game.after_reading(user_id, hour=now.hour)))
    if finished:
        notes.append(s.game.announce(s.game.after_finishing(user_id)))
        row, shelf = s.db.book(bt.key), s.db.shelf_get(user_id, bt.key)
        await send_certificate(context.bot, user_id, u.name, row["title"] if row else bt.key, row["authors"] if row else "",
                               bt.total, shelf["started_at"] if shelf else None)
    text = "\n".join(n for n in notes if n)
    if text:
        await context.bot.send_message(user_id, text)


# =========================================================================== clube

def schedule_club(app: Application, chat_id: int, hhmm: str, tz: str) -> None:
    if app.job_queue is None:
        return
    for job in app.job_queue.get_jobs_by_name(f"club:{chat_id}"):
        job.schedule_removal()
    app.job_queue.run_daily(club_job, time=_time(hhmm, tz), name=f"club:{chat_id}", data=chat_id, chat_id=chat_id)


def _is_group(update: Update) -> bool:
    return update.effective_chat.type in (ChatType.GROUP, ChatType.SUPERGROUP)


async def _is_admin(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    member = await context.bot.get_chat_member(update.effective_chat.id, update.effective_user.id)
    return member.status in ("administrator", "creator")


async def _guard(update: Update, context: ContextTypes.DEFAULT_TYPE, admin: bool = True) -> bool:
    if not _is_group(update):
        await answer(update, "👥 Os clubes de leitura funcionam em grupos. Me adicione a um grupo e use /clube lá.")
        return False
    if admin and not await _is_admin(update, context):
        await answer(update, "🔐 Só administradores do grupo podem configurar o clube.")
        return False
    return True


async def cmd_club(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    s = svc(context)
    if not await _guard(update, context):
        return
    query = " ".join(context.args or []).strip()
    if not query:
        club = s.db.club(update.effective_chat.id)
        if club and club["book_key"]:
            await club_status(update, context)
        else:
            await answer(update, "👥 Use <code>/clube título ou autor</code> para escolher o livro do clube.\n"
                                 "Depois: /clube_ritmo páginas HH:MM · /clube_agora · /clube_placar · /clube_parar")
        return
    await update.effective_chat.send_chat_action("typing")
    book = None
    if m := re.fullmatch(r"g?(\d+)", query):
        book = await s.library.fetch_gbook(f"g{m.group(1)}")
    else:
        try:
            result = await s.library.search_free(query, [])
            book = next((b for b in result.results if s.library.can_download(b)[0] and b.text_url), None)
        except httpx.HTTPError:
            book = None
    if not book:
        await answer(update, "😕 Não achei um livro em domínio público com esse nome.")
        return
    ok, why = s.library.can_download(book)
    if not ok:
        await answer(update, f"🚫 {esc(why)}")
        return
    try:
        bt = await s.library.text(book.key)
    except (NotAllowed, DownloadError, httpx.HTTPError):
        await answer(update, "😕 Não consegui preparar o texto do livro agora.")
        return
    chat_id = update.effective_chat.id
    s.db.set_club(chat_id, book_key=book.key, page=0, day=0, active=1, created_by=update.effective_user.id)
    club = s.db.club(chat_id)
    schedule_club(context.application, chat_id, club["hhmm"], s.config.default_tz)
    days = -(-bt.total // club["pages_per_day"])
    await answer(update, (
        f"👥📚 <b>Clube de leitura criado!</b>\n\n<b>{esc(book.title)}</b>\n✍️ {esc(book.author_names)}\n\n"
        f"Todo dia às <b>{club['hhmm']}</b> eu posto {club['pages_per_day']} páginas aqui, com uma pergunta para debate. "
        f"São {bt.total} páginas: cerca de {days} dias de leitura juntos.\n\nQuem vai participar?"
    ), Kb([[Btn("🙋 Participar", callback_data="cj")]]))


async def cmd_club_pace(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    s = svc(context)
    if not await _guard(update, context):
        return
    args = context.args or []
    pages = next((int(a) for a in args if a.isdigit()), None)
    hhmm = next((a for a in args if re.fullmatch(r"\d{1,2}:\d{2}", a)), None)
    if not pages and not hhmm:
        await answer(update, "Use assim: <code>/clube_ritmo 5 20:30</code> (páginas por dia e horário).")
        return
    fields = {}
    if pages:
        fields["pages_per_day"] = max(1, min(30, pages))
    if hhmm:
        h, m = hhmm.split(":")
        if not (0 <= int(h) < 24 and 0 <= int(m) < 60):
            await answer(update, "Horário inválido.")
            return
        fields["hhmm"] = f"{int(h):02d}:{m}"
    s.db.set_club(update.effective_chat.id, **fields)
    club = s.db.club(update.effective_chat.id)
    if club["active"] and club["book_key"]:
        schedule_club(context.application, update.effective_chat.id, club["hhmm"], s.config.default_tz)
    await answer(update, f"⏰ Ritmo do clube: <b>{club['pages_per_day']} páginas</b> por dia às <b>{club['hhmm']}</b>.")


async def cmd_club_now(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _guard(update, context):
        return
    if not svc(context).db.club(update.effective_chat.id):
        await answer(update, "Crie o clube primeiro com /clube título.")
        return
    await post_club(context, update.effective_chat.id)


async def cmd_club_stop(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    s = svc(context)
    if not await _guard(update, context):
        return
    s.db.set_club(update.effective_chat.id, active=0)
    if context.application.job_queue:
        for job in context.application.job_queue.get_jobs_by_name(f"club:{update.effective_chat.id}"):
            job.schedule_removal()
    await answer(update, "⏸ Clube pausado. Use /clube título para começar outro livro.")


async def club_status(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await cmd_club_board(update, context)


async def cmd_club_board(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    s = svc(context)
    if not await _guard(update, context, admin=False):
        return
    club = s.db.club(update.effective_chat.id)
    if not club or not club["book_key"]:
        await answer(update, "Este grupo ainda não tem clube. Um admin pode criar com /clube título.")
        return
    row = s.db.book(club["book_key"])
    members = s.db.club_members(update.effective_chat.id)
    ranking = []
    for m in members:
        shelf = s.db.shelf_get(m["user_id"], club["book_key"])
        page = max(shelf["max_page"] + 1 if shelf else 0, 0)
        ranking.append((max(page, club["page"]), m["name"] or str(m["user_id"])))
    ranking.sort(reverse=True)
    medals = ["🥇", "🥈", "🥉"]
    lines = [f"🏆 <b>Placar do clube</b> · {esc(short(row['title'] if row else club['book_key'], 50))}",
             f"<i>O clube está na página {club['page']} · dia {club['day']}</i>\n"]
    for i, (page, name) in enumerate(ranking[:15]):
        lines.append(f"{medals[i] if i < 3 else '▫️'} {esc(name)}: página {page}")
    if not ranking:
        lines.append("Ninguém entrou ainda. Toque em 🙋 Participar!")
    await answer(update, "\n".join(lines), Kb([[Btn("🙋 Participar", callback_data="cj")]]))


async def on_club_join(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    s = svc(context)
    q = update.callback_query
    user_id, name = user_of(update)
    if not s.db.club(update.effective_chat.id):
        await q.answer("Este grupo não tem clube ativo.", show_alert=True)
        return
    s.db.user(user_id, name)
    new = s.db.join_club(update.effective_chat.id, user_id, name)
    s.game.grant(user_id, "clube")
    await q.answer("Bem-vindo(a) ao clube! 📚" if new else "Você já participa. 😉")
    if new:
        await update.effective_chat.send_message(f"🙋 {esc(name)} entrou no clube!")


async def club_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    await post_club(context, context.job.data)


async def post_club(context: ContextTypes.DEFAULT_TYPE, chat_id: int) -> None:
    s = svc(context)
    club = s.db.club(chat_id)
    if not club or not club["active"] or not club["book_key"]:
        return
    try:
        bt = await s.library.text(club["book_key"])
    except (NotAllowed, DownloadError, httpx.HTTPError) as error:
        log.warning("clube sem texto: %s", error)
        return
    start = club["page"]
    end = min(bt.total, start + club["pages_per_day"])
    day = club["day"] + 1
    row = s.db.book(club["book_key"])
    title = row["title"] if row else club["book_key"]
    me = context.bot.username or ""
    body = esc("\n\n".join(bt.page(p) for p in range(start, end)))
    header = f"📚 <b>Clube de leitura · dia {day}</b>\n<b>{esc(short(title, 60))}</b> · páginas {start + 1}–{end} de {bt.total}\n\n"
    chunks = _chunks(body)
    try:
        for i, chunk in enumerate(chunks):
            markup = None
            if i == len(chunks) - 1 and me:
                markup = Kb([[Btn("📖 Continuar sozinho no bot", url=f"https://t.me/{me}?start=r_{club['book_key']}_{end}")]])
            await context.bot.send_message(chat_id, (header if i == 0 else "") + chunk, reply_markup=markup)
        question = random.Random(f"{chat_id}:{day}").choice(QUESTIONS)
        await context.bot.send_message(chat_id, f"💬 <b>Pergunta do dia:</b> {question}")
        await context.bot.send_poll(chat_id, "Como foi a leitura de hoje?",
                                    ["😍 Amei", "🙂 Gostei", "😐 Mais ou menos", "😴 Arrastado", "⏳ Ainda vou ler"])
    except Forbidden:
        s.db.set_club(chat_id, active=0)
        return
    finished = end >= bt.total
    s.db.set_club(chat_id, page=end, day=day, active=0 if finished else 1)
    if finished:
        await context.bot.send_message(chat_id, f"🎉 <b>O clube terminou {esc(title)}!</b> Parabéns a todos. Usem /clube_placar e escolham o próximo com /clube.")
        if context.application.job_queue:
            for job in context.application.job_queue.get_jobs_by_name(f"club:{chat_id}"):
                job.schedule_removal()


# =========================================================================== restauração

def restore_jobs(app: Application) -> None:
    s = app.bot_data["svc"]
    for d in s.db.active_drips():
        schedule_drip(app, d["user_id"], d["hhmm"], s.db.user(d["user_id"]).tz)
    for c in s.db.active_clubs():
        schedule_club(app, c["chat_id"], c["hhmm"], s.config.default_tz)
