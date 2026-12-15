"""Database layer. Uses SQLite locally and PostgreSQL when DATABASE_URL is set.

A thin wrapper hides the differences (placeholders, INSERT OR IGNORE, lastrowid) so the
rest of the app writes one style of SQL."""
import os
import re
import sqlite3
from datetime import datetime, timedelta, timezone

from flask import g

DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = "postgresql://" + DATABASE_URL[len("postgres://"):]
IS_PG = DATABASE_URL.startswith("postgresql://")
DB_PATH = os.environ.get("DATABASE", os.path.join(os.path.dirname(__file__), "portal.db"))
TZ = timezone(timedelta(minutes=int(os.environ.get("APP_TZ_OFFSET_MINUTES", "330"))))  # default IST


def local_now():
    return datetime.now(TZ).replace(tzinfo=None)


SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    password TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('student','alumni','admin')),
    verified INTEGER NOT NULL DEFAULT 0,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS profiles (
    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    batch INTEGER, branch TEXT DEFAULT '', company TEXT DEFAULT '', job_title TEXT DEFAULT '',
    location TEXT DEFAULT '', skills TEXT DEFAULT '', interests TEXT DEFAULT '', bio TEXT DEFAULT '',
    linkedin TEXT DEFAULT '', open_to_mentor INTEGER DEFAULT 0,
    target_role TEXT DEFAULT '', target_company TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS connections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id INTEGER NOT NULL REFERENCES users(id),
    alumni_id INTEGER NOT NULL REFERENCES users(id),
    status TEXT NOT NULL DEFAULT 'pending',
    message TEXT DEFAULT '',
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(student_id, alumni_id)
);
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sender_id INTEGER NOT NULL REFERENCES users(id),
    receiver_id INTEGER NOT NULL REFERENCES users(id),
    body TEXT NOT NULL,
    is_read INTEGER DEFAULT 0,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    host_id INTEGER NOT NULL REFERENCES users(id),
    title TEXT NOT NULL, kind TEXT NOT NULL, description TEXT DEFAULT '',
    starts_at TEXT NOT NULL, link TEXT DEFAULT '', capacity INTEGER DEFAULT 0,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS event_rsvps (
    event_id INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id),
    PRIMARY KEY (event_id, user_id)
);
CREATE TABLE IF NOT EXISTS mentorships (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id INTEGER NOT NULL REFERENCES users(id),
    alumni_id INTEGER NOT NULL REFERENCES users(id),
    goal TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'requested',
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS mentorship_goals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    mentorship_id INTEGER NOT NULL REFERENCES mentorships(id) ON DELETE CASCADE,
    title TEXT NOT NULL, done INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS mentorship_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    mentorship_id INTEGER NOT NULL REFERENCES mentorships(id) ON DELETE CASCADE,
    scheduled_at TEXT NOT NULL, agenda TEXT DEFAULT '', notes TEXT DEFAULT '',
    status TEXT DEFAULT 'planned'
);
CREATE TABLE IF NOT EXISTS mentorship_feedback (
    mentorship_id INTEGER PRIMARY KEY REFERENCES mentorships(id) ON DELETE CASCADE,
    rating INTEGER NOT NULL, comment TEXT DEFAULT ''
);
"""



ID_TABLES = {"users", "connections", "messages", "events", "mentorships", "mentorship_goals", "mentorship_sessions"}


def schema_sql():
    if not IS_PG:
        return SCHEMA
    return (SCHEMA.replace("INTEGER PRIMARY KEY AUTOINCREMENT", "SERIAL PRIMARY KEY")
            .replace("TEXT DEFAULT CURRENT_TIMESTAMP", "TEXT DEFAULT to_char(now(), 'YYYY-MM-DD HH24:MI:SS')"))


class Row(dict):
    """PostgreSQL row: supports row["col"], row.col (Jinja) and row[0] like sqlite3.Row."""

    def __getitem__(self, k):
        if isinstance(k, int):
            return list(self.values())[k]
        return super().__getitem__(k)


def _row_factory(cursor):
    cols = [c.name for c in cursor.description] if cursor.description else []
    return lambda values: Row(zip(cols, values))


def _to_pg(sql):
    s = sql.replace("%", "%%").replace("?", "%s")
    m = re.match(r"\s*INSERT\s+(OR\s+IGNORE\s+)?INTO\s+(\w+)", s, re.I)
    returning = False
    if m:
        if m.group(1):
            s = re.sub(r"INSERT\s+OR\s+IGNORE", "INSERT", s, count=1, flags=re.I).rstrip().rstrip(";") + " ON CONFLICT DO NOTHING"
        if m.group(2).lower() in ID_TABLES:
            s += " RETURNING id"
            returning = True
    return s, returning


class _PGCursor:
    def __init__(self, cur, returning):
        self.cur, self.lastrowid = cur, None
        if returning:
            row = cur.fetchone()
            self.lastrowid = row["id"] if row else None

    def fetchone(self):
        return self.cur.fetchone()

    def fetchall(self):
        return self.cur.fetchall()

    def __iter__(self):
        return iter(self.cur)

    @property
    def rowcount(self):
        return self.cur.rowcount


class Conn:
    def __init__(self, raw):
        self.raw = raw

    def execute(self, sql, params=()):
        if IS_PG:
            sql, returning = _to_pg(sql)
            return _PGCursor(self.raw.execute(sql, tuple(params)), returning)
        return self.raw.execute(sql, tuple(params))

    def commit(self):
        self.raw.commit()

    def rollback(self):
        self.raw.rollback()

    def close(self):
        self.raw.close()


def connect():
    if IS_PG:
        import psycopg
        return Conn(psycopg.connect(DATABASE_URL, row_factory=_row_factory, connect_timeout=15, prepare_threshold=None))  # no server-side prepared statements: works behind poolers
    raw = sqlite3.connect(DB_PATH)
    raw.row_factory = sqlite3.Row
    raw.execute("PRAGMA foreign_keys=ON")
    return Conn(raw)


def get_db():
    if "db" not in g:
        g.db = connect()
    return g.db


def close_db(_=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    if IS_PG:
        import psycopg
        with psycopg.connect(DATABASE_URL, connect_timeout=15, prepare_threshold=None) as c:
            # Transaction-level lock: several workers may start at once, and it is also safe behind a connection pooler.
            c.execute("SELECT pg_advisory_xact_lock(7342)")
            c.execute(schema_sql())
    else:
        raw = sqlite3.connect(DB_PATH)
        raw.executescript(SCHEMA)
        raw.commit()
        raw.close()
