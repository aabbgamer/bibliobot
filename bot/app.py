"""Montagem da aplicação: serviços, handlers, comandos e agendamentos."""

from __future__ import annotations

import logging
from zoneinfo import ZoneInfo

import httpx
from telegram import BotCommand, LinkPreviewOptions, Update
from telegram.constants import ParseMode
from telegram.ext import (
    Application,
    ApplicationBuilder,
    CallbackQueryHandler,
    CommandHandler,
    Defaults,
    InlineQueryHandler,
    MessageHandler,
    PersistenceInput,
    PicklePersistence,
    PollAnswerHandler,
    filters,
)

from .config import Config
from .db import Database
from .handlers import common, fun, reader, schedule, search
from .services.extras import Narrator
from .services.gamification import Gamification
from .services.library import Library
from .services.quiz import QuizMaker
from .ui import Services

log = logging.getLogger(__name__)

COMMANDS = [
    ("start", "Menu principal"),
    ("buscar", "Buscar livros"),
    ("ler", "Continuar a leitura"),
    ("estante", "Minha estante"),
    ("notas", "Exportar minhas notas"),
    ("gotas", "Gotas diárias de leitura"),
    ("raiox", "Raio-X do livro atual"),
    ("oraculo", "Pergunte a um livro"),
    ("quiz", "Quiz literário"),
    ("velocidade", "Medir velocidade de leitura"),
    ("cartao", "Cartão de citação"),
    ("surpresa", "Livro surpresa"),
    ("humor", "Livro pelo seu humor"),
    ("artigo", "Artigo científico aberto"),
    ("perfil", "XP, nível e conquistas"),
    ("idioma", "Idiomas dos livros"),
    ("fuso", "Fuso horário"),
    ("tema", "Cores dos cartões"),
    ("clube", "Clube de leitura (grupos)"),
    ("ajuda", "Como usar"),
]


def build_services(config: Config, transport: httpx.AsyncBaseTransport | None = None) -> Services:
    db = Database(config.db_path, default_tz=config.default_tz, default_languages=config.default_languages)
    client = httpx.AsyncClient(transport=transport, timeout=30, headers={"User-Agent": "biblio-telegram-bot/1.0"})
    library = Library(config, db, client)
    return Services(config, db, library, Gamification(db), QuizMaker(db, library), Narrator(config, client), client)


def register(app: Application) -> None:
    cmd = lambda name, fn: app.add_handler(CommandHandler(name, fn))  # noqa: E731
    cmd("start", common.cmd_start)
    cmd(["ajuda", "help"], common.cmd_help)
    cmd("buscar", search.cmd_search)
    cmd("artigo", search.cmd_paper)
    cmd("surpresa", search.cmd_surprise)
    cmd("humor", search.cmd_mood)
    cmd("ler", reader.cmd_read)
    cmd("estante", reader.cmd_shelf)
    cmd("notas", reader.cmd_notes)
    cmd("raiox", reader.cmd_xray)
    cmd("cartao", reader.cmd_card)
    cmd("tema", reader.cmd_theme)
    cmd("oraculo", fun.cmd_oracle)
    cmd("quiz", fun.cmd_quiz)
    cmd("velocidade", fun.cmd_speed)
    cmd("gotas", schedule.cmd_drip)
    cmd("clube", schedule.cmd_club)
    cmd("clube_ritmo", schedule.cmd_club_pace)
    cmd("clube_agora", schedule.cmd_club_now)
    cmd("clube_placar", schedule.cmd_club_board)
    cmd("clube_parar", schedule.cmd_club_stop)
    cmd("perfil", common.cmd_profile)
    cmd("idioma", common.cmd_languages)
    cmd("fuso", common.cmd_timezone)
    cmd("admin", common.cmd_admin)

    cb = lambda pattern, fn: app.add_handler(CallbackQueryHandler(fn, pattern=pattern))  # noqa: E731
    cb(r"^m:", common.on_menu)
    cb(r"^ach$", common.on_achievements)
    cb(r"^lang:", common.on_language)
    cb(r"^s:\d+$", search.on_search_page)
    cb(r"^b:", search.on_book)
    cb(r"^d:", search.on_download)
    cb(r"^sh:", search.on_shelf_add)
    cb(r"^sim:", search.on_similar)
    cb(r"^pd:", search.on_find_free)
    cb(r"^hu:", search.on_mood)
    cb(r"^pa:", search.on_paper_download)
    cb(r"^(ro|r|rj|rh|rc|ra|rx|rq)(:|$)", reader.on_read_callback)
    cb(r"^tema:", reader.on_theme)
    cb(r"^or:", fun.on_oracle_from_book)
    cb(r"^oc$", fun.on_oracle_card)
    cb(r"^rp:", fun.on_open_at)
    cb(r"^vel:", fun.on_speed)
    cb(r"^gt:", schedule.on_drip)
    cb(r"^cj$", schedule.on_club_join)

    app.add_handler(PollAnswerHandler(fun.on_poll_answer))
    app.add_handler(InlineQueryHandler(search.on_inline))
    app.add_handler(MessageHandler(filters.PHOTO & filters.ChatType.PRIVATE, search.on_photo))
    app.add_handler(MessageHandler(filters.TEXT & filters.REPLY & ~filters.COMMAND & filters.ChatType.PRIVATE,
                                   reader.on_reply_note), group=1)
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND & ~filters.REPLY & filters.ChatType.PRIVATE,
                                   search.on_text))
    app.add_error_handler(common.on_error)


async def _post_init(app: Application) -> None:
    try:
        await app.bot.set_my_commands([BotCommand(c, d) for c, d in COMMANDS])
    except Exception as error:  # não é fatal
        log.warning("set_my_commands falhou: %s", error)
    schedule.restore_jobs(app)


async def _post_shutdown(app: Application) -> None:
    s: Services = app.bot_data["svc"]
    await s.client.aclose()
    s.db.close()


def build_application(
    config: Config,
    *,
    services: Services | None = None,
    persistence: bool = True,
    builder: ApplicationBuilder | None = None,
) -> Application:
    config.data_dir.mkdir(parents=True, exist_ok=True)
    try:
        tz = ZoneInfo(config.default_tz)
    except Exception:
        tz = ZoneInfo("UTC")
    builder = builder or Application.builder().token(config.token)
    builder = builder.defaults(Defaults(parse_mode=ParseMode.HTML, tzinfo=tz,
                                        link_preview_options=LinkPreviewOptions(is_disabled=True)))
    if persistence:
        builder = builder.persistence(PicklePersistence(
            filepath=config.data_dir / "state.pickle",
            store_data=PersistenceInput(bot_data=False, chat_data=False, callback_data=False),
        ))
    builder = builder.post_init(_post_init).post_shutdown(_post_shutdown).concurrent_updates(True)
    app = builder.build()
    app.bot_data["svc"] = services or build_services(config)
    register(app)
    return app


def run(config: Config) -> None:
    app = build_application(config)
    log.info("BiblioBot no ar. Ctrl+C para parar.")
    app.run_polling(allowed_updates=Update.ALL_TYPES)
