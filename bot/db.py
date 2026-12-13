"""Persistência em SQLite. Operações curtas; um lock basta para o bot assíncrono."""

from __future__ import annotations

import datetime as dt
import json
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    name TEXT,
    languages TEXT,
    wpm INTEGER DEFAULT 200,
    tz TEXT,
    xp INTEGER DEFAULT 0,
    streak INTEGER DEFAULT 0,
    best_streak INTEGER DEFAULT 0,
    last_read_day TEXT,
    pages_day TEXT,
    pages_today INTEGER DEFAULT 0,
    pages_total INTEGER DEFAULT 0,
    quiz_right INTEGER DEFAULT 0,
    quiz_total INTEGER DEFAULT 0,
    quiz_run INTEGER DEFAULT 0,
    card_theme TEXT DEFAULT 'noite',
    created_at REAL
);
CREATE TABLE IF NOT EXISTS books (
    key TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    title TEXT NOT NULL,
    authors TEXT,
    languages TEXT,
    subjects TEXT,
    cover_url TEXT,
    pd_br INTEGER,
    payload TEXT,
    updated_at REAL
);
CREATE TABLE IF NOT EXISTS shelf (
    user_id INTEGER,
    book_key TEXT,
    status TEXT,
    page INTEGER DEFAULT 0,
    max_page INTEGER DEFAULT 0,
    total_pages INTEGER DEFAULT 0,
    started_at REAL,
    finished_at REAL,
    updated_at REAL,
    PRIMARY KEY (user_id, book_key)
);
CREATE TABLE IF NOT EXISTS notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER, book_key TEXT, page INTEGER, quote TEXT, comment TEXT, created_at REAL
);
CREATE TABLE IF NOT EXISTS files (
    book_key TEXT, fmt TEXT, file_id TEXT, sha256 TEXT, size INTEGER,
    PRIMARY KEY (book_key, fmt)
);
CREATE TABLE IF NOT EXISTS achievements (
    user_id INTEGER, code TEXT, at REAL, PRIMARY KEY (user_id, code)
);
CREATE TABLE IF NOT EXISTS polls (
    poll_id TEXT PRIMARY KEY, chat_id INTEGER, correct INTEGER, kind TEXT, created_at REAL
);
CREATE TABLE IF NOT EXISTS drips (
    user_id INTEGER PRIMARY KEY, book_key TEXT, hhmm TEXT DEFAULT '07:00', minutes INTEGER DEFAULT 10,
    active INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS clubs (
    chat_id INTEGER PRIMARY KEY, book_key TEXT, pages_per_day INTEGER DEFAULT 3, hhmm TEXT DEFAULT '20:00',
    page INTEGER DEFAULT 0, day INTEGER DEFAULT 0, active INTEGER DEFAULT 1, created_by INTEGER, created_at REAL
);
CREATE TABLE IF NOT EXISTS club_members (
    chat_id INTEGER, user_id INTEGER, name TEXT, PRIMARY KEY (chat_id, user_id)
);
CREATE TABLE IF NOT EXISTS events (
    user_id INTEGER, kind TEXT, at REAL
);
CREATE INDEX IF NOT EXISTS events_user_kind ON events(user_id, kind, at);
"""


@dataclass
class User:
    id: int
    name: str
    languages: list[str]
    wpm: int
    tz: str
    xp: int
    streak: int
    best_streak: int
    last_read_day: str | None
    pages_today: int
    pages_total: int
    quiz_right: int
    quiz_total: int
    quiz_run: int
    card_theme: str


class Database:
    def __init__(self, path: str | Path, *, default_tz: str = "America/Bahia", default_languages=("pt", "en")):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        self.default_tz = default_tz
        self.default_languages = list(default_languages)
        with self.lock:
            self.conn.executescript(SCHEMA)

    # ------------------------------------------------------------------ util
    def execute(self, sql: str, params: Iterable[Any] = ()) -> sqlite3.Cursor:
        with self.lock:
            cur = self.conn.execute(sql, tuple(params))
            self.conn.commit()
            return cur

    def one(self, sql: str, params: Iterable[Any] = ()) -> sqlite3.Row | None:
        with self.lock:
            return self.conn.execute(sql, tuple(params)).fetchone()

    def all(self, sql: str, params: Iterable[Any] = ()) -> list[sqlite3.Row]:
        with self.lock:
            return self.conn.execute(sql, tuple(params)).fetchall()

    def close(self) -> None:
        with self.lock:
            self.conn.close()

    # ------------------------------------------------------------------ users
    def user(self, user_id: int, name: str = "") -> User:
        row = self.one("SELECT * FROM users WHERE id=?", (user_id,))
        if row is None:
            self.execute(
                "INSERT INTO users (id, name, languages, tz, created_at) VALUES (?,?,?,?,?)",
                (user_id, name, ",".join(self.default_languages), self.default_tz, time.time()),
            )
            row = self.one("SELECT * FROM users WHERE id=?", (user_id,))
        elif name and row["name"] != name:
            self.execute("UPDATE users SET name=? WHERE id=?", (name, user_id))
        assert row is not None
        return User(
            id=row["id"], name=name or row["name"] or "", languages=(row["languages"] or "").split(",") if row["languages"] else [],
            wpm=row["wpm"] or 200, tz=row["tz"] or self.default_tz, xp=row["xp"] or 0, streak=row["streak"] or 0,
            best_streak=row["best_streak"] or 0, last_read_day=row["last_read_day"],
            pages_today=row["pages_today"] or 0 if row["pages_day"] == dt.date.today().isoformat() else 0,
            pages_total=row["pages_total"] or 0, quiz_right=row["quiz_right"] or 0, quiz_total=row["quiz_total"] or 0,
            quiz_run=row["quiz_run"] or 0, card_theme=row["card_theme"] or "noite",
        )

    def set_user(self, user_id: int, **fields: Any) -> None:
        if not fields:
            return
        cols = ", ".join(f"{k}=?" for k in fields)
        self.execute(f"UPDATE users SET {cols} WHERE id=?", (*fields.values(), user_id))

    def add_xp(self, user_id: int, amount: int) -> tuple[int, int]:
        """Soma XP e devolve (antes, depois)."""
        before = self.user(user_id).xp
        self.execute("UPDATE users SET xp = xp + ? WHERE id=?", (amount, user_id))
        return before, before + amount

    def register_reading(self, user_id: int, pages: int, today: dt.date) -> User:
        """Atualiza páginas do dia, total e a sequência de dias (streak)."""
        u = self.user(user_id)
        day = today.isoformat()
        row = self.one("SELECT pages_day, pages_today FROM users WHERE id=?", (user_id,))
        pages_today = (row["pages_today"] if row and row["pages_day"] == day else 0) + pages
        streak = u.streak
        if u.last_read_day != day:
            yesterday = (today - dt.timedelta(days=1)).isoformat()
            streak = streak + 1 if u.last_read_day == yesterday else 1
        self.set_user(
            user_id, pages_day=day, pages_today=pages_today, pages_total=u.pages_total + pages,
            last_read_day=day, streak=streak, best_streak=max(u.best_streak, streak),
        )
        return self.user(user_id)

    def log(self, user_id: int, kind: str) -> None:
        self.execute("INSERT INTO events (user_id, kind, at) VALUES (?,?,?)", (user_id, kind, time.time()))

    def count_events(self, user_id: int, kind: str, since: float = 0) -> int:
        row = self.one("SELECT COUNT(*) c FROM events WHERE user_id=? AND kind=? AND at>=?", (user_id, kind, since))
        return row["c"] if row else 0

    # ------------------------------------------------------------------ books
    def save_book(self, key: str, source: str, title: str, authors: str, *, languages: Iterable[str] = (),
                  subjects: Iterable[str] = (), cover_url: str | None = None, pd_br: bool | None = None,
                  payload: dict | None = None) -> None:
        self.execute(
            """INSERT INTO books (key, source, title, authors, languages, subjects, cover_url, pd_br, payload, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(key) DO UPDATE SET title=excluded.title, authors=excluded.authors,
               languages=excluded.languages, subjects=excluded.subjects, cover_url=excluded.cover_url,
               pd_br=excluded.pd_br, payload=excluded.payload, updated_at=excluded.updated_at""",
            (key, source, title, authors, ",".join(languages), json.dumps(list(subjects), ensure_ascii=False),
             cover_url, None if pd_br is None else int(pd_br), json.dumps(payload or {}, ensure_ascii=False), time.time()),
        )

    def book(self, key: str) -> sqlite3.Row | None:
        return self.one("SELECT * FROM books WHERE key=?", (key,))

    def book_payload(self, key: str) -> dict | None:
        row = self.book(key)
        return json.loads(row["payload"] or "{}") if row else None

    def random_books(self, n: int, *, exclude: Iterable[str] = (), source: str | None = None) -> list[sqlite3.Row]:
        exclude = list(exclude)
        sql = "SELECT * FROM books WHERE 1=1"
        params: list[Any] = []
        if exclude:
            sql += f" AND key NOT IN ({','.join('?' * len(exclude))})"
            params += exclude
        if source:
            sql += " AND source=?"
            params.append(source)
        sql += " ORDER BY RANDOM() LIMIT ?"
        params.append(n)
        return self.all(sql, params)

    # ------------------------------------------------------------------ shelf
    def shelf_set(self, user_id: int, key: str, status: str) -> None:
        now = time.time()
        self.execute(
            """INSERT INTO shelf (user_id, book_key, status, started_at, updated_at) VALUES (?,?,?,?,?)
               ON CONFLICT(user_id, book_key) DO UPDATE SET status=excluded.status, updated_at=excluded.updated_at""",
            (user_id, key, status, now if status == "reading" else None, now),
        )
        if status == "done":
            self.execute("UPDATE shelf SET finished_at=? WHERE user_id=? AND book_key=?", (now, user_id, key))

    def shelf_get(self, user_id: int, key: str) -> sqlite3.Row | None:
        return self.one("SELECT * FROM shelf WHERE user_id=? AND book_key=?", (user_id, key))

    def shelf_progress(self, user_id: int, key: str, page: int, total: int) -> tuple[int, bool]:
        """Grava a página; devolve (páginas novas lidas, terminou agora?)."""
        row = self.shelf_get(user_id, key)
        if row is None:
            self.shelf_set(user_id, key, "reading")
            row = self.shelf_get(user_id, key)
        assert row is not None
        previous_max = row["max_page"] or 0
        new_pages = max(0, page - previous_max) if row["total_pages"] else max(0, page - previous_max)
        max_page = max(previous_max, page)
        status = row["status"] if row["status"] in ("reading", "done") else "reading"
        finished_now = status != "done" and total > 0 and page >= total - 1
        if finished_now:
            status = "done"
        self.execute(
            """UPDATE shelf SET page=?, max_page=?, total_pages=?, status=?, updated_at=?,
               finished_at=CASE WHEN ? THEN ? ELSE finished_at END,
               started_at=COALESCE(started_at, ?) WHERE user_id=? AND book_key=?""",
            (page, max_page, total, status, time.time(), int(finished_now), time.time(), time.time(), user_id, key),
        )
        return new_pages, finished_now

    def shelf_list(self, user_id: int) -> list[sqlite3.Row]:
        return self.all(
            """SELECT s.*, b.title, b.authors, b.source FROM shelf s LEFT JOIN books b ON b.key = s.book_key
               WHERE s.user_id=? ORDER BY CASE s.status WHEN 'reading' THEN 0 WHEN 'want' THEN 1 ELSE 2 END,
               s.updated_at DESC""",
            (user_id,),
        )

    def current_book(self, user_id: int) -> sqlite3.Row | None:
        return self.one(
            "SELECT * FROM shelf WHERE user_id=? AND status='reading' ORDER BY updated_at DESC LIMIT 1", (user_id,)
        )

    # ------------------------------------------------------------------ notes
    def add_note(self, user_id: int, key: str, page: int, quote: str, comment: str = "") -> int:
        cur = self.execute(
            "INSERT INTO notes (user_id, book_key, page, quote, comment, created_at) VALUES (?,?,?,?,?,?)",
            (user_id, key, page, quote, comment, time.time()),
        )
        return int(cur.lastrowid or 0)

    def notes(self, user_id: int) -> list[sqlite3.Row]:
        return self.all(
            """SELECT n.*, b.title, b.authors FROM notes n LEFT JOIN books b ON b.key=n.book_key
               WHERE n.user_id=? ORDER BY n.book_key, n.page, n.id""",
            (user_id,),
        )

    # ------------------------------------------------------------------ files
    def file_id(self, key: str, fmt: str) -> str | None:
        row = self.one("SELECT file_id FROM files WHERE book_key=? AND fmt=?", (key, fmt))
        return row["file_id"] if row else None

    def save_file(self, key: str, fmt: str, file_id: str, sha256: str, size: int) -> None:
        self.execute(
            "INSERT OR REPLACE INTO files (book_key, fmt, file_id, sha256, size) VALUES (?,?,?,?,?)",
            (key, fmt, file_id, sha256, size),
        )

    # ------------------------------------------------------------------ achievements
    def grant(self, user_id: int, code: str) -> bool:
        cur = self.execute(
            "INSERT OR IGNORE INTO achievements (user_id, code, at) VALUES (?,?,?)", (user_id, code, time.time())
        )
        return cur.rowcount > 0

    def achievements(self, user_id: int) -> list[str]:
        return [r["code"] for r in self.all("SELECT code FROM achievements WHERE user_id=? ORDER BY at", (user_id,))]

    # ------------------------------------------------------------------ polls
    def save_poll(self, poll_id: str, chat_id: int, correct: int, kind: str) -> None:
        self.execute(
            "INSERT OR REPLACE INTO polls (poll_id, chat_id, correct, kind, created_at) VALUES (?,?,?,?,?)",
            (poll_id, chat_id, correct, kind, time.time()),
        )

    def poll(self, poll_id: str) -> sqlite3.Row | None:
        return self.one("SELECT * FROM polls WHERE poll_id=?", (poll_id,))

    # ------------------------------------------------------------------ drips
    def drip(self, user_id: int) -> sqlite3.Row:
        row = self.one("SELECT * FROM drips WHERE user_id=?", (user_id,))
        if row is None:
            self.execute("INSERT INTO drips (user_id) VALUES (?)", (user_id,))
            row = self.one("SELECT * FROM drips WHERE user_id=?", (user_id,))
        assert row is not None
        return row

    def set_drip(self, user_id: int, **fields: Any) -> None:
        self.drip(user_id)
        cols = ", ".join(f"{k}=?" for k in fields)
        self.execute(f"UPDATE drips SET {cols} WHERE user_id=?", (*fields.values(), user_id))

    def active_drips(self) -> list[sqlite3.Row]:
        return self.all("SELECT * FROM drips WHERE active=1")

    # ------------------------------------------------------------------ clubs
    def club(self, chat_id: int) -> sqlite3.Row | None:
        return self.one("SELECT * FROM clubs WHERE chat_id=?", (chat_id,))

    def set_club(self, chat_id: int, **fields: Any) -> None:
        if self.club(chat_id) is None:
            self.execute("INSERT INTO clubs (chat_id, created_at) VALUES (?,?)", (chat_id, time.time()))
        cols = ", ".join(f"{k}=?" for k in fields)
        self.execute(f"UPDATE clubs SET {cols} WHERE chat_id=?", (*fields.values(), chat_id))

    def active_clubs(self) -> list[sqlite3.Row]:
        return self.all("SELECT * FROM clubs WHERE active=1 AND book_key IS NOT NULL")

    def join_club(self, chat_id: int, user_id: int, name: str) -> bool:
        cur = self.execute(
            "INSERT OR IGNORE INTO club_members (chat_id, user_id, name) VALUES (?,?,?)", (chat_id, user_id, name)
        )
        return cur.rowcount > 0

    def club_members(self, chat_id: int) -> list[sqlite3.Row]:
        return self.all("SELECT * FROM club_members WHERE chat_id=?", (chat_id,))

    # ------------------------------------------------------------------ admin
    def totals(self) -> dict[str, int]:
        q = lambda sql: (self.one(sql) or {"c": 0})["c"]  # noqa: E731
        return {
            "usuarios": q("SELECT COUNT(*) c FROM users"),
            "livros_no_catalogo": q("SELECT COUNT(*) c FROM books"),
            "na_estante": q("SELECT COUNT(*) c FROM shelf"),
            "lidos": q("SELECT COUNT(*) c FROM shelf WHERE status='done'"),
            "paginas_lidas": q("SELECT COALESCE(SUM(pages_total),0) c FROM users"),
            "notas": q("SELECT COUNT(*) c FROM notes"),
            "clubes_ativos": q("SELECT COUNT(*) c FROM clubs WHERE active=1"),
            "gotas_ativas": q("SELECT COUNT(*) c FROM drips WHERE active=1"),
        }
