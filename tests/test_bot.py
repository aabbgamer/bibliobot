"""Fluxos completos pelo Telegram simulado."""

from __future__ import annotations

import io
import json

import pytest
from PIL import Image

from fake_telegram import callback_update, inline_update, message_update, poll_answer_update


def buttons(params: dict) -> list[str]:
    markup = params.get("reply_markup")
    if not markup:
        return []
    if isinstance(markup, str):
        markup = json.loads(markup)
    if not isinstance(markup, dict):
        markup = markup.to_dict()
    return [b.get("callback_data") or b.get("url") for row in markup["inline_keyboard"] for b in row]


async def test_start_and_help(harness):
    await harness.send(message_update(harness.bot, "/start"))
    msg = harness.tg.last("sendMessage")
    assert "Bem-vindo(a) ao BiblioBot, Vini" in msg["text"]
    assert "m:buscar" in buttons(msg)
    await harness.send(message_update(harness.bot, "/ajuda"))
    assert "@BiblioTesteBot" in harness.tg.last("sendMessage")["text"]


async def test_search_shows_free_and_catalogue(harness):
    await harness.send(message_update(harness.bot, "farol"))
    msg = harness.tg.last("sendMessage")
    assert "O Farol das Marés" in msg["text"]
    assert "Um Romance Moderno" in msg["text"]            # Open Library
    assert "b:g1001" in buttons(msg) and "b:oOL123W" in buttons(msg)


async def test_search_pagination(harness):
    harness.svc.db.user(42)
    harness.svc.db.set_user(42, languages="")
    await harness.send(message_update(harness.bot, "/buscar a"))
    assert "s:2" in buttons(harness.tg.last("sendMessage"))
    await harness.send(callback_update(harness.bot, "s:2"))
    assert "◀ Anterior" in json.dumps(harness.tg.last("editMessageText")["reply_markup"], ensure_ascii=False)


async def test_book_card_and_download_with_file_id_cache(harness):
    await harness.send(callback_update(harness.bot, "b:g1001"))
    photo = harness.tg.last("sendPhoto")
    assert "domínio público também no Brasil" in photo["caption"]
    assert {"ro:g1001", "d:g1001:epub", "d:g1001:mobi", "d:g1001:txt"} <= set(buttons(photo))

    await harness.send(callback_update(harness.bot, "d:g1001:epub"))
    first = harness.tg.last("sendDocument")
    assert not isinstance(first["document"], str)        # arquivo enviado de verdade
    assert harness.svc.db.file_id("g1001", "epub")

    await harness.send(callback_update(harness.bot, "d:g1001:epub"))
    second = harness.tg.last("sendDocument")
    assert second["document"] == harness.svc.db.file_id("g1001", "epub")   # reaproveita o file_id
    assert list((harness.svc.config.files_dir / "g1001").iterdir()) == []   # nada fica no disco


async def test_download_rate_limit(harness):
    for _ in range(3):
        await harness.send(callback_update(harness.bot, "d:g1002:epub"))
    harness.tg.clear()
    await harness.send(callback_update(harness.bot, "d:g1002:epub"))
    answer = harness.tg.last("answerCallbackQuery")
    assert "Limite" in answer["text"] and not harness.tg.sent("sendDocument")


async def test_invalid_file_is_not_sent(harness):
    harness.web.bad_epub = True
    await harness.send(callback_update(harness.bot, "d:g1003:epub"))
    assert not harness.tg.sent("sendDocument")
    assert "não entregou um arquivo válido" in harness.tg.last("sendMessage")["text"]


async def test_brazil_copyright_blocks_download(harness):
    await harness.send(callback_update(harness.bot, "b:g1007"))
    card = harness.tg.last("sendPhoto")
    assert "ainda protegido no Brasil" in card["caption"]
    assert "d:g1007:epub" not in buttons(card) and "ro:g1007" not in buttons(card)
    await harness.send(callback_update(harness.bot, "d:g1007:epub"))
    assert "Brasil" in harness.tg.last("answerCallbackQuery")["text"]
    assert not harness.tg.sent("sendDocument")


async def test_catalogue_card_has_only_legal_links(harness):
    await harness.send(message_update(harness.bot, "romance"))
    await harness.send(callback_update(harness.bot, "b:oOL123W"))
    card = harness.tg.last("sendPhoto")
    links = buttons(card)
    assert any("archive.org/details/umromancemoderno00" in x for x in links)
    assert any("estantevirtual" in x for x in links)
    assert not any(x.startswith("d:") for x in links)


