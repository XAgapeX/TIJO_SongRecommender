import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from backend.database import db_init


class UserSchemaMigrationTests(unittest.TestCase):
    def setUp(self):
        # Arrange
        self.temp_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_directory.cleanup)
        self.base_dir_patcher = patch.object(db_init, "BASE_DIR", self.temp_directory.name)
        self.base_dir_patcher.start()
        self.addCleanup(self.base_dir_patcher.stop)
        self.database_path = Path(self.temp_directory.name) / "song_recommender.db"

    def create_database(self, schema: str, rows: tuple = ()) -> None:
        with closing(sqlite3.connect(self.database_path)) as connection:
            with connection:
                connection.execute(schema)
                connection.executemany(
                    "INSERT INTO users (id, username, password_hash) VALUES (?, ?, ?)",
                    rows,
                )

    def test_adds_missing_auth_columns_and_is_idempotent(self):
        # Arrange
        self.create_database(
            """
            CREATE TABLE users (
                id INTEGER PRIMARY KEY,
                username VARCHAR,
                password_hash VARCHAR NOT NULL
            )
            """,
            ((1, "listener", "hashed-password"),),
        )

        # Act
        db_init.ensure_user_columns()
        db_init.ensure_user_columns()

        # Assert
        with closing(sqlite3.connect(self.database_path)) as connection:
            columns = {
                row[1]
                for row in connection.execute("PRAGMA table_info(users)").fetchall()
            }
            user = connection.execute(
                """
                SELECT username, is_verified, verification_token,
                       terms_accepted, marketing_consent
                FROM users WHERE id = 1
                """
            ).fetchone()
        self.assertTrue(
            {
                "email",
                "is_verified",
                "verification_token",
                "terms_accepted",
                "marketing_consent",
            }.issubset(columns)
        )
        self.assertEqual(user, ("listener", 0, None, 0, 0))

    def test_rebuilds_required_username_column_and_preserves_users(self):
        # Arrange
        self.create_database(
            """
            CREATE TABLE users (
                id INTEGER PRIMARY KEY,
                username VARCHAR NOT NULL,
                password_hash VARCHAR NOT NULL
            )
            """,
            (
                (1, "", "legacy-password"),
                (2, "listener", "current-password"),
            ),
        )

        # Act
        db_init.ensure_user_columns()

        # Assert
        with closing(sqlite3.connect(self.database_path)) as connection:
            users = connection.execute(
                """
                SELECT id, username, password_hash, is_verified,
                       terms_accepted, marketing_consent
                FROM users ORDER BY id
                """
            ).fetchall()
            username_index = connection.execute(
                "PRAGMA index_list(users)"
            ).fetchall()
            username_not_null = next(
                row[3]
                for row in connection.execute("PRAGMA table_info(users)").fetchall()
                if row[1] == "username"
            )

        self.assertEqual(
            users,
            [
                (1, None, "legacy-password", 0, 0, 0),
                (2, "listener", "current-password", 0, 0, 0),
            ],
        )
        self.assertEqual(username_not_null, 0)
        self.assertIn("ix_users_username", {row[1] for row in username_index})


if __name__ == "__main__":
    unittest.main()
