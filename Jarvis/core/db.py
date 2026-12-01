"""Ortak SQLite katmani — `data/jarvis.db` (WAL, timeout=30).

Logger kendi baglantisini kullanir; bu modul yeni ozelliklerin tablolarini
(user_memory, music_preferences, portfolio) tek yerden kurar. Her fonksiyon
kisa omurlu baglanti acar; WAL sayesinde okuma/yazma kilitlenmez.
"""
from __future__ import annotations

import logging
import sqlite3
import threading
from pathlib import Path

from config import settings

log = logging.getLogger("jarvis.db")

DB_PATH = settings.data_dir / "jarvis.db"
_LOCK = threading.Lock()
_INITIALIZED = False

SCHEMA = """
CREATE TABLE IF NOT EXISTS user_memory(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    category TEXT NOT NULL DEFAULT '',
    key TEXT NOT NULL DEFAULT '',
    value TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(category, key)
);

CREATE TABLE IF NOT EXISTS music_preferences(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    song TEXT NOT NULL,
    artist TEXT NOT NULL DEFAULT '',
    genre TEXT NOT NULL DEFAULT '',
    platform TEXT NOT NULL DEFAULT '',
    url TEXT NOT NULL DEFAULT '',
    play_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(song, artist)
);

CREATE TABLE IF NOT EXISTS portfolio(
    symbol TEXT PRIMARY KEY,
    quantity REAL NOT NULL DEFAULT 1,
    cost REAL NOT NULL DEFAULT 0,
    added_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS reminders(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    text TEXT NOT NULL,
    due_ts REAL NOT NULL,
    created_ts REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    kind TEXT NOT NULL DEFAULT 'reminder',
    chat_id INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS briefings(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    time_hhmm TEXT NOT NULL UNIQUE,
    enabled INTEGER NOT NULL DEFAULT 1,
    last_run_date TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS notes(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    content TEXT NOT NULL,
    tags TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS files_index(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    path TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    ext TEXT NOT NULL DEFAULT '',
    size INTEGER NOT NULL DEFAULT 0,
    mtime REAL NOT NULL DEFAULT 0,
    content TEXT NOT NULL DEFAULT '',
    indexed_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS clipboard_history(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    content TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'text',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_clipboard_created
    ON clipboard_history(created_at DESC);

CREATE TABLE IF NOT EXISTS routines(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    description TEXT NOT NULL DEFAULT '',
    steps TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS triggers(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    target TEXT NOT NULL DEFAULT '',
    condition TEXT NOT NULL DEFAULT '',
    threshold REAL NOT NULL DEFAULT 0,
    message TEXT NOT NULL DEFAULT '',
    enabled INTEGER NOT NULL DEFAULT 1,
    state TEXT NOT NULL DEFAULT '',
    last_fired REAL NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
"""

FTS_SCHEMA = """
CREATE VIRTUAL TABLE IF NOT EXISTS notes_fts USING fts5(
    title, content, tags, content='notes', content_rowid='id'
);
CREATE VIRTUAL TABLE IF NOT EXISTS files_fts USING fts5(
    name, path, content, content='files_index', content_rowid='id'
);
CREATE TRIGGER IF NOT EXISTS notes_ai AFTER INSERT ON notes BEGIN
    INSERT INTO notes_fts(rowid, title, content, tags)
    VALUES (new.id, new.title, new.content, new.tags);
END;
CREATE TRIGGER IF NOT EXISTS notes_ad AFTER DELETE ON notes BEGIN
    INSERT INTO notes_fts(notes_fts, rowid, title, content, tags)
    VALUES ('delete', old.id, old.title, old.content, old.tags);
END;
CREATE TRIGGER IF NOT EXISTS notes_au AFTER UPDATE ON notes BEGIN
    INSERT INTO notes_fts(notes_fts, rowid, title, content, tags)
    VALUES ('delete', old.id, old.title, old.content, old.tags);
    INSERT INTO notes_fts(rowid, title, content, tags)
    VALUES (new.id, new.title, new.content, new.tags);
END;
CREATE TRIGGER IF NOT EXISTS files_ai AFTER INSERT ON files_index BEGIN
    INSERT INTO files_fts(rowid, name, path, content)
    VALUES (new.id, new.name, new.path, new.content);
END;
CREATE TRIGGER IF NOT EXISTS files_ad AFTER DELETE ON files_index BEGIN
    INSERT INTO files_fts(files_fts, rowid, name, path, content)
    VALUES ('delete', old.id, old.name, old.path, old.content);
END;
CREATE TRIGGER IF NOT EXISTS files_au AFTER UPDATE ON files_index BEGIN
    INSERT INTO files_fts(files_fts, rowid, name, path, content)
    VALUES ('delete', old.id, old.name, old.path, old.content);
    INSERT INTO files_fts(rowid, name, path, content)
    VALUES (new.id, new.name, new.path, new.content);
END;
"""

_FTS_READY = False


def connect() -> sqlite3.Connection:
    """Kisa omurlu, thread-safe baglanti (WAL + 30 sn timeout)."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), timeout=30.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA busy_timeout=30000;")
    return conn


def init_db() -> None:
    """Yeni tablolari bir kez olusturur (idempotent) ve eski semayi tasir."""
    global _INITIALIZED, _FTS_READY
    with _LOCK:
        if _INITIALIZED:
            return
        conn = connect()
        try:
            conn.executescript(SCHEMA)
            # Eski surumden gelen music_preferences icin URL kolonu ekle.
            columns = {row[1] for row in conn.execute("PRAGMA table_info(music_preferences)")}
            if "url" not in columns:
                conn.execute(
                    "ALTER TABLE music_preferences ADD COLUMN url TEXT NOT NULL DEFAULT ''"
                )
            conn.execute(
                "UPDATE music_preferences SET url=artist, artist='' "
                "WHERE (url IS NULL OR url='') "
                "AND (artist LIKE 'http://%' OR artist LIKE 'https://%')"
            )
            try:
                conn.executescript(FTS_SCHEMA)
                _FTS_READY = True
            except sqlite3.Error as exc:
                _FTS_READY = False
                log.warning("FTS5 kullanilamiyor (LIKE aramasina dusulecek): %s", exc)
            conn.commit()
        finally:
            conn.close()
        _INITIALIZED = True


def fts_available() -> bool:
    init_db()
    return _FTS_READY


def query(sql: str, params: tuple = ()) -> list[dict]:
    """SELECT -> sozluk listesi (hata durumunda bos liste)."""
    init_db()
    try:
        conn = connect()
        try:
            rows = conn.execute(sql, params).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()
    except sqlite3.Error as exc:
        log.warning("DB okuma hatasi: %s", exc)
        return []


def execute(sql: str, params: tuple = ()) -> int:
    """INSERT/UPDATE/DELETE -> etkilenen satir sayisi (hata: -1)."""
    init_db()
    try:
        conn = connect()
        try:
            cursor = conn.execute(sql, params)
            conn.commit()
            return cursor.rowcount
        finally:
            conn.close()
    except sqlite3.Error as exc:
        log.warning("DB yazma hatasi: %s", exc)
        return -1


def insert(sql: str, params: tuple = ()) -> int:
    """INSERT -> yeni satir id'si (hata: -1)."""
    init_db()
    try:
        conn = connect()
        try:
            cursor = conn.execute(sql, params)
            conn.commit()
            return int(cursor.lastrowid or -1)
        finally:
            conn.close()
    except sqlite3.Error as exc:
        log.warning("DB ekleme hatasi: %s", exc)
        return -1


def db_path() -> Path:
    return DB_PATH