async def test_reader_flow_progress_notes_and_certificate(harness):
    await harness.send(callback_update(harness.bot, "ro:g1001"))
    page = harness.tg.last("editMessageText")
    assert "O FAROL DAS MARÉS" in page["text"] and "r:g1001:1" in buttons(page)
    assert "ra:g1001:0" in buttons(page)                   # narração habilitada no teste
    shelf = harness.svc.db.shelf_get(42, "g1001")
    assert shelf["status"] == "reading"

    await harness.send(callback_update(harness.bot, "r:g1001:2"))
    u = harness.svc.db.user(42)
    assert u.pages_total == 2 and u.xp > 0 and u.streak == 1
    assert "primeira_pagina" in harness.svc.db.achievements(42)

    await harness.send(callback_update(harness.bot, "rh:g1001:2"))
    assert harness.svc.db.notes(42)[0]["quote"]

    # resposta a uma página vira anotação
    harness.app.user_data[42]["reader_msgs"][4242] = ("g1001", 3)
    await harness.send(message_update(harness.bot, "que cena bonita", reply_to=4242))
    assert any(n["comment"] == "que cena bonita" for n in harness.svc.db.notes(42))

    await harness.send(message_update(harness.bot, "/notas"))
    doc = harness.tg.last("sendDocument")
    assert doc["document"].filename == "minhas-notas.md"
    assert b"que cena bonita" in doc["document"].input_file_content

    total = (await harness.svc.library.text("g1001")).total
    harness.tg.clear()
    await harness.send(callback_update(harness.bot, f"r:g1001:{total - 1}"))
    assert harness.svc.db.shelf_get(42, "g1001")["status"] == "done"
    cert = harness.tg.last("sendPhoto")
    assert "certificado" in cert["caption"]
    img = Image.open(io.BytesIO(cert["photo"].input_file_content))
    assert img.size == (1600, 1131)
    assert "primeiro_livro" in harness.svc.db.achievements(42)


async def test_reader_jump_card_tts_and_xray(harness):
    await harness.send(callback_update(harness.bot, "ro:g1001"))
    await harness.send(callback_update(harness.bot, "rj:g1001"))
    assert any(b.startswith("r:g1001:") for b in buttons(harness.tg.last("editMessageReplyMarkup")))
    await harness.send(callback_update(harness.bot, "rc:g1001:1"))
    card = Image.open(io.BytesIO(harness.tg.last("sendPhoto")["photo"].input_file_content))
    assert card.size == (1080, 1080)
    await harness.send(callback_update(harness.bot, "ra:g1001:1"))
    assert harness.tg.last("sendAudio")["audio"].input_file_content == b"ID3fake-mp3"
    await harness.send(callback_update(harness.bot, "rx:g1001"))
    xray = harness.tg.last("sendMessage")["text"]
    assert "Raio-X" in xray and "Helena" in xray and "Arco emocional" in xray


async def test_shelf_profile_and_languages(harness):
    await harness.send(callback_update(harness.bot, "sh:g1002:want"))
    await harness.send(callback_update(harness.bot, "ro:g1001"))
    await harness.send(message_update(harness.bot, "/estante"))
    shelf = harness.tg.last("sendMessage")
    assert "Lendo" in shelf["text"] and "Quero ler" in shelf["text"]
    assert "ro:g1001" in buttons(shelf) and "b:g1002" in buttons(shelf)
    await harness.send(message_update(harness.bot, "/perfil"))
    assert "XP" in harness.tg.last("sendMessage")["text"]
    await harness.send(callback_update(harness.bot, "lang:fr"))
    assert "fr" in harness.svc.db.user(42).languages


async def test_isbn_text_and_barcode_photo(harness):
    await harness.send(message_update(harness.bot, "isbn 85-359-0277-5"))
    texts = harness.tg.texts()
    assert any("9788535902778" in t and "8535902775" in t for t in texts)
    assert "Um Romance Moderno" in harness.tg.last("sendPhoto")["caption"]

    zxing = pytest.importorskip("zxingcpp")
    barcode = zxing.create_barcode("9788535902778", zxing.BarcodeFormat.EAN13)
    raw = barcode.to_image(scale=4)
    h, w = memoryview(raw).shape
    img = Image.frombytes("L", (w, h), bytes(memoryview(raw)))
    img = Image.new("L", (w + 80, h + 80), 255).copy()  # margem branca
    img.paste(Image.frombytes("L", (w, h), bytes(memoryview(raw))), (40, 40))
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "PNG")
    harness.tg.files["FOTO1"] = buf.getvalue()
    harness.tg.clear()
    await harness.send(message_update(harness.bot, "", photo=True))
    assert any("9788535902778" in t for t in harness.tg.texts())
    assert "cacador" in harness.svc.db.achievements(42)


