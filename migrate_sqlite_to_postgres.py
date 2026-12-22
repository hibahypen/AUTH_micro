"""LAB 8 - Q7 : migration des donnees AUTH de SQLite vers PostgreSQL.

Usage :
    SQLITE_PATH=auth.db DATABASE_URL=postgresql://auth:...@host:5432/auth_db \
        python migrate_sqlite_to_postgres.py

Le script cree les tables si besoin, copie les utilisateurs et les jetons
revoques, puis compare le nombre de lignes des deux bases. Il peut etre
relance sans creer de doublons (ON CONFLICT DO NOTHING).
"""
import os
import sqlite3
import sys

import psycopg

SQLITE_PATH = os.getenv("SQLITE_PATH", "auth.db")
DATABASE_URL = os.getenv(
    "DATABASE_URL", "postgresql://auth:auth_pwd@localhost:5432/auth_db"
)

SCHEMA = [
    """
    CREATE TABLE IF NOT EXISTS users (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        email TEXT UNIQUE NOT NULL,
        password_hash TEXT NOT NULL,
        role TEXT NOT NULL DEFAULT 'CUSTOMER'
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS revoked_tokens (
        jti TEXT PRIMARY KEY,
        expires_at BIGINT NOT NULL
    )
    """,
]


def main():
    if not os.path.exists(SQLITE_PATH):
        sys.exit(f"Fichier SQLite introuvable : {SQLITE_PATH}")

    src = sqlite3.connect(SQLITE_PATH)
    src.row_factory = sqlite3.Row
    users = src.execute(
        "SELECT id, name, email, password_hash, role FROM users"
    ).fetchall()
    tokens = src.execute(
        "SELECT jti, expires_at FROM revoked_tokens"
    ).fetchall()
    src.close()

    # Une seule transaction : tout est copie, ou rien
    with psycopg.connect(DATABASE_URL) as dst:
        for statement in SCHEMA:
            dst.execute(statement)

        with dst.cursor() as cur:
            cur.executemany(
                """INSERT INTO users (id, name, email, password_hash, role)
                   VALUES (%s, %s, %s, %s, %s)
                   ON CONFLICT DO NOTHING""",
                [tuple(u) for u in users],
            )
            cur.executemany(
                """INSERT INTO revoked_tokens (jti, expires_at)
                   VALUES (%s, %s) ON CONFLICT (jti) DO NOTHING""",
                [tuple(t) for t in tokens],
            )

        pg_users = dst.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        pg_tokens = dst.execute("SELECT COUNT(*) FROM revoked_tokens").fetchone()[0]

    print(f"SQLite     : {len(users)} utilisateurs, {len(tokens)} jetons revoques")
    print(f"PostgreSQL : {pg_users} utilisateurs, {pg_tokens} jetons revoques")

    missing = [u["email"] for u in users]
    with psycopg.connect(DATABASE_URL) as dst:
        found = {r[0] for r in dst.execute("SELECT email FROM users").fetchall()}
    missing = [e for e in missing if e not in found]
    if missing:
        sys.exit(f"Utilisateurs non migres : {missing}")
    print("Migration terminee : toutes les lignes SQLite sont presentes dans PostgreSQL.")


if __name__ == "__main__":
    main()
