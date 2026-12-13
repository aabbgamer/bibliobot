"""Oráculo literário, quiz e teste de velocidade de leitura."""

from __future__ import annotations

import logging
import random
import time

import httpx
from telegram import InlineKeyboardButton as Btn
from telegram import InlineKeyboardMarkup as Kb
from telegram import Update
from telegram.ext import ContextTypes

from nucleo import textkit
from nucleo.storage import DownloadError

from ..services.extras import SPEED_PASSAGE, SPEED_WORDS, human_minutes, oracle, speed_label, wpm_from_seconds
from ..services.gamification import XP_ORACLE, XP_QUIZ
from ..services.library import NotAllowed
from ..ui import answer, esc, short, svc, user_of
from .reader import open_book, send_card

log = logging.getLogger(__name__)
_clock = time.monotonic  # trocável nos testes


# --------------------------------------------------------------------------- oráculo

async def _oracle_book(context: ContextTypes.DEFAULT_TYPE, user_id: int) -> str | None:
    s = svc(context)
    if key := context.user_data.pop("oracle_book", None):
        return key
    current = s.db.current_book(user_id)
    if current and current["book_key"].startswith("g"):
        return current["book_key"]
    cached = s.library.cached_text_keys()
    if cached:
        return random.choice(cached)
    try:
        page = await s.library.search_free(None, s.db.user(user_id).languages, page=1)
    except httpx.HTTPError:
        return None
    allowed = [b for b in page.results if s.library.can_download(b)[0] and b.text_url]
    return random.choice(allowed).key if allowed else None


