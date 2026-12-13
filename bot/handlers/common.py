"""Início, ajuda, menu, perfil, preferências, admin e erros."""

from __future__ import annotations

import logging
import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from telegram import InlineKeyboardButton as Btn
from telegram import InlineKeyboardMarkup as Kb
from telegram import Update
from telegram.ext import ContextTypes

from ..services.gamification import ACHIEVEMENTS, LEVELS, level_of, progress_bar
from ..ui import HELP, WELCOME, answer, esc, languages_keyboard, main_menu, svc, user_of
from . import fun, reader, schedule, search

log = logging.getLogger(__name__)


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    s = svc(context)
    user_id, name = user_of(update)
    s.db.user(user_id, name)
    payload = (context.args or [""])[0]
    if re.fullmatch(r"[go][A-Za-z0-9]+", payload):
        await search.show_book(update, context, payload)
        return
    if m := re.fullmatch(r"r_(g\d+)_(\d+)", payload):
        await reader.open_book(update, context, m.group(1), int(m.group(2)))
        return
    first = (update.effective_user.first_name if update.effective_user else "") or "leitor(a)"
    await answer(update, WELCOME.format(name=esc(first)), main_menu())


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await answer(update, HELP.format(bot=esc(context.bot.username or "BiblioBot")))


async def on_menu(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    item = update.callback_query.data.split(":", 1)[1]
    context.args = []
    routes = {
        "estante": reader.cmd_shelf, "surpresa": search.cmd_surprise, "humor": search.cmd_mood,
        "quiz": fun.cmd_quiz, "velocidade": fun.cmd_speed, "gotas": schedule.cmd_drip,
        "perfil": cmd_profile, "ajuda": cmd_help, "oraculo": fun.cmd_oracle,
    }
    if item == "buscar":
        await answer(update, "🔎 Mande o título, o autor, um ISBN ou um DOI.")
        return
    handler = routes.get(item)
    if handler:
        await handler(update, context)
    else:
        await update.callback_query.answer()


async def cmd_profile(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    s = svc(context)
    user_id, name = user_of(update)
    u = s.db.user(user_id, name)
    index, level, nxt = level_of(u.xp)
    bar = progress_bar(u.xp - LEVELS[index][0], (nxt or u.xp) - LEVELS[index][0] or 1)
    shelf = s.db.shelf_list(user_id)
    done = sum(r["status"] == "done" for r in shelf)
    reading = sum(r["status"] == "reading" for r in shelf)
    got = s.db.achievements(user_id)
    badges = " ".join(ACHIEVEMENTS[c].name.split(" ")[0] for c in got if c in ACHIEVEMENTS) or "nenhuma ainda"
    accuracy = f"{round(100 * u.quiz_right / u.quiz_total)}%" if u.quiz_total else "—"
    text = (
        f"👤 <b>{esc(name or 'Leitor(a)')}</b>\n{level}\n"
        f"<code>{bar}</code> {u.xp} XP" + (f" · próximo nível em {nxt - u.xp}" if nxt else " · nível máximo!") + "\n\n"
        f"🔥 Sequência: <b>{u.streak}</b> dia(s) · recorde {u.best_streak}\n"
        f"📄 Páginas lidas: <b>{u.pages_total}</b> · hoje {u.pages_today}\n"
        f"📚 Livros: {done} lidos · {reading} em leitura · {len(shelf)} na estante\n"
        f"🧩 Quiz: {u.quiz_right}/{u.quiz_total} ({accuracy})\n"
        f"⏱ Velocidade: {u.wpm} palavras/min\n"
        f"🌐 Idiomas: {', '.join(u.languages) or 'todos'} · 🕐 {esc(u.tz)}\n\n"
        f"🏆 <b>Conquistas ({len(got)}/{len(ACHIEVEMENTS)}):</b> {badges}"
    )
    await answer(update, text, Kb([[Btn("🏆 Ver todas as conquistas", callback_data="ach")]]))


async def on_achievements(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    s = svc(context)
    user_id, _ = user_of(update)
    got = set(s.db.achievements(user_id))
    lines = ["🏆 <b>Conquistas</b>\n"]
    for code, a in ACHIEVEMENTS.items():
        lines.append(f"{'✅' if code in got else '🔒'} {a.name}: <i>{a.description}</i>")
    await answer(update, "\n".join(lines))


async def cmd_languages(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user_id, _ = user_of(update)
    u = svc(context).db.user(user_id)
    await answer(update, "🌐 <b>Em quais idiomas você quer livros?</b> Toque para marcar ou desmarcar.", languages_keyboard(u.languages))


async def on_language(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    s = svc(context)
    q = update.callback_query
    code = q.data.split(":", 1)[1]
    user_id, _ = user_of(update)
    langs = s.db.user(user_id).languages
    if code == "all":
        langs = []
    elif code in langs:
        langs = [x for x in langs if x != code]
    else:
        langs = [x for x in langs if x] + [code]
    s.db.set_user(user_id, languages=",".join(langs))
    await q.answer("Salvo ✅")
    await q.edit_message_reply_markup(languages_keyboard(langs))


async def cmd_timezone(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    s = svc(context)
    user_id, _ = user_of(update)
    tz = " ".join(context.args or []).strip()
    if not tz:
        await answer(update, f"🕐 Seu fuso é <b>{esc(s.db.user(user_id).tz)}</b>. Para mudar: <code>/fuso America/Sao_Paulo</code>")
        return
    try:
        ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError):
        await answer(update, "Fuso não reconhecido. Exemplos: America/Bahia, America/Sao_Paulo, America/Manaus, Europe/Lisbon.")
        return
    s.db.set_user(user_id, tz=tz)
    d = s.db.drip(user_id)
    if d["active"]:
        schedule.schedule_drip(context.application, user_id, d["hhmm"], tz)
    await answer(update, f"🕐 Fuso atualizado para <b>{esc(tz)}</b>.")


async def cmd_admin(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    s = svc(context)
    user_id, _ = user_of(update)
    if user_id not in s.config.admin_ids:
        return
    totals = s.db.totals()
    lines = ["🛠 <b>Painel</b>"] + [f"• {k.replace('_', ' ')}: <b>{v}</b>" for k, v in totals.items()]
    jobs = len(context.application.job_queue.jobs()) if context.application.job_queue else 0
    lines.append(f"• tarefas agendadas: <b>{jobs}</b>")
    await answer(update, "\n".join(lines))


async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    log.exception("Erro ao processar update", exc_info=context.error)
    if isinstance(update, Update) and update.effective_chat:
        try:
            await update.effective_chat.send_message("😵 Algo deu errado aqui. Já registrei o problema. Tente de novo em instantes.")
        except Exception:
            pass
