"""Imagens geradas com Pillow: cartão de citação e certificado de leitura."""

from __future__ import annotations

import datetime as dt
import io
import textwrap
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFont

THEMES = {
    "noite": {"top": (20, 24, 48), "bottom": (63, 43, 99), "text": (245, 240, 230), "accent": (242, 193, 102)},
    "papel": {"top": (250, 244, 228), "bottom": (233, 220, 190), "text": (45, 38, 30), "accent": (150, 80, 40)},
    "oceano": {"top": (6, 58, 84), "bottom": (12, 120, 128), "text": (236, 250, 250), "accent": (255, 214, 140)},
    "floresta": {"top": (20, 48, 30), "bottom": (64, 96, 52), "text": (240, 245, 230), "accent": (230, 200, 120)},
    "rosa": {"top": (120, 40, 70), "bottom": (230, 120, 130), "text": (255, 245, 245), "accent": (255, 230, 170)},
}

_SERIF = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSerif-Regular.ttf",
    "/Library/Fonts/Georgia.ttf",
    "C:/Windows/Fonts/georgia.ttf",
]
_SERIF_BOLD = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf",
    "/Library/Fonts/Georgia Bold.ttf",
    "C:/Windows/Fonts/georgiab.ttf",
]


@lru_cache(maxsize=64)
def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for path in _SERIF_BOLD if bold else _SERIF:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def _gradient(w: int, h: int, top: tuple, bottom: tuple) -> Image.Image:
    img = Image.new("RGB", (w, h), top)
    draw = ImageDraw.Draw(img)
    for y in range(h):
        t = y / max(h - 1, 1)
        draw.line([(0, y), (w, y)], fill=tuple(round(a + (b - a) * t) for a, b in zip(top, bottom)))
    return img


def _wrap(draw: ImageDraw.ImageDraw, text: str, fnt, max_width: int) -> list[str]:
    words, lines, line = text.split(), [], ""
    for word in words:
        trial = f"{line} {word}".strip()
        if draw.textlength(trial, font=fnt) <= max_width:
            line = trial
        else:
            if line:
                lines.append(line)
            line = word
    if line:
        lines.append(line)
    return lines


def _png(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def quote_card(quote: str, title: str, author: str, theme: str = "noite", footer: str = "") -> bytes:
    t = THEMES.get(theme, THEMES["noite"])
    W = H = 1080
    img = _gradient(W, H, t["top"], t["bottom"])
    draw = ImageDraw.Draw(img)
    margin = 110
    quote = quote.strip().strip("\"“”«»")
    size = 58
    while size > 26:
        fnt = font(size)
        lines = _wrap(draw, quote, fnt, W - 2 * margin)
        line_h = int(size * 1.35)
        if len(lines) * line_h < H - 420:
            break
        size -= 4
    else:
        fnt = font(size)
        lines = _wrap(draw, textwrap.shorten(quote, 600, placeholder="…"), fnt, W - 2 * margin)
        line_h = int(size * 1.35)
    draw.text((margin - 20, 120), "“", font=font(180, True), fill=t["accent"])
    block_h = len(lines) * line_h
    y = max(260, (H - block_h) // 2 - 20)
    for ln in lines:
        draw.text((margin, y), ln, font=fnt, fill=t["text"])
        y += line_h
    y += 40
    draw.line([(margin, y), (margin + 120, y)], fill=t["accent"], width=4)
    y += 30
    draw.text((margin, y), textwrap.shorten(title, 48, placeholder="…"), font=font(38, True), fill=t["text"])
    draw.text((margin, y + 52), textwrap.shorten(author, 52, placeholder="…"), font=font(32), fill=t["accent"])
    if footer:
        draw.text((margin, H - 80), footer, font=font(26), fill=t["text"])
    return _png(img)


def certificate(name: str, title: str, author: str, pages: int, days: int, when: dt.date | None = None) -> bytes:
    W, H = 1600, 1131
    img = _gradient(W, H, (252, 247, 232), (238, 226, 196))
    draw = ImageDraw.Draw(img)
    gold, ink = (176, 132, 56), (52, 40, 30)
    draw.rectangle([40, 40, W - 40, H - 40], outline=gold, width=10)
    draw.rectangle([70, 70, W - 70, H - 70], outline=gold, width=2)

    def center(y: int, text: str, fnt, fill=ink) -> None:
        w = draw.textlength(text, font=fnt)
        draw.text(((W - w) / 2, y), text, font=fnt, fill=fill)

    center(150, "CERTIFICADO DE LEITURA", font(72, True), gold)
    center(270, "Certificamos que", font(40))
    center(340, textwrap.shorten(name or "Leitor(a)", 40, placeholder="…"), font(84, True))
    center(470, "leu do começo ao fim a obra", font(40))
    center(540, textwrap.shorten(f"“{title}”", 50, placeholder="…”"), font(64, True))
    center(640, textwrap.shorten(author, 60, placeholder="…"), font(44), gold)
    stats = f"{pages} páginas · {days} dia{'s' if days != 1 else ''} de leitura"
    center(760, stats, font(38))
    date = (when or dt.date.today()).strftime("%d/%m/%Y")
    center(900, f"Emitido pelo BiblioBot em {date}", font(32))
    draw.ellipse([W - 330, H - 330, W - 130, H - 130], outline=gold, width=8)
    center_x, center_y = W - 230, H - 230
    sf = font(40, True)
    w = draw.textlength("LIDO", font=sf)
    draw.text((center_x - w / 2, center_y - 22), "LIDO", font=sf, fill=gold)
    return _png(img)