async def test_open_access_paper(harness):
    await harness.send(message_update(harness.bot, "arXiv:2101.00001"))
    msg = harness.tg.last("sendMessage")
    assert "Um Estudo Aberto sobre Faróis" in msg["text"]
    token = next(b for b in buttons(msg) if b.startswith("pa:"))
    await harness.send(callback_update(harness.bot, token))
    assert harness.tg.last("sendDocument")["document"].input_file_content.startswith(b"%PDF")
    await harness.send(message_update(harness.bot, "/artigo 10.1000/fechado"))
    assert "acesso aberto" in harness.tg.last("sendMessage")["text"]


async def test_oracle_is_deterministic_and_gives_card(harness):
    await harness.send(callback_update(harness.bot, "ro:g1001"))
    await harness.send(message_update(harness.bot, "/oraculo vou passar na prova?"))
    first = harness.tg.last("sendMessage")["text"] if "📜" in harness.tg.last("sendMessage")["text"] else \
        next(p["text"] for p in reversed(harness.tg.sent("sendMessage")) if "📜" in p["text"])
    await harness.send(message_update(harness.bot, "/oraculo"))
    assert "Faça sua pergunta" in harness.tg.last("sendMessage")["text"]
    await harness.send(message_update(harness.bot, "vou passar na prova?"))
    second = next(p["text"] for p in reversed(harness.tg.sent("sendMessage")) if "📜" in p["text"])
    assert first.split("📜")[1] == second.split("📜")[1]
    await harness.send(callback_update(harness.bot, "oc"))
    assert harness.tg.last("sendPhoto")
    assert "oraculo" in harness.svc.db.achievements(42)


async def test_quiz_polls_and_answers(harness):
    await harness.send(callback_update(harness.bot, "ro:g1001"))     # texto no cache
    await harness.send(message_update(harness.bot, "/buscar a"))      # metadados para distratores
    for kind in ("trecho", "autor", "lacuna"):
        harness.tg.clear()
        await harness.send(message_update(harness.bot, f"/quiz {kind}"))
        poll = harness.tg.last("sendPoll")
        assert poll["type"] == "quiz" and len(poll["options"]) == 4
        assert len(poll["question"]) <= 300
    row = harness.svc.db.all("SELECT * FROM polls ORDER BY created_at DESC LIMIT 1")[0]
    await harness.send(poll_answer_update(harness.bot, row["poll_id"], row["correct"]))
    u = harness.svc.db.user(42)
    assert u.quiz_right == 1 and u.quiz_run == 1
    assert "Acertou" in harness.tg.last("sendMessage")["text"]


async def test_speed_test_sets_wpm(harness, monkeypatch):
    import bot.handlers.fun as fun
    await harness.send(message_update(harness.bot, "/velocidade"))
    clock = iter([1000.0, 1060.0])
    monkeypatch.setattr(fun, "_clock", lambda: next(clock))
    await harness.send(callback_update(harness.bot, "vel:go"))
    await harness.send(callback_update(harness.bot, "vel:done"))
    from bot.services.extras import SPEED_WORDS
    assert harness.svc.db.user(42).wpm == SPEED_WORDS          # 60 segundos -> palavras/min = palavras
    assert "palavras por minuto" in harness.tg.last("editMessageText")["text"]


async def test_surprise_and_mood(harness):
    await harness.send(message_update(harness.bot, "/surpresa"))
    assert any("roleta" in t for t in harness.tg.texts())
    await harness.send(callback_update(harness.bot, "hu:aventura"))
    assert any("escolhi para você" in t for t in harness.tg.texts())


async def test_drips_schedule_and_deliver(harness):
    await harness.send(callback_update(harness.bot, "ro:g1001"))
    await harness.send(message_update(harness.bot, "/gotas"))
    assert "Gotas diárias" in harness.tg.last("sendMessage")["text"]
    await harness.send(callback_update(harness.bot, "gt:h:2130"))
    await harness.send(callback_update(harness.bot, "gt:m:5"))
    await harness.send(callback_update(harness.bot, "gt:on"))
    d = harness.svc.db.drip(42)
    assert d["active"] == 1 and d["hhmm"] == "21:30" and d["minutes"] == 5 and d["book_key"] == "g1001"
    jobs = harness.app.job_queue.get_jobs_by_name("drip:42")
    assert len(jobs) == 1
    harness.tg.clear()
    await harness.send(callback_update(harness.bot, "gt:now"))
    gota = harness.tg.sent("sendMessage")[0]
    assert "Sua gota de hoje" in gota["text"] and "Páginas 2–" in gota["text"]
    assert harness.svc.db.shelf_get(42, "g1001")["page"] > 0
    await harness.send(callback_update(harness.bot, "gt:off"))
    assert harness.svc.db.drip(42)["active"] == 0


