"""Ferramentas de texto: limpeza do Gutenberg, paginação, frases e o Raio-X do livro."""

from __future__ import annotations

import math
import random
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass

# --------------------------------------------------------------------------- limpeza

_START = re.compile(r"^\*{3}\s*START OF (?:THE|THIS) PROJECT GUTENBERG.*?\*{3}\s*$", re.I | re.M)
_END = re.compile(r"^\*{3}\s*END OF (?:THE|THIS) PROJECT GUTENBERG.*$", re.I | re.M)


def clean_gutenberg(raw: str) -> str:
    """Remove cabeçalho/rodapé de licença e desfaz a quebra rígida de linhas."""
    text = raw.lstrip("﻿").replace("\r\n", "\n").replace("\r", "\n")
    if m := _START.search(text):
        text = text[m.end():]
    if m := _END.search(text):
        text = text[: m.start()]
    paragraphs = []
    for block in re.split(r"\n\s*\n", text):
        lines = [ln.strip() for ln in block.split("\n") if ln.strip()]
        if not lines:
            continue
        # Poesia/índices: linhas curtas seguidas ficam como estão.
        short = sum(len(ln) < 45 for ln in lines)
        if len(lines) > 2 and short / len(lines) > 0.7:
            paragraphs.append("\n".join(lines))
        else:
            paragraphs.append(" ".join(lines))
    return "\n\n".join(paragraphs).strip()


# --------------------------------------------------------------------------- paginação

def paginate(text: str, size: int = 1600) -> list[tuple[int, int]]:
    """Divide em páginas de até ``size`` caracteres, quebrando em parágrafo, frase ou espaço."""
    pages: list[tuple[int, int]] = []
    start, n = 0, len(text)
    while start < n:
        while start < n and text[start] in " \n":
            start += 1
        if start >= n:
            break
        end = min(start + size, n)
        if end < n:
            window = text[start:end]
            cut = window.rfind("\n\n")
            if cut < size * 0.5:
                sentence = max(window.rfind(". "), window.rfind("! "), window.rfind("? "), window.rfind(".\n"))
                cut = sentence + 1 if sentence >= size * 0.5 else cut
            if cut < size * 0.5:
                cut = window.rfind(" ")
            if cut > 0:
                end = start + cut
        pages.append((start, end))
        start = end
    return pages or [(0, 0)]


def page_of_offset(pages: list[tuple[int, int]], offset: int) -> int:
    for i, (a, b) in enumerate(pages):
        if a <= offset < b:
            return i
    return max(0, len(pages) - 1)


# --------------------------------------------------------------------------- frases e palavras

_SENT = re.compile(r"[^.!?…]+(?:[.!?…]+[\"'”»)]*|$)", re.S)
_WORD = re.compile(r"[^\W\d_]+(?:[-'’][^\W\d_]+)*", re.U)


def sentences(text: str) -> list[str]:
    out = []
    for m in _SENT.finditer(text):
        s = re.sub(r"\s+", " ", m.group(0)).strip()
        if len(s) > 1:
            out.append(s)
    return out


def sentence_spans(text: str) -> list[tuple[int, str]]:
    """(offset, frase) para localizar a frase no livro."""
    spans = []
    for m in _SENT.finditer(text):
        s = re.sub(r"\s+", " ", m.group(0)).strip()
        if len(s) > 1:
            spans.append((m.start(), s))
    return spans


def words(text: str) -> list[str]:
    return _WORD.findall(text)


