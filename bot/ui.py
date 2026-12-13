"""Textos, teclados e utilidades de interface (pt-BR)."""

from __future__ import annotations

import html
import textwrap
from dataclasses import dataclass

import httpx
from telegram import InlineKeyboardButton as Btn
from telegram import InlineKeyboardMarkup as Kb
from telegram import Update
from telegram.ext import ContextTypes

from .config import Config
from .db import Database
from .services.gamification import Gamification
from .services.extras import Narrator
from .services.library import Library
from .services.quiz import QuizMaker

LANG_NAMES = {"pt": "🇧🇷 Português", "en": "🇬🇧 Inglês", "es": "🇪🇸 Espanhol", "fr": "🇫🇷 Francês", "de": "🇩🇪 Alemão", "it": "🇮🇹 Italiano"}

MOODS = {
    "aventura": ("🗺 Aventura", "adventure"),
    "romance": ("💘 Romance", "love"),
    "terror": ("👻 Terror", "horror"),
    "misterio": ("🕵️ Mistério", "detective"),
    "filosofia": ("🤔 Filosofia", "philosophy"),
    "ficcao": ("🚀 Ficção científica", "science fiction"),
    "poesia": ("🪶 Poesia", "poetry"),
    "humor": ("😂 Humor", "humor"),
    "infantil": ("🧸 Infantil", "children"),
    "historia": ("🏺 História", "history"),
}


@dataclass
class Services:
    config: Config
    db: Database
    library: Library
    game: Gamification
    quiz: QuizMaker
    narrator: Narrator
    client: httpx.AsyncClient


def svc(context: ContextTypes.DEFAULT_TYPE) -> Services:
    return context.application.bot_data["svc"]


def esc(s: object) -> str:
    return html.escape(str(s), quote=False)


def short(s: str, n: int) -> str:
    return textwrap.shorten(s, n, placeholder="…")


def user_of(update: Update):
    u = update.effective_user
    return u.id, (u.full_name if u else "")


WELCOME = (
    "📚 <b>Bem-vindo(a) ao BiblioBot, {name}!</b>\n\n"
    "Sou uma biblioteca inteira dentro do Telegram, só com livros legais:\n"
    "• <b>Project Gutenberg</b>: mais de 70 mil clássicos em domínio público, para ler aqui ou baixar.\n"
    "• <b>Open Library</b>: catálogo mundial, capas e empréstimo gratuito.\n"
    "• <b>Artigos científicos</b> de acesso aberto por DOI ou arXiv.\n\n"
    "É só me mandar o nome de um livro, um autor, um ISBN, um DOI ou uma foto do código de barras."
)

HELP = (
    "<b>Como usar</b>\n\n"
    "🔎 <b>Buscar:</b> mande o título ou autor (ou /buscar texto).\n"
    "🏷 <b>ISBN:</b> mande o número ou uma foto do código de barras.\n"
    "🎓 <b>Artigo:</b> mande um DOI, link do arXiv ou /artigo.\n"
    "📖 <b>Ler no chat:</b> /ler continua o livro atual. Responda a uma página para anotar.\n"
    "📚 <b>Estante:</b> /estante · <b>Notas:</b> /notas (exporta em Markdown).\n"
    "💧 <b>Gotas diárias:</b> /gotas manda um trecho todo dia no horário que você escolher.\n"
    "🩻 <b>Raio-X:</b> /raiox mostra estatísticas e o arco emocional do livro.\n"
    "🔮 <b>Oráculo:</b> /oraculo sua pergunta, e um livro responde.\n"
    "🧩 <b>Quiz:</b> /quiz · ⏱ <b>Velocidade:</b> /velocidade\n"
    "🖼 <b>Cartão:</b> /cartao texto cria uma imagem de citação · /tema muda as cores.\n"
    "🎲 /surpresa · 🎭 /humor · 👤 /perfil · 🌐 /idioma · 🕐 /fuso\n"
    "👥 <b>Grupos:</b> /clube título cria um clube de leitura com trecho diário e placar.\n"
    "✨ <b>Em qualquer conversa:</b> digite @{bot} e o nome do livro."
)


def main_menu() -> Kb:
    return Kb([
        [Btn("🔎 Buscar", callback_data="m:buscar"), Btn("📚 Estante", callback_data="m:estante")],
        [Btn("🎲 Surpresa", callback_data="m:surpresa"), Btn("🎭 Humor", callback_data="m:humor")],
        [Btn("🧩 Quiz", callback_data="m:quiz"), Btn("🔮 Oráculo", callback_data="m:oraculo")],
        [Btn("⏱ Velocidade", callback_data="m:velocidade"), Btn("💧 Gotas", callback_data="m:gotas")],
        [Btn("👤 Perfil", callback_data="m:perfil"), Btn("❓ Ajuda", callback_data="m:ajuda")],
    ])


def moods_keyboard() -> Kb:
    items = list(MOODS.items())
    rows = [[Btn(items[i][1][0], callback_data=f"hu:{items[i][0]}")] + (
        [Btn(items[i + 1][1][0], callback_data=f"hu:{items[i + 1][0]}")] if i + 1 < len(items) else [])
        for i in range(0, len(items), 2)]
    return Kb(rows)


def languages_keyboard(current: list[str]) -> Kb:
    rows = []
    for code, name in LANG_NAMES.items():
        mark = "✅ " if code in current else ""
        rows.append([Btn(f"{mark}{name}", callback_data=f"lang:{code}")])
    rows.append([Btn("🌍 Todos os idiomas", callback_data="lang:all")])
    return Kb(rows)


async def answer(update: Update, text: str, markup: Kb | None = None, **kw):
    """Responde tanto a mensagens quanto a botões."""
    if update.callback_query:
        await update.callback_query.answer()
    chat = update.effective_chat
    return await chat.send_message(text, reply_markup=markup, **kw)
