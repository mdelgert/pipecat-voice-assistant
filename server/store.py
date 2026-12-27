"""Chat history in a local SQLite file. Standard library only.

Holds what was said, which model answered and which tools ran (names, argument
names and outcomes, never argument values or results).
"""

import json
import os
import sqlite3
import time
import uuid
from pathlib import Path

TITLE_LENGTH = 48

SCHEMA = """
CREATE TABLE IF NOT EXISTS chats (
    id TEXT PRIMARY KEY, title TEXT NOT NULL, provider TEXT NOT NULL,
    shared TEXT NOT NULL DEFAULT '[]', created REAL NOT NULL, updated REAL NOT NULL);
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat TEXT NOT NULL REFERENCES chats(id) ON DELETE CASCADE,
    role TEXT NOT NULL, text TEXT NOT NULL, provider TEXT, model TEXT,
    activity TEXT NOT NULL DEFAULT '[]', note TEXT, created REAL NOT NULL);
CREATE INDEX IF NOT EXISTS messages_chat ON messages(chat, id);
"""


def title_from(text: str) -> str:
    line = " ".join(text.split())
    if len(line) <= TITLE_LENGTH:
        return line or "New chat"
    return line[:TITLE_LENGTH].rsplit(" ", 1)[0] + "…"


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        # Created private before SQLite opens it; its journal files copy the mode.
        os.close(os.open(path, os.O_CREAT | os.O_RDWR, 0o600))
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys=ON")
        self._db.execute("PRAGMA secure_delete=ON")  # deleted chats are overwritten
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.executescript(SCHEMA)

    def close(self) -> None:
        self._db.close()

    def create(self, title: str, provider: str) -> dict:
        now = time.time()
        key = uuid.uuid4().hex
        self._db.execute(
            "INSERT INTO chats(id, title, provider, created, updated) VALUES (?, ?, ?, ?, ?)",
            (key, title_from(title), provider, now, now),
        )
        return self.chat(key)

    def chats(self) -> list[dict]:
        rows = self._db.execute("SELECT * FROM chats ORDER BY updated DESC, rowid DESC")
        return [self._chat(row) for row in rows]

    def chat(self, key: str | None) -> dict | None:
        row = self._db.execute("SELECT * FROM chats WHERE id = ?", (key,)).fetchone()
        return self._chat(row) if row else None

    @staticmethod
    def _chat(row) -> dict:
        return {**dict(row), "shared": json.loads(row["shared"])}

    def rename(self, key: str, title: str) -> bool:
        cursor = self._db.execute(
            "UPDATE chats SET title = ? WHERE id = ?", (title_from(title), key)
        )
        return cursor.rowcount > 0

    def delete(self, key: str) -> bool:
        cursor = self._db.execute("DELETE FROM chats WHERE id = ?", (key,))
        if cursor.rowcount:
            self._db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        return cursor.rowcount > 0

    def use(self, key: str, provider: str, shared_with: str | None = None) -> None:
        """Remember the chat's provider, and an origin the user agreed to send it to."""
        chat = self.chat(key)
        if not chat:
            return
        shared = chat["shared"]
        if shared_with and shared_with not in shared:
            shared.append(shared_with)
        self._db.execute(
            "UPDATE chats SET provider = ?, shared = ? WHERE id = ?",
            (provider, json.dumps(shared), key),
        )

    def messages(self, key: str) -> list[dict]:
        rows = self._db.execute("SELECT * FROM messages WHERE chat = ? ORDER BY id", (key,))
        return [{**dict(row), "activity": json.loads(row["activity"])} for row in rows]

    def add(self, chat: str, role: str, text: str, **fields) -> int | None:
        """The new message's id, or None if the chat has been deleted."""
        if not self.chat(chat):
            return None
        now = time.time()
        cursor = self._db.execute(
            "INSERT INTO messages(chat, role, text, provider, model, created) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (chat, role, text, fields.get("provider"), fields.get("model"), now),
        )
        self._db.execute("UPDATE chats SET updated = ? WHERE id = ?", (now, chat))
        return cursor.lastrowid

    def update(self, message: int, text: str, activity: list, note: str | None) -> None:
        self._db.execute(
            "UPDATE messages SET text = ?, activity = ?, note = ? WHERE id = ?",
            (text, json.dumps(activity), note, message),
        )
