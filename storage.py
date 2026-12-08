"""Small SQLite store for per-chat bot preferences."""

import sqlite3
from pathlib import Path


class SettingsStore:
    def __init__(self, database_path: str) -> None:
        path = Path(database_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self._connection = sqlite3.connect(str(path), check_same_thread=False)
        self._connection.execute(
            """
            CREATE TABLE IF NOT EXISTS chat_settings (
                chat_id INTEGER PRIMARY KEY,
                default_profile_id INTEGER NOT NULL DEFAULT 1
            )
            """
        )
        self._connection.commit()

    def get_default_profile(self, chat_id: int) -> int:
        row = self._connection.execute(
            "SELECT default_profile_id FROM chat_settings WHERE chat_id = ?",
            (chat_id,),
        ).fetchone()
        return int(row[0]) if row else 1

    def set_default_profile(self, chat_id: int, profile_id: int) -> None:
        self._connection.execute(
            """
            INSERT INTO chat_settings (chat_id, default_profile_id)
            VALUES (?, ?)
            ON CONFLICT(chat_id) DO UPDATE SET
                default_profile_id = excluded.default_profile_id
            """,
            (chat_id, profile_id),
        )
        self._connection.commit()

    def close(self) -> None:
        self._connection.close()
