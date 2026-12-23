"""SQLite persistence for chat preferences and the private-bot user allowlist."""

import json
import sqlite3
from pathlib import Path


class SettingsStore:
    def __init__(self, database_path: str, initial_user_ids=(), admin_user_ids=()) -> None:
        path = Path(database_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self._connection = sqlite3.connect(str(path), check_same_thread=False)
        self._connection.execute("""
            CREATE TABLE IF NOT EXISTS retry_sources (
                chat_id INTEGER NOT NULL, message_id INTEGER NOT NULL,
                source_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
                PRIMARY KEY (chat_id, message_id)
            )
        """)
        self._connection.execute("""
            CREATE TABLE IF NOT EXISTS chat_settings (
                chat_id INTEGER PRIMARY KEY,
                default_profile_id INTEGER NOT NULL DEFAULT 2
            )
        """)
        self._connection.execute("""
            CREATE TABLE IF NOT EXISTS allowed_users (
                user_id INTEGER PRIMARY KEY,
                added_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)
        self._connection.execute("""
            CREATE TABLE IF NOT EXISTS custom_profiles (
                chat_id INTEGER PRIMARY KEY,
                config_json TEXT NOT NULL,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)

        self._connection.execute("""
            CREATE TABLE IF NOT EXISTS level_profiles (
                chat_id INTEGER NOT NULL,
                profile_id INTEGER NOT NULL,
                config_json TEXT NOT NULL,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (chat_id, profile_id)
            )
        """)

        self._connection.execute("""
            CREATE TABLE IF NOT EXISTS app_metadata (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
        """)

        self._connection.execute("""
            CREATE TABLE IF NOT EXISTS video_jobs (
                queue_order INTEGER PRIMARY KEY AUTOINCREMENT,
                token TEXT NOT NULL UNIQUE,
                chat_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                file_id TEXT NOT NULL,
                file_unique_id TEXT,
                file_size INTEGER,
                file_name TEXT,
                original_message_id INTEGER NOT NULL,
                media_group_id TEXT,
                status_message_id INTEGER,
                state TEXT NOT NULL,
                selected_profile_id INTEGER,
                include_audio INTEGER NOT NULL DEFAULT 1,
                display_name TEXT,
                menu_deadline REAL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)
        video_job_columns = {
            row[1] for row in self._connection.execute("PRAGMA table_info(video_jobs)")
        }
        if "file_unique_id" not in video_job_columns:
            self._connection.execute("ALTER TABLE video_jobs ADD COLUMN file_unique_id TEXT")
        if "caption" not in video_job_columns:
            self._connection.execute("ALTER TABLE video_jobs ADD COLUMN caption TEXT")
        if "caption_entities" not in video_job_columns:
            self._connection.execute("ALTER TABLE video_jobs ADD COLUMN caption_entities TEXT")

        chat_settings_columns = {
            row[1] for row in self._connection.execute("PRAGMA table_info(chat_settings)")
        }
        if "caption_type" not in chat_settings_columns:
            self._connection.execute(
                "ALTER TABLE chat_settings ADD COLUMN caption_type TEXT NOT NULL DEFAULT 'specs'"
            )

        self._connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_video_jobs_state_order ON video_jobs(state, queue_order)"
        )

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

        # Import newly configured environment IDs even on an existing database.
        # Remember each import so a user removed in the panel is not re-added
        # on every restart while the environment variable remains unchanged.
        for user_id in initial_user_ids:
            user_id = int(user_id)
            key = f"env_user_imported:{user_id}"
            imported = self._connection.execute(
                "SELECT 1 FROM app_metadata WHERE key = ?", (key,)
            ).fetchone()
            if not imported:
                self._connection.execute(
                    "INSERT OR IGNORE INTO allowed_users (user_id) VALUES (?)", (user_id,)
                )
                self._connection.execute(
                    "INSERT OR IGNORE INTO app_metadata (key, value) VALUES (?, '1')", (key,)
                )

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
        return int(row[0]) if row else 2

    def get_caption_type(self, chat_id: int) -> str:
        row = self._connection.execute(
            "SELECT caption_type FROM chat_settings WHERE chat_id = ?",
            (int(chat_id),),
        ).fetchone()
        value = str(row[0]) if row else "specs"
        return value if value in {"specs", "original", "none"} else "specs"

    def set_caption_type(self, chat_id: int, caption_type: str) -> None:
        if caption_type not in {"specs", "original", "none"}:
            raise ValueError("Unsupported caption type.")
        self._connection.execute("""
            INSERT INTO chat_settings (chat_id, caption_type)
            VALUES (?, ?)
            ON CONFLICT(chat_id) DO UPDATE SET
                caption_type = excluded.caption_type
        """, (int(chat_id), caption_type))
        self._connection.commit()

    def set_default_profile(self, chat_id: int, profile_id: int) -> None:
        self._connection.execute("""
            INSERT INTO chat_settings (chat_id, default_profile_id)
            VALUES (?, ?)
            ON CONFLICT(chat_id) DO UPDATE SET
                default_profile_id = excluded.default_profile_id
        """, (chat_id, profile_id))
        self._connection.commit()

    def save_custom_profile(self, chat_id: int, config: dict) -> None:
        payload = json.dumps(config, separators=(",", ":"), sort_keys=True)
        self._connection.execute("""
            INSERT INTO custom_profiles (chat_id, config_json)
            VALUES (?, ?)
            ON CONFLICT(chat_id) DO UPDATE SET
                config_json = excluded.config_json,
                updated_at = CURRENT_TIMESTAMP
        """, (int(chat_id), payload))
        self._connection.commit()

    def get_custom_profile(self, chat_id: int):
        row = self._connection.execute(
            "SELECT config_json FROM custom_profiles WHERE chat_id = ?",
            (int(chat_id),),
        ).fetchone()
        if not row:
            return None
        try:
            value = json.loads(row[0])
        except (TypeError, json.JSONDecodeError):
            return None
        return value if isinstance(value, dict) else None

    def save_level_profile(self, chat_id: int, profile_id: int, config: dict) -> None:
        payload = json.dumps(config, separators=(",", ":"), sort_keys=True)
        self._connection.execute("""
            INSERT INTO level_profiles (chat_id, profile_id, config_json)
            VALUES (?, ?, ?)
            ON CONFLICT(chat_id, profile_id) DO UPDATE SET
                config_json = excluded.config_json,
                updated_at = CURRENT_TIMESTAMP
        """, (int(chat_id), int(profile_id), payload))
        self._connection.commit()

    def get_level_profile(self, chat_id: int, profile_id: int):
        row = self._connection.execute(
            "SELECT config_json FROM level_profiles WHERE chat_id = ? AND profile_id = ?",
            (int(chat_id), int(profile_id)),
        ).fetchone()
        if not row:
            return None
        try:
            value = json.loads(row[0])
        except (TypeError, json.JSONDecodeError):
            return None
        return value if isinstance(value, dict) else None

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


    def add_video_job(self, *, token, chat_id, user_id, file_id, file_size,
                      file_name, original_message_id, file_unique_id=None, media_group_id=None,
                      status_message_id=None, state="queued",
                      selected_profile_id=None, include_audio=True,
                      display_name=None, menu_deadline=None,
                      caption=None, caption_entities=None):
        self._connection.execute("""
            INSERT INTO video_jobs (
                token, chat_id, user_id, file_id, file_unique_id, file_size, file_name,
                caption, caption_entities, original_message_id, media_group_id,
                status_message_id, state, selected_profile_id, include_audio, display_name,
                menu_deadline
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (token, int(chat_id), int(user_id), file_id, file_unique_id, file_size, file_name,
              caption, (json.dumps(caption_entities, separators=(",", ":"))
                        if caption_entities is not None else None),
              int(original_message_id), str(media_group_id) if media_group_id else None,
              status_message_id, state, selected_profile_id, int(bool(include_audio)),
              display_name, menu_deadline))
        self._connection.commit()

    def update_video_job(self, token, **fields):
        allowed = {
            "status_message_id", "state", "selected_profile_id", "include_audio",
            "display_name", "menu_deadline",
        }
        updates = [(key, int(value) if key == "include_audio" else value)
                   for key, value in fields.items() if key in allowed]
        if not updates:
            return
        assignments = ", ".join(f"{key} = ?" for key, _ in updates)
        self._connection.execute(
            f"UPDATE video_jobs SET {assignments} WHERE token = ?",
            tuple(value for _, value in updates) + (token,))
        self._connection.commit()

    def get_video_job(self, token):
        self._connection.row_factory = sqlite3.Row
        row = self._connection.execute(
            "SELECT * FROM video_jobs WHERE token = ?", (token,)
        ).fetchone()
        return dict(row) if row else None

    def list_video_jobs(self, states=None):
        self._connection.row_factory = sqlite3.Row
        if states:
            placeholders = ",".join("?" for _ in states)
            rows = self._connection.execute(
                f"SELECT * FROM video_jobs WHERE state IN ({placeholders}) ORDER BY queue_order",
                tuple(states)).fetchall()
        else:
            rows = self._connection.execute(
                "SELECT * FROM video_jobs ORDER BY queue_order"
            ).fetchall()
        return [dict(row) for row in rows]

    def cancel_video_jobs(self, *, chat_id, user_id, include_active=False):
        states = ("intake", "queued", "waiting_selection", "processing") if include_active else (
            "intake", "queued", "waiting_selection")
        placeholders = ",".join("?" for _ in states)
        cursor = self._connection.execute(
            f"UPDATE video_jobs SET state = 'cancelled' WHERE chat_id = ? AND user_id = ? "
            f"AND state IN ({placeholders})",
            (int(chat_id), int(user_id), *states))
        self._connection.commit()
        return cursor.rowcount

    def delete_video_job(self, token):
        self._connection.execute("DELETE FROM video_jobs WHERE token = ?", (token,))
        self._connection.commit()

    def remember_retry_source(self, chat_id, message_id, source_id, user_id):
        self._connection.execute(
            "INSERT OR REPLACE INTO retry_sources VALUES (?, ?, ?, ?)",
            (int(chat_id), int(message_id), int(source_id), int(user_id)))
        self._connection.commit()

    def retry_source(self, chat_id, message_id, user_id):
        row = self._connection.execute(
            "SELECT source_id FROM retry_sources WHERE chat_id=? AND message_id=? AND user_id=?",
            (int(chat_id), int(message_id), int(user_id))).fetchone()
        return row[0] if row else None

    def remember_original_source(self, chat_id, source_id, user_id):
        self.remember_retry_source(chat_id, source_id, source_id, user_id)

    def latest_retry_source(self, chat_id, user_id):
        row = self._connection.execute(
            "SELECT source_id FROM retry_sources WHERE chat_id=? AND user_id=? "
            "AND message_id=source_id ORDER BY rowid DESC LIMIT 1",
            (int(chat_id), int(user_id))).fetchone()
        if row is None:
            row = self._connection.execute(
                "SELECT source_id FROM retry_sources WHERE chat_id=? AND user_id=? "
                "ORDER BY rowid DESC LIMIT 1", (int(chat_id), int(user_id))).fetchone()
        return row[0] if row else None

    def close(self) -> None:
        self._connection.close()