async def cmd_oracle(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    question = " ".join(context.args or []).strip()
    if not question:
        context.user_data["awaiting"] = "oraculo"
        await answer(update, "🔮 <b>Faça sua pergunta ao oráculo.</b>\nEscreva na próxima mensagem. Um livro vai responder.")
        return
    await ask_oracle(update, context, question)


async def on_oracle_from_book(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    key = update.callback_query.data.split(":", 1)[1]
    context.user_data["oracle_book"] = key
    context.user_data["awaiting"] = "oraculo"
    await answer(update, "🔮 Este livro vai responder. <b>Qual é a sua pergunta?</b>")


async def ask_oracle(update: Update, context: ContextTypes.DEFAULT_TYPE, question: str) -> None:
    s = svc(context)
    user_id, name = user_of(update)
    u = s.db.user(user_id, name)
    await update.effective_chat.send_chat_action("typing")
    key = await _oracle_book(context, user_id)
    if not key:
        await answer(update, "🔮 O oráculo está em silêncio agora. Tente de novo em instantes.")
        return
    try:
        bt = await s.library.text(key)
    except (NotAllowed, DownloadError, httpx.HTTPError):
        await answer(update, "🔮 O livro escolhido não quis falar. Tente de novo.")
        return
    omen = oracle(bt, question, user_id, s.library.today(u.tz))
    if not omen:
        await answer(update, "🔮 As páginas estão em branco hoje…")
        return
    row = s.db.book(key)
    page = bt.page_of(omen.offset)
    text = (
        f"🔮 <i>Você perguntou:</i> {esc(short(question, 200))}\n\n"
        f"📜 <b>“{esc(omen.sentence)}”</b>\n\n"
        f"— {esc(row['title'] if row else key)}, {esc(row['authors'] if row else '')}, página {page + 1}"
    )
    context.user_data["last_omen"] = {"key": key, "sentence": omen.sentence}
    markup = Kb([[Btn("🖼 Virar cartão", callback_data="oc"), Btn("📖 Ler o contexto", callback_data=f"rp:{key}:{page}")]])
    await answer(update, text, markup)
    s.db.log(user_id, "oracle")
    before, after = s.db.add_xp(user_id, XP_ORACLE)
    extra = "\n".join(x for x in (s.game.announce(s.game.grant(user_id, "oraculo")), s.game.level_up(before, after)) if x)
    if extra:
        await update.effective_chat.send_message(extra)


async def on_oracle_card(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    omen = context.user_data.get("last_omen")
    if not omen:
        await update.callback_query.answer("Pergunte ao oráculo de novo.", show_alert=True)
        return
    await update.callback_query.answer("🎨 Desenhando…")
    await send_card(update, context, omen["sentence"], omen["key"])


async def on_open_at(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    _, key, page = update.callback_query.data.split(":")
    await open_book(update, context, key, int(page))


# --------------------------------------------------------------------------- quiz

async def _seed_catalogue(context: ContextTypes.DEFAULT_TYPE, user_id: int) -> None:
    s = svc(context)
    try:
        await s.library.search_free(None, s.db.user(user_id).languages, page=random.randint(1, 3))
    except httpx.HTTPError:
        pass


async def cmd_quiz(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    s = svc(context)
    user_id, name = user_of(update)
    s.db.user(user_id, name)
    if update.callback_query:
        await update.callback_query.answer()
    kind = context.args[0] if context.args else None
    q = await s.quiz.make(kind)
    if q is None:
        await _seed_catalogue(context, user_id)
        q = await s.quiz.make(kind)
    if q is None:
        await update.effective_chat.send_message("🧩 Ainda não tenho livros suficientes para um quiz. Abra um livro e tente de novo!")
        return
    labels = {"trecho": "📜 De que livro é?", "autor": "✍️ Quem escreveu?", "lacuna": "🔤 Complete a frase"}
    msg = await update.effective_chat.send_poll(
        question=q.question, options=q.options, type="quiz", correct_option_id=q.correct,
        explanation=q.explanation, is_anonymous=False,
    )
    s.db.save_poll(msg.poll.id, update.effective_chat.id, q.correct, q.kind)
    log.debug("quiz %s enviado (%s)", msg.poll.id, labels.get(q.kind))


async def on_poll_answer(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    s = svc(context)
    pa = update.poll_answer
    row = s.db.poll(pa.poll_id)
    if not row or not pa.user or not pa.option_ids:
        return
    user_id = pa.user.id
    u = s.db.user(user_id, pa.user.full_name)
    right = pa.option_ids[0] == row["correct"]
    s.db.set_user(user_id, quiz_total=u.quiz_total + 1, quiz_right=u.quiz_right + int(right),
                  quiz_run=u.quiz_run + 1 if right else 0)
    notes = []
    if right:
        before, after = s.db.add_xp(user_id, XP_QUIZ)
        notes.append(s.game.level_up(before, after))
    notes.append(s.game.announce(s.game.after_quiz(user_id)))
    if row["chat_id"] > 0:  # conversa privada: feedback e próxima pergunta
        u = s.db.user(user_id)
        head = f"✅ Acertou! +{XP_QUIZ} XP · sequência: {u.quiz_run} 🔥" if right else "❌ Errou, mas a próxima é sua!"
        text = "\n".join([head] + [n for n in notes if n])
        await context.bot.send_message(row["chat_id"], text, reply_markup=Kb([[Btn("🧩 Próxima pergunta", callback_data="m:quiz")]]))
    elif any(notes):
        log.debug("conquistas silenciosas em grupo para %s", user_id)


# --------------------------------------------------------------------------- velocidade

async def cmd_speed(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.callback_query:
        await update.callback_query.answer()
    context.user_data["speed_ready"] = True
    await update.effective_chat.send_message(
        f"⏱ <b>Teste de velocidade de leitura</b>\n\nVou te mostrar um texto de {SPEED_WORDS} palavras. "
        "Leia no seu ritmo normal, sem pular, e toque em <b>Terminei</b> no fim.",
        reply_markup=Kb([[Btn("▶ Começar", callback_data="vel:go")]]),
    )


async def on_speed(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    s = svc(context)
    q = update.callback_query
    action = q.data.split(":", 1)[1]
    user_id, name = user_of(update)
    if action == "go":
        await q.answer("Valendo! 📖")
        context.user_data["speed_start"] = _clock()
        await q.edit_message_text(
            f"📖 <b>A livraria da chuva</b>\n\n{esc(SPEED_PASSAGE)}",
            reply_markup=Kb([[Btn("✅ Terminei", callback_data="vel:done")]]),
        )
        return
    start = context.user_data.pop("speed_start", None)
    if start is None:
        await q.answer("Comece o teste de novo com /velocidade.", show_alert=True)
        return
    seconds = _clock() - start
    wpm = wpm_from_seconds(seconds)
    s.db.user(user_id, name)
    s.db.set_user(user_id, wpm=wpm)
    await q.answer(f"{wpm} palavras por minuto!")
    examples = []
    for title, words in (("um conto de 3 mil palavras", 3000), ("uma novela de 30 mil", 30000), ("um romance de 90 mil", 90000)):
        examples.append(f"• {title}: <b>{human_minutes(words // wpm)}</b>")
    extra = s.game.announce(s.game.grant(user_id, "relampago")) if 400 <= wpm < 1000 else ""
    await q.edit_message_text(
        f"⏱ <b>{wpm} palavras por minuto</b> · {speed_label(wpm)}\n"
        f"<i>(média de adultos: 200 a 250 ppm)</i>\n\nNo seu ritmo:\n" + "\n".join(examples) +
        "\n\nAgora o leitor, as gotas diárias e o Raio-X usam a sua velocidade. 🎯" + (f"\n\n{extra}" if extra else "")
    )


def quote_of_page(text: str, lang: str) -> str:
    return textkit.best_quote(text, lang) or short(text, 280)
