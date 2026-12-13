"""Gerador de perguntas para quizzes nativos do Telegram."""

from __future__ import annotations

import random
import textwrap
from dataclasses import dataclass

from nucleo import textkit

from ..db import Database
from .library import Library


@dataclass(frozen=True)
class Question:
    kind: str
    question: str
    options: list[str]
    correct: int
    explanation: str


def _short(s: str, n: int) -> str:
    return textwrap.shorten(s, n, placeholder="…")


def _shuffle(rng: random.Random, correct: str, wrong: list[str]) -> tuple[list[str], int]:
    options = [correct] + wrong
    rng.shuffle(options)
    return options, options.index(correct)


class QuizMaker:
    def __init__(self, db: Database, library: Library, rng: random.Random | None = None):
        self.db = db
        self.library = library
        self.rng = rng or random.Random()

    def _distractor_titles(self, exclude_key: str, title: str, n: int = 3) -> list[str]:
        rows = self.db.random_books(20, exclude=[exclude_key])
        titles: list[str] = []
        for r in rows:
            t = _short(r["title"], 90)
            if t != _short(title, 90) and t not in titles:
                titles.append(t)
            if len(titles) == n:
                break
        return titles

    async def from_text(self) -> Question | None:
        """De que livro é este trecho?"""
        keys = self.library.cached_text_keys()
        self.rng.shuffle(keys)
        for key in keys:
            row = self.db.book(key)
            if not row:
                continue
            wrong = self._distractor_titles(key, row["title"])
            if len(wrong) < 3:
                return None
            bt = await self.library.text(key)
            sents = [s for s in textkit.sentences(bt.text) if textkit.quotability(s, bt.language) > 1.0]
            if not sents:
                continue
            quote = self.rng.choice(sents)
            # Esconde nomes próprios para não entregar a resposta.
            for name in {w for w in textkit.words(quote)[1:] if w[:1].isupper()}:
                quote = quote.replace(name, "▁▁▁")
            options, correct = _shuffle(self.rng, _short(row["title"], 90), wrong)
            return Question(
                "trecho", _short(f"De que livro é este trecho?\n\n“{quote}”", 290), options, correct,
                _short(f"É de {row['title']}, de {row['authors']}.", 190),
            )
        return None

    def from_authors(self) -> Question | None:
        """Quem escreveu este livro?"""
        rows = [r for r in self.db.random_books(40) if r["authors"] and r["authors"] != "Autor desconhecido"]
        if not rows:
            return None
        target = rows[0]
        others: list[str] = []
        for r in rows[1:]:
            a = _short(r["authors"], 90)
            if a != _short(target["authors"], 90) and a not in others:
                others.append(a)
            if len(others) == 3:
                break
        if len(others) < 3:
            return None
        options, correct = _shuffle(self.rng, _short(target["authors"], 90), others)
        return Question("autor", _short(f"Quem escreveu “{target['title']}”?", 290), options, correct,
                        _short(f"{target['title']} é de {target['authors']}.", 190))

    async def cloze(self) -> Question | None:
        """Complete a frase com a palavra que falta."""
        keys = self.library.cached_text_keys()
        if not keys:
            return None
        key = self.rng.choice(keys)
        bt = await self.library.text(key)
        stop = textkit.STOPWORDS.get(bt.language, set())
        vocab = [w for w in set(textkit.words(bt.text[:200000])) if len(w) > 4 and w.lower() not in stop and w.islower()]
        sents = [s for s in textkit.sentences(bt.text) if 10 <= len(textkit.words(s)) <= 30]
        self.rng.shuffle(sents)
        for s in sents[:50]:
            candidates = [w for w in textkit.words(s) if w.islower() and len(w) > 4 and w.lower() not in stop]
            if not candidates:
                continue
            answer = self.rng.choice(candidates)
            similar = [w for w in vocab if w != answer and abs(len(w) - len(answer)) <= 2]
            if len(similar) < 3:
                continue
            wrong = self.rng.sample(similar, 3)
            blanked = s.replace(answer, "____", 1)
            row = self.db.book(key)
            title = row["title"] if row else key
            options, correct = _shuffle(self.rng, answer, wrong)
            return Question("lacuna", _short(f"Complete a frase de “{title}”:\n\n{blanked}", 290), options, correct,
                            _short(f"A palavra era “{answer}”.", 190))
        return None

    async def make(self, kind: str | None = None) -> Question | None:
        makers = {"trecho": self.from_text, "autor": self.from_authors, "lacuna": self.cloze}
        order = [kind] if kind in makers else self.rng.sample(list(makers), len(makers))
        for k in order:
            maker = makers[k]
            q = await maker() if k != "autor" else maker()
            if q:
                return q
        return None
