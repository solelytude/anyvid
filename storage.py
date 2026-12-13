"""SQLite persistence for chat preferences and the private-bot user allowlist."""

import sqlite3
from pathlib import Path


class SettingsStore:
    def __init__(self, database_path: str, initial_user_ids=(), admin_user_ids=()) -> None:
        path = Path(database_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self._connection = sqlite3.connect(str(path), check_same_thread=False)
        self._connection.execute("""
            CREATE TABLE IF NOT EXISTS chat_settings (
                chat_id INTEGER PRIMARY KEY,
                default_profile_id INTEGER NOT NULL DEFAULT 1
            )
        """)
        self._connection.execute("""
            CREATE TABLE IF NOT EXISTS allowed_users (
                user_id INTEGER PRIMARY KEY,
                added_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)
        self._connection.execute("""
            CREATE TABLE IF NOT EXISTS app_metadata (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
        """)
        self._connection.commit()

        # Import the existing environment allowlist once, preserving access on upgrade.
        migrated = self._connection.execute(
            "SELECT value FROM app_metadata WHERE key = 'allowlist_initialized'"
        ).fetchone()
        if not migrated:
            for user_id in set(initial_user_ids) | set(admin_user_ids):
                self._connection.execute(
                    "INSERT OR IGNORE INTO allowed_users (user_id) VALUES (?)",
                    (int(user_id),),
                )
            self._connection.execute(
                "INSERT INTO app_metadata (key, value) VALUES ('allowlist_initialized', '1')"
            )
            self._connection.commit()

        # Administrators must always retain access.
        for user_id in admin_user_ids:
            self._connection.execute(
                "INSERT OR IGNORE INTO allowed_users (user_id) VALUES (?)",
                (int(user_id),),
            )
        self._connection.commit()
        self._admin_user_ids = frozenset(int(value) for value in admin_user_ids)

    def get_default_profile(self, chat_id: int) -> int:
        row = self._connection.execute(
            "SELECT default_profile_id FROM chat_settings WHERE chat_id = ?",
            (chat_id,),
        ).fetchone()
        return int(row[0]) if row else 1

    def set_default_profile(self, chat_id: int, profile_id: int) -> None:
        self._connection.execute("""
            INSERT INTO chat_settings (chat_id, default_profile_id)
            VALUES (?, ?)
            ON CONFLICT(chat_id) DO UPDATE SET
                default_profile_id = excluded.default_profile_id
        """, (chat_id, profile_id))
        self._connection.commit()

    def is_allowed(self, user_id: int) -> bool:
        row = self._connection.execute(
            "SELECT 1 FROM allowed_users WHERE user_id = ?", (int(user_id),)
        ).fetchone()
        return row is not None

    def is_admin(self, user_id: int) -> bool:
        return int(user_id) in self._admin_user_ids

    def add_user(self, user_id: int) -> bool:
        if user_id <= 0:
            return False
        cursor = self._connection.execute(
            "INSERT OR IGNORE INTO allowed_users (user_id) VALUES (?)", (int(user_id),)
        )
        self._connection.commit()
        return cursor.rowcount > 0

    def remove_user(self, user_id: int) -> bool:
        if self.is_admin(user_id):
            return False
        cursor = self._connection.execute(
            "DELETE FROM allowed_users WHERE user_id = ?", (int(user_id),)
        )
        self._connection.commit()
        return cursor.rowcount > 0

    def list_users(self) -> list[int]:
        rows = self._connection.execute(
            "SELECT user_id FROM allowed_users ORDER BY user_id"
        ).fetchall()
        return [int(row[0]) for row in rows]

    def close(self) -> None:
        self._connection.close()
