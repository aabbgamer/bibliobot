from __future__ import annotations

import email.message
import sys
import urllib.error
from pathlib import Path

import httpx
import pytest
import pytest_asyncio
from telegram.ext import Application

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from bot.app import build_application, build_services  # noqa: E402
from bot.config import Config  # noqa: E402
from fake_telegram import FakeRequest  # noqa: E402
from fake_web import FakeWeb  # noqa: E402


SHADOW_HOSTS = ("annas-archive", "libgen", "ipfs", "open-slum", "z-lib")


@pytest.fixture
def web():
    fake = FakeWeb()
    yield fake
    # O bot nunca pode falar com as fontes piratas que o Biblio também conhece.
    hosts = {r.url.host for r in fake.requests}
    assert not [h for h in hosts if any(s in h for s in SHADOW_HOSTS)], hosts


class _UrllibResponse:
    """Imita a resposta de urllib que o Folio (dentro do Biblio) espera."""

    def __init__(self, response: httpx.Response) -> None:
        self._response = response
        self._body = response.content
        self._pos = 0
        self.headers = email.message.Message()
        for key, value in response.headers.items():
            self.headers[key] = value

    def geturl(self) -> str:
        return str(self._response.url)

    def read(self, n: int = -1) -> bytes:
        end = len(self._body) if n < 0 else self._pos + n
        chunk, self._pos = self._body[self._pos:end], min(end, len(self._body))
        return chunk

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> None:
        return None


@pytest.fixture(autouse=True)
def folio_offline(web: FakeWeb, monkeypatch):
    """O ``open_access`` original do Biblio usa urllib; aqui ele fala com a web simulada."""
    from biblio_cli._vendor import folio

    def fetch(url, timeout=30, headers=folio.UA):
        with httpx.Client(transport=httpx.MockTransport(web), follow_redirects=True) as c:
            response = c.get(url, headers=headers)
        if response.status_code >= 400:
            raise urllib.error.HTTPError(url, response.status_code, "erro", hdrs=None, fp=None)
        return _UrllibResponse(response)

    monkeypatch.setattr(folio, "fetch", fetch)


@pytest.fixture
def config(tmp_path: Path) -> Config:
    return Config.from_env({
        "TELEGRAM_BOT_TOKEN": "123456:TESTE", "DATA_DIR": str(tmp_path / "data"), "PAGE_SIZE": "500",
        "ADMIN_IDS": "1", "ELEVENLABS_API_KEY": "chave-teste", "ELEVENLABS_VOICE_ID": "voz-teste",
        "DOWNLOADS_PER_HOUR": "3",
    })


@pytest_asyncio.fixture
async def client(web: FakeWeb):
    async with httpx.AsyncClient(transport=httpx.MockTransport(web)) as c:
        yield c


class Harness:
    def __init__(self, app: Application, tg: FakeRequest, web: FakeWeb):
        self.app, self.tg, self.web = app, tg, web

    @property
    def bot(self):
        return self.app.bot

    @property
    def svc(self):
        return self.app.bot_data["svc"]

    async def send(self, update) -> None:
        await self.app.process_update(update)


@pytest_asyncio.fixture
async def harness(config: Config, web: FakeWeb):
    tg = FakeRequest()
    services = build_services(config, transport=httpx.MockTransport(web))
    builder = Application.builder().token(config.token).request(tg).get_updates_request(FakeRequest())
    app = build_application(config, services=services, persistence=False, builder=builder)
    await app.initialize()
    errors: list[BaseException] = []

    async def capture(update, context):
        errors.append(context.error)

    app.add_error_handler(capture)
    h = Harness(app, tg, web)
    yield h
    await app.shutdown()
    await services.client.aclose()
    services.db.close()
    assert not errors, f"erros nos handlers: {errors!r}"
