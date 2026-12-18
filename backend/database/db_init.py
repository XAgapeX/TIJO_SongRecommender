import os
import sqlite3

from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SQLALCHEMY_DATABASE_URL = f"sqlite:///{os.path.join(BASE_DIR, 'song_recommender.db')}"

engine = create_engine(SQLALCHEMY_DATABASE_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _get_user_columns(connection: sqlite3.Connection) -> set[str]:
    return {
        row[1]
        for row in connection.execute("PRAGMA table_info(users)").fetchall()
    }


def _create_rebuilt_users_table(connection: sqlite3.Connection) -> None:
    connection.execute("""
        CREATE TABLE users_new (
            id INTEGER NOT NULL PRIMARY KEY,
            username VARCHAR,
            email VARCHAR,
            password_hash VARCHAR NOT NULL,
            is_verified INTEGER NOT NULL DEFAULT 0,
            verification_token VARCHAR,
            terms_accepted INTEGER NOT NULL DEFAULT 0,
            marketing_consent INTEGER NOT NULL DEFAULT 0,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    """)


def _get_legacy_user_column_expressions(
    existing_columns: set[str],
) -> dict[str, str]:
    defaults = {
        "email": "NULL",
        "is_verified": "0",
        "verification_token": "NULL",
        "terms_accepted": "0",
        "marketing_consent": "0",
        "created_at": "CURRENT_TIMESTAMP",
    }
    return {
        name: name if name in existing_columns else default
        for name, default in defaults.items()
    }


def _copy_legacy_users(
    connection: sqlite3.Connection,
    existing_columns: set[str],
) -> None:
    expressions = _get_legacy_user_column_expressions(existing_columns)
    connection.execute(f"""
        INSERT INTO users_new
            (id, username, email, password_hash, is_verified, verification_token,
             terms_accepted, marketing_consent, created_at)
        SELECT
            id,
            NULLIF(username, ''),
            {expressions["email"]},
            password_hash,
            {expressions["is_verified"]},
            {expressions["verification_token"]},
            {expressions["terms_accepted"]},
            {expressions["marketing_consent"]},
            {expressions["created_at"]}
        FROM users
    """)


def _create_user_indexes(connection: sqlite3.Connection) -> None:
    connection.execute("CREATE UNIQUE INDEX IF NOT EXISTS ix_users_username ON users(username)")
    connection.execute("CREATE UNIQUE INDEX IF NOT EXISTS ix_users_email ON users(email)")
    connection.execute("CREATE INDEX IF NOT EXISTS ix_users_id ON users(id)")


def _rebuild_legacy_users_table(
    connection: sqlite3.Connection,
    existing_columns: set[str],
) -> set[str]:
    connection.execute("PRAGMA foreign_keys=OFF")
    _create_rebuilt_users_table(connection)
    _copy_legacy_users(connection, existing_columns)
    connection.execute("DROP TABLE users")
    connection.execute("ALTER TABLE users_new RENAME TO users")
    _create_user_indexes(connection)
    connection.commit()
    connection.execute("PRAGMA foreign_keys=ON")
    return _get_user_columns(connection)


def _add_missing_user_columns(
    connection: sqlite3.Connection,
    existing_columns: set[str],
) -> None:
    additions = [
        ("email", "TEXT"),
        ("is_verified", "INTEGER NOT NULL DEFAULT 0"),
        ("verification_token", "TEXT"),
        ("terms_accepted", "INTEGER NOT NULL DEFAULT 0"),
        ("marketing_consent", "INTEGER NOT NULL DEFAULT 0"),
    ]
    for name, definition in additions:
        if name not in existing_columns:
            connection.execute(f"ALTER TABLE users ADD COLUMN {name} {definition}")


def ensure_user_columns():
    """Adds the authentication columns to databases created by earlier versions."""
    connection = sqlite3.connect(os.path.join(BASE_DIR, "song_recommender.db"))
    try:
        with connection:
            _ensure_user_columns(connection)
    finally:
        connection.close()


def _ensure_user_columns(connection: sqlite3.Connection) -> None:
    table_info = connection.execute("PRAGMA table_info(users)").fetchall()
    columns = {row[1] for row in table_info}
    username_info = next((row for row in table_info if row[1] == "username"), None)
    if username_info and username_info[3]:
        columns = _rebuild_legacy_users_table(connection, columns)
    _add_missing_user_columns(connection, columns)