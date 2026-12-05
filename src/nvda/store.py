
import json
import os
import sqlite3
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock


def now():
    return datetime.now(timezone.utc)


def utc():
    return now().isoformat(timespec="milliseconds").replace("+00:00", "Z")


def instant(value):
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("Timestamp must include an offset")
    return parsed


def atomic(path, content):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as file:
        temporary = Path(file.name)
        file.write(content)
        file.flush()
        os.fsync(file.fileno())
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def atomic_json(path, value):
    atomic(path, json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8"))


class Store:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.log_lock = Lock()
        with self.connect() as db:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS outbox (
                    kind TEXT, scope TEXT, id TEXT, payload TEXT, receipt TEXT,
                    attempts INTEGER DEFAULT 0, terminal INTEGER DEFAULT 0, retry_at REAL DEFAULT 0,
                    last_attempt REAL DEFAULT 0,
                    PRIMARY KEY (kind, scope, id)
                );
                CREATE TABLE IF NOT EXISTS state (name TEXT PRIMARY KEY, value TEXT NOT NULL);
            """)
            if "last_attempt" not in {column["name"] for column in db.execute("PRAGMA table_info(outbox)")}:
                db.execute("ALTER TABLE outbox ADD COLUMN last_attempt REAL DEFAULT 0")

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.root / "state.sqlite3", timeout=3)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def get(self, name, default=None):
        with self.connect() as db:
            row = db.execute("SELECT value FROM state WHERE name=?", (name,)).fetchone()
        return json.loads(row["value"]) if row else default

    def set(self, name, value):
        with self.connect() as db:
            db.execute("INSERT OR REPLACE INTO state VALUES (?, ?)", (name, json.dumps(value)))

    def enqueue(self, kind, scope, key, payload):
        with self.connect() as db:
            db.execute("INSERT OR IGNORE INTO outbox(kind,scope,id,payload) VALUES(?,?,?,?)",
                       (kind, scope, key, json.dumps(payload, allow_nan=False)))

    def row(self, kind, scope, key=None):
        with self.connect() as db:
            if key is not None:
                return db.execute("SELECT * FROM outbox WHERE kind=? AND scope=? AND id=?",
                                  (kind, scope, key)).fetchone()
            return db.execute("""SELECT * FROM outbox WHERE kind=? AND scope=? AND attempts>0
                                 ORDER BY last_attempt DESC, rowid DESC LIMIT 1""", (kind, scope)).fetchone()

    def rows(self, kind, scope, *, pending=False, accepted=False):
        clauses = {True: " AND terminal=0 AND receipt IS NULL AND retry_at<=?", False: ""}
        sql = "SELECT * FROM outbox WHERE kind=? AND scope=?" + clauses[pending]
        params = (kind, scope, now().timestamp()) if pending else (kind, scope)
        if accepted:
            sql += " AND receipt IS NOT NULL"
        with self.connect() as db:
            return list(db.execute(sql + " ORDER BY rowid", params))

    def attempt(self, row, receipt, terminal, retry_at):
        with self.connect() as db:
            db.execute("""UPDATE outbox AS target
                          SET attempts=attempts+1, receipt=?, terminal=?, retry_at=?,
                              last_attempt=(
                                  SELECT COALESCE(MAX(previous.last_attempt), 0) + 1
                                  FROM outbox AS previous
                                  WHERE previous.kind=target.kind AND previous.scope=target.scope
                              )
                          WHERE kind=? AND scope=? AND id=?""",
                       (json.dumps(receipt) if receipt else None, int(terminal), retry_at,
                        row["kind"], row["scope"], row["id"]))

    def log(self, name, entry):
        line = json.dumps(entry, ensure_ascii=False, allow_nan=False) + "\n"
        with self.log_lock, (self.root / name).open("a", encoding="utf-8", newline="\n") as file:
            file.write(line)
            file.flush()
            os.fsync(file.fileno())
