"""Oráculo literário, teste de velocidade, código de barras e narração (ElevenLabs)."""

from __future__ import annotations

import datetime as dt
import hashlib
import io
import logging
import random
from dataclasses import dataclass

import httpx

from nucleo import textkit
from nucleo.isbn import isbn_from_ean

from ..config import Config
from .library import BookText

log = logging.getLogger(__name__)

# --------------------------------------------------------------------------- oráculo


@dataclass(frozen=True)
class Omen:
    sentence: str
    offset: int


def oracle(book: BookText, question: str, user_id: int, day: dt.date) -> Omen | None:
    """Bibliomancia: a mesma pergunta, no mesmo dia, recebe a mesma resposta."""
    seed = hashlib.sha256(f"{user_id}|{question.strip().lower()}|{day.isoformat()}|{book.key}".encode()).hexdigest()
    rng = random.Random(int(seed[:16], 16))
    spans = [(o, s) for o, s in textkit.sentence_spans(book.text) if textkit.quotability(s, book.language) > 0.9]
    if not spans:
        spans = [(o, s) for o, s in textkit.sentence_spans(book.text) if 6 <= len(textkit.words(s)) <= 50]
    if not spans:
        return None
    offset, sentence = rng.choice(spans)
    return Omen(sentence, offset)


# --------------------------------------------------------------------------- velocidade

# Texto original escrito para o teste (≈230 palavras).
SPEED_PASSAGE = (
    "Numa cidade de ladeiras e varandas, havia uma livraria que só abria quando chovia. "
    "Ninguém sabia o motivo. O dono, um senhor de óculos redondos chamado Aurélio, dizia apenas que "
    "os livros gostam de umidade na medida certa, como as samambaias e as boas conversas. "
    "Nos dias de sol, a porta azul ficava fechada, e as pessoas passavam por ela com uma saudade "
    "estranha de algo que ainda não tinham lido. Quando as primeiras gotas caíam no calçamento, "
    "porém, a cidade inteira parecia lembrar ao mesmo tempo. Estudantes corriam com mochilas na cabeça, "
    "vendedores de acarajé cobriam os tabuleiros e subiam a rua, crianças puxavam os avós pela mão. "
    "Lá dentro, o cheiro era de papel velho e café recém-passado. Aurélio não vendia livros pelo preço "
    "da capa. Cada cliente precisava contar uma história verdadeira, curta ou longa, engraçada ou triste, "
    "e o velho escolhia, a partir dela, o livro que a pessoa deveria levar. Diziam que ele nunca errava. "
    "Uma menina que contou sobre o cachorro perdido saiu com um romance de viagem e, semanas depois, "
    "encontrou o cachorro no caminho descrito no terceiro capítulo. Um pescador que falou do mar levou "
    "um livro de poemas e voltou, no inverno seguinte, para devolver o exemplar cheio de anotações. "
    "Quando perguntavam a Aurélio como ele acertava, ele sorria, olhava a chuva pela janela e respondia "
    "que não era ele quem escolhia. Eram os livros que reconheciam seus leitores."
)
SPEED_WORDS = len(textkit.words(SPEED_PASSAGE))


def wpm_from_seconds(seconds: float, words: int = SPEED_WORDS) -> int:
    return max(40, min(1500, round(words / max(seconds, 1.0) * 60)))


def speed_label(wpm: int) -> str:
    if wpm < 150:
        return "🐢 Leitura saboreada"
    if wpm < 250:
        return "🚶 Ritmo de passeio"
    if wpm < 400:
        return "🚴 Leitor ágil"
    if wpm < 700:
        return "🏎 Leitor veloz"
    return "🚀 Velocidade suspeita (leu mesmo?)"


def human_minutes(minutes: int) -> str:
    h, m = divmod(max(1, minutes), 60)
    if not h:
        return f"{m} min"
    return f"{h} h {m:02d} min" if m else f"{h} h"


# --------------------------------------------------------------------------- código de barras


def decode_isbn_from_image(data: bytes) -> str | None:
    """Lê o EAN-13 de uma foto (precisa do pacote opcional zxing-cpp)."""
    try:
        import zxingcpp
        from PIL import Image
    except ImportError:
        return None
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
    except Exception:
        return None
    for candidate in (img, img.convert("L")):
        for result in zxingcpp.read_barcodes(candidate):
            if isbn := isbn_from_ean(result.text):
                return isbn
    return None


# --------------------------------------------------------------------------- narração


class Narrator:
    """Texto -> MP3 com a API da ElevenLabs (opcional; precisa de chave e voz no .env)."""

    def __init__(self, config: Config, client: httpx.AsyncClient):
        self.config = config
        self.client = client

    @property
    def enabled(self) -> bool:
        return self.config.tts_enabled

    async def speak(self, text: str) -> bytes:
        url = f"https://api.elevenlabs.io/v1/text-to-speech/{self.config.elevenlabs_voice_id}"
        r = await self.client.post(
            url,
            headers={"xi-api-key": self.config.elevenlabs_api_key, "Accept": "audio/mpeg"},
            json={"text": text[:2500], "model_id": self.config.elevenlabs_model},
            timeout=90,
        )
        r.raise_for_status()
        return r.content