STOPWORDS = {
    "pt": set("""a ao aos aquela aquelas aquele aqueles aquilo as até com como da das de dela delas dele deles depois do dos
        e ela elas ele eles em entre era eram essa essas esse esses esta estas este estes eu foi fora foram há isso isto já
        lhe lhes mais mas me mesmo meu meus minha minhas muito na nas nem no nos nós o os ou para pela pelas pelo pelos por
        quando que quem se sem ser seu seus só sua suas também te tem tinha tu tua tuas teu teus um uma umas uns você vos
        à às é está estava ser ter não sim lá cá onde porque assim então ainda bem tão sobre sob num numa dum duma pois
        disse diz ia vai vou tudo nada todo toda todos todas outro outra outros outras qual quais cada tanto tanta""".split()),
    "en": set("""a about above after again against all am an and any are as at be because been before being below between
        both but by can did do does doing down during each few for from further had has have having he her here hers herself
        him himself his how i if in into is it its itself just me more most my myself no nor not now of off on once only or
        other our ours out over own said same she should so some such than that the their theirs them then there these they
        this those through to too under until up upon very was we were what when where which while who whom why will with
        would you your yours one could shall may might must thee thou thy""".split()),
    "es": set("""a al algo como con de del el ella ellas ellos en era es esta este fue ha la las le les lo los me mi más no
        nos o para pero por que se si sin su sus te tu un una y ya yo él""".split()),
    "fr": set("""a au aux avec ce ces dans de des du elle en est et il ils je la le les leur lui mais me mon ne nous on ou
        par pas pour qu que qui sa se ses son sur ta te tu un une vous y à été était""".split()),
}

POSITIVE = {
    "pt": set("""alegria alegre amor amar amado amada amigo amiga belo bela beleza bom boa bondade calma carinho contente
        doce esperança feliz felicidade gentil glória graça gosto lindo linda luz paz prazer riso rir sorriso sorrir
        ternura triunfo vitória querido querida maravilha encanto paixão sonho sossego afeto""".split()),
    "en": set("""joy joyful love loved lovely beautiful beauty good kind kindness calm happy happiness hope delight glad
        glory grace pleasure laugh laughter smile smiled sweet tender triumph victory dear wonderful charm dream peace
        friend friendly bright warm""".split()),
}
NEGATIVE = {
    "pt": set("""dor triste tristeza medo morte morrer morto morta ódio odiar raiva chorar choro lágrima lágrimas sangue
        mal maldade angústia desespero miséria sofrer sofrimento perda perdido culpa ciúme ciúmes vergonha solidão terror
        horror cruel crueldade doença sombra trevas luto ruína pavor""".split()),
    "en": set("""pain sad sadness fear death die died dead hate hatred anger angry cry tears blood evil anguish despair
        misery suffer suffering loss lost guilt jealous jealousy shame lonely loneliness terror horror cruel cruelty
        sickness shadow darkness grief ruin dread wicked""".split()),
}


def guess_language(text: str) -> str:
    sample = [w.lower() for w in words(text[:20000])]
    scores = {lang: sum(w in sw for w in sample) for lang, sw in STOPWORDS.items()}
    return max(scores, key=scores.get) if any(scores.values()) else "en"


_VOWELS = re.compile(r"[aeiouyáéíóúâêôãõàüï]+", re.I)


def syllables(word: str) -> int:
    return max(1, len(_VOWELS.findall(word)))


# --------------------------------------------------------------------------- Raio-X

SPARK = "▁▂▃▄▅▆▇█"


def sparkline(values: list[float]) -> str:
    if not values:
        return ""
    lo, hi = min(values), max(values)
    if math.isclose(lo, hi):
        return SPARK[3] * len(values)
    return "".join(SPARK[round((v - lo) / (hi - lo) * (len(SPARK) - 1))] for v in values)


@dataclass
class XRay:
    language: str
    words: int
    unique_words: int
    sentences: int
    avg_sentence_words: float
    longest_sentence: str
    readability: float
    readability_label: str
    dialogue_ratio: float
    top_words: list[tuple[str, int]]
    characters: list[tuple[str, int]]
    emotional_arc: list[float]
    hapax_sample: list[str]
    lexical_diversity: float

    def minutes(self, wpm: int) -> int:
        return max(1, round(self.words / max(wpm, 1)))


def _readability(lang: str, asl: float, asw: float) -> float:
    if lang == "pt":  # Flesch adaptado (Martins et al., 1996)
        return 248.835 - 1.015 * asl - 84.6 * asw
    return 206.835 - 1.015 * asl - 84.6 * asw