async def test_book_club_in_group(harness):
    group = -100123
    await harness.send(message_update(harness.bot, "/clube farol", chat_id=group))
    created = harness.tg.last("sendMessage")
    assert "Clube de leitura criado" in created["text"] and "cj" in buttons(created)
    assert harness.app.job_queue.get_jobs_by_name(f"club:{group}")
    await harness.send(callback_update(harness.bot, "cj", chat_id=group))
    assert harness.svc.db.club_members(group)
    await harness.send(message_update(harness.bot, "/clube_ritmo 2 19:45", chat_id=group))
    club = harness.svc.db.club(group)
    assert club["pages_per_day"] == 2 and club["hhmm"] == "19:45"
    harness.tg.clear()
    await harness.send(message_update(harness.bot, "/clube_agora", chat_id=group))
    assert "Clube de leitura · dia 1" in harness.tg.sent("sendMessage")[0]["text"]
    assert harness.tg.last("sendPoll")["question"] == "Como foi a leitura de hoje?"
    assert harness.svc.db.club(group)["page"] == 2
    await harness.send(message_update(harness.bot, "/clube_placar", chat_id=group))
    assert "Placar do clube" in harness.tg.last("sendMessage")["text"]

    harness.tg.member_status = "member"
    await harness.send(message_update(harness.bot, "/clube_parar", chat_id=group))
    assert "Só administradores" in harness.tg.last("sendMessage")["text"]
    assert harness.svc.db.club(group)["active"] == 1


async def test_inline_and_deep_links(harness):
    await harness.send(inline_update(harness.bot, "farol"))
    results = harness.tg.last("answerInlineQuery")["results"]
    assert results and "t.me/BiblioTesteBot?start=g1001" in json.dumps(results)
    await harness.send(message_update(harness.bot, "/start g1001"))
    assert "O Farol das Marés" in harness.tg.last("sendPhoto")["caption"]
    await harness.send(message_update(harness.bot, "/start r_g1001_3"))
    assert "📖" in harness.tg.last("editMessageText")["text"]
    assert harness.svc.db.shelf_get(42, "g1001")["page"] == 3


async def test_admin_and_offline_errors(harness):
    await harness.send(message_update(harness.bot, "/admin"))
    assert not harness.tg.sent("sendMessage")                      # usuário 42 não é admin
    harness.web.fail_hosts |= {"gutendex.com", "openlibrary.org"}
    await harness.send(message_update(harness.bot, "qualquer coisa"))
    assert "não responderam" in harness.tg.last("sendMessage")["text"]


async def test_real_application_wiring(config, web, tmp_path):
    """Persistência em disco, comandos e restauração de agendamentos, como no `python -m bot`."""
    import httpx
    from telegram.ext import Application

    from bot.app import COMMANDS, build_application, build_services
    from fake_telegram import FakeRequest

    services = build_services(config, transport=httpx.MockTransport(web))
    services.db.user(7)
    services.db.set_drip(7, active=1, book_key="g1001", hhmm="06:00")
    tg = FakeRequest()
    builder = Application.builder().token(config.token).request(tg).get_updates_request(FakeRequest())
    app = build_application(config, services=services, persistence=True, builder=builder)
    await app.initialize()
    await app.post_init(app)
    sent = tg.last("setMyCommands")["commands"]
    sent = json.loads(sent) if isinstance(sent, str) else sent
    assert [c["command"] for c in sent] == [c for c, _ in COMMANDS]
    assert app.job_queue.get_jobs_by_name("drip:7")
    app.user_data[7]["reader_msgs"] = {1: ("g1001", 2)}
    app.mark_data_for_update_persistence(user_ids=7)
    await app.update_persistence()
    await app.shutdown()
    assert (config.data_dir / "state.pickle").exists()


def test_chunks_never_split_entities():
    from bot.handlers.schedule import _chunks
    text = ("palavra &amp; " * 800).strip()
    parts = _chunks(text, 500)
    assert all(len(p) <= 500 for p in parts)
    assert all(not p.endswith("&am") and "&amp" not in p[-4:].replace("&amp;", "") for p in parts)
    assert " ".join(parts).count("&amp;") == text.count("&amp;")
