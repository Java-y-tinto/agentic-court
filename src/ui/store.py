# Chat persistence: stdlib sqlite3, one file at the repo root (gitignored, like
# the UI settings). Stores what the transcript needs to come back after a
# restart — user/assistant text per chat — not graph state; a restored chat's
# history is re-fed to the agent on its next message.

import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).resolve().parents[2] / ".sentinel-chats.db"


class ChatStore:
    def __init__(self, path: Path | None = None):
        # isolation_level=None: autocommit, every write lands immediately
        self._db = sqlite3.connect(path or DB_PATH, isolation_level=None)
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS chats (id TEXT PRIMARY KEY, title TEXT, created TEXT)")
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS messages (chat_id TEXT, role TEXT, text TEXT)")

    def upsert_chat(self, chat_id: str, title: str, created: str) -> None:
        self._db.execute(
            "INSERT INTO chats VALUES (?, ?, ?) ON CONFLICT(id) DO UPDATE SET title = excluded.title",
            (chat_id, title, created))

    def add_message(self, chat_id: str, role: str, text: str) -> None:
        self._db.execute("INSERT INTO messages VALUES (?, ?, ?)", (chat_id, role, text))

    def drop_last(self, chat_id: str, role: str) -> None:
        self._db.execute(
            "DELETE FROM messages WHERE rowid = (SELECT MAX(rowid) FROM messages "
            "WHERE chat_id = ? AND role = ?)", (chat_id, role))

    def delete_chat(self, chat_id: str) -> None:
        self._db.execute("DELETE FROM messages WHERE chat_id = ?", (chat_id,))
        self._db.execute("DELETE FROM chats WHERE id = ?", (chat_id,))

    def chats(self) -> list[tuple[str, str, str]]:
        """(id, title, created) oldest first."""
        return self._db.execute("SELECT id, title, created FROM chats ORDER BY rowid").fetchall()

    def messages(self, chat_id: str) -> list[tuple[str, str]]:
        """(role, text) in send order."""
        return self._db.execute(
            "SELECT role, text FROM messages WHERE chat_id = ? ORDER BY rowid", (chat_id,)).fetchall()

    def close(self) -> None:
        self._db.close()