def _readability_label(score: float) -> str:
    if score >= 75:
        return "muito fácil"
    if score >= 50:
        return "fácil"
    if score >= 30:
        return "médio"
    if score >= 10:
        return "difícil"
    return "muito difícil"


def xray(text: str, *, segments: int = 12) -> XRay:
    lang = guess_language(text)
    stop = STOPWORDS.get(lang, set())
    tokens = words(text)
    lower = [w.lower() for w in tokens]
    sents = sentences(text)
    n_words = len(tokens) or 1
    counts = Counter(lower)

    asl = n_words / max(len(sents), 1)
    sample = lower[:20000]
    asw = sum(syllables(w) for w in sample) / max(len(sample), 1)
    score = max(0.0, min(100.0, _readability(lang, asl, asw)))

    paragraphs = [p for p in text.split("\n\n") if p.strip()]
    dialogue = sum(1 for p in paragraphs if p.lstrip().startswith(("—", "–", "-", '"', "“", "«", "'")))

    top = [(w, c) for w, c in counts.most_common(400) if w not in stop and len(w) > 3][:10]

    # Nomes (personagens e lugares): palavras capitalizadas que quase nunca aparecem minúsculas.
    caps: Counter[str] = Counter(w for w in tokens if w[0].isupper() and not w.isupper() and w.lower() not in stop)
    lowered: Counter[str] = Counter(w for w in tokens if w.islower())
    characters = [
        (w, c) for w, c in caps.most_common(80)
        if c >= 3 and len(w) > 2 and lowered[w.lower()] <= 0.2 * c
    ][:8]

    pos, neg = POSITIVE.get(lang, POSITIVE["en"]), NEGATIVE.get(lang, NEGATIVE["en"])
    arc = []
    chunk = max(1, len(lower) // segments)
    for i in range(segments):
        part = lower[i * chunk:(i + 1) * chunk] if i < segments - 1 else lower[i * chunk:]
        if not part:
            continue
        p = sum(w in pos for w in part)
        q = sum(w in neg for w in part)
        arc.append((p - q) / max(p + q, 1))

    hapax = sorted({w for w, c in counts.items() if c == 1 and len(w) > 7 and w not in stop})
    rng = random.Random(len(text))
    hapax_sample = rng.sample(hapax, min(5, len(hapax))) if hapax else []

    window = lower[:5000]
    diversity = len(set(window)) / max(len(window), 1)

    return XRay(
        language=lang,
        words=len(tokens),
        unique_words=len(counts),
        sentences=len(sents),
        avg_sentence_words=round(asl, 1),
        longest_sentence=max(sents, key=len) if sents else "",
        readability=round(score, 1),
        readability_label=_readability_label(score),
        dialogue_ratio=round(dialogue / max(len(paragraphs), 1), 3),
        top_words=top,
        characters=characters,
        emotional_arc=arc,
        hapax_sample=hapax_sample,
        lexical_diversity=round(diversity, 3),
    )


# --------------------------------------------------------------------------- citações

def quotability(sentence: str, lang: str = "pt") -> float:
    """Quanto uma frase "parece citação": tamanho médio, sem diálogo, rica em palavras de conteúdo."""
    ws = words(sentence)
    if not 8 <= len(ws) <= 40:
        return 0.0
    if sentence.lstrip().startswith(("—", "–", "-", '"', "“", "«")):
        return 0.1
    stop = STOPWORDS.get(lang, set())
    content = sum(1 for w in ws if w.lower() not in stop) / len(ws)
    bonus = 0.2 if sentence.rstrip().endswith((".", "!", "…")) else 0.0
    length = 1 - abs(len(ws) - 18) / 30
    return round(content + bonus + length, 4)


def best_quote(text: str, lang: str | None = None) -> str | None:
    lang = lang or guess_language(text)
    sents = sentences(text)
    if not sents:
        return None
    best = max(sents, key=lambda s: quotability(s, lang))
    return best if quotability(best, lang) > 0 else None


def strip_accents(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))
