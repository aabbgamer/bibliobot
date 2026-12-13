"""XP, níveis e conquistas."""

from __future__ import annotations

from dataclasses import dataclass

from ..db import Database

LEVELS = [
    (0, "📄 Folha em Branco"),
    (100, "🐛 Traça Curiosa"),
    (300, "📗 Leitor de Bolso"),
    (700, "📚 Devorador de Estantes"),
    (1500, "🦉 Coruja Noturna"),
    (3000, "🏛 Bibliotecário de Alexandria"),
    (6000, "🌌 Lenda da Biblioteca Infinita"),
]

XP_PAGE = 2
XP_BOOK = 150
XP_QUIZ = 10
XP_ORACLE = 3
XP_DRIP = 5


@dataclass(frozen=True)
class Achievement:
    code: str
    name: str
    description: str


ACHIEVEMENTS = {a.code: a for a in [
    Achievement("primeira_pagina", "🌱 Primeira Página", "Leu a primeira página no bot."),
    Achievement("maratona", "🏃 Maratonista", "Leu 50 páginas num só dia."),
    Achievement("traca", "🐛 Traça de Biblioteca", "Leu 500 páginas no total."),
    Achievement("primeiro_livro", "🎓 Fim!", "Terminou o primeiro livro."),
    Achievement("cinco_livros", "🏅 Cinco Clássicos", "Terminou cinco livros."),
    Achievement("colecionador", "🗃 Colecionador", "Tem 10 livros na estante."),
    Achievement("fogo", "🔥 Uma Semana Pegando Fogo", "Leu 7 dias seguidos."),
    Achievement("mes", "🌕 Lua Cheia de Leitura", "Leu 30 dias seguidos."),
    Achievement("madrugada", "🌙 Insone Literário", "Leu entre meia-noite e 4 da manhã."),
    Achievement("sabio", "🧠 Sabichão", "Acertou 10 perguntas do quiz."),
    Achievement("invicto", "🎯 Invicto", "Acertou 5 perguntas seguidas."),
    Achievement("oraculo", "🔮 Consulente", "Consultou o oráculo pela primeira vez."),
    Achievement("relampago", "⚡ Leitor Relâmpago", "Mediu mais de 400 palavras por minuto."),
    Achievement("radiologista", "🩻 Radiologista Literário", "Tirou o Raio-X de um livro."),
    Achievement("anotador", "✍️ Marginália", "Fez 10 anotações."),
    Achievement("clube", "👥 Sócio do Clube", "Entrou num clube de leitura."),
    Achievement("gotas", "💧 Gota a Gota", "Ativou as gotas diárias."),
    Achievement("cientista", "🔬 Acesso Aberto", "Baixou um artigo científico aberto."),
    Achievement("cacador", "📷 Caçador de Códigos", "Identificou um livro pelo código de barras."),
]}


def level_of(xp: int) -> tuple[int, str, int | None]:
    """(índice, nome, XP do próximo nível ou None)."""
    index = 0
    for i, (threshold, _) in enumerate(LEVELS):
        if xp >= threshold:
            index = i
    nxt = LEVELS[index + 1][0] if index + 1 < len(LEVELS) else None
    return index, LEVELS[index][1], nxt


def progress_bar(value: float, total: float, width: int = 10) -> str:
    if total <= 0:
        return "░" * width
    filled = max(0, min(width, round(width * value / total)))
    return "█" * filled + "░" * (width - filled)


class Gamification:
    def __init__(self, db: Database):
        self.db = db

    def grant(self, user_id: int, *codes: str) -> list[Achievement]:
        return [ACHIEVEMENTS[c] for c in codes if c in ACHIEVEMENTS and self.db.grant(user_id, c)]

    def after_reading(self, user_id: int, *, hour: int | None = None) -> list[Achievement]:
        u = self.db.user(user_id)
        codes = ["primeira_pagina"] if u.pages_total > 0 else []
        if u.pages_today >= 50:
            codes.append("maratona")
        if u.pages_total >= 500:
            codes.append("traca")
        if u.streak >= 7:
            codes.append("fogo")
        if u.streak >= 30:
            codes.append("mes")
        if hour is not None and 0 <= hour < 4:
            codes.append("madrugada")
        return self.grant(user_id, *codes)

    def after_finishing(self, user_id: int) -> list[Achievement]:
        done = len([r for r in self.db.shelf_list(user_id) if r["status"] == "done"])
        codes = ["primeiro_livro"] + (["cinco_livros"] if done >= 5 else [])
        return self.grant(user_id, *codes)

    def after_shelf(self, user_id: int) -> list[Achievement]:
        return self.grant(user_id, "colecionador") if len(self.db.shelf_list(user_id)) >= 10 else []

    def after_quiz(self, user_id: int) -> list[Achievement]:
        u = self.db.user(user_id)
        codes = (["sabio"] if u.quiz_right >= 10 else []) + (["invicto"] if u.quiz_run >= 5 else [])
        return self.grant(user_id, *codes)

    def after_note(self, user_id: int) -> list[Achievement]:
        return self.grant(user_id, "anotador") if len(self.db.notes(user_id)) >= 10 else []

    @staticmethod
    def announce(achievements: list[Achievement]) -> str:
        if not achievements:
            return ""
        lines = [f"🏆 <b>Conquista desbloqueada!</b> {a.name} · {a.description}" for a in achievements]
        return "\n".join(lines)

    @staticmethod
    def level_up(before: int, after: int) -> str:
        b, _, _ = level_of(before)
        a, name, _ = level_of(after)
        return f"⬆️ <b>Subiu de nível:</b> {name}" if a > b else ""
