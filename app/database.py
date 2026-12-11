import json
import sqlite3
import time
import uuid
from pathlib import Path


class Database:
    def __init__(self, path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(path)
        self.connection.row_factory = sqlite3.Row
        self.connection.executescript("""
            PRAGMA journal_mode = WAL;
            CREATE TABLE IF NOT EXISTS events (
                seq INTEGER PRIMARY KEY AUTOINCREMENT,
                id TEXT UNIQUE NOT NULL,
                kind TEXT NOT NULL,
                monitor_id TEXT NOT NULL,
                node_id TEXT NOT NULL,
                timestamp REAL NOT NULL,
                data TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS event_lookup
                ON events (kind, monitor_id, node_id, timestamp DESC);
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
        """)
        if self.get("database_id") is None:
            self.set("database_id", str(uuid.uuid4()))

    def get(self, key, default=None):
        row = self.connection.execute(
            "SELECT value FROM settings WHERE key = ?", (key,)
        ).fetchone()
        return json.loads(row["value"]) if row else default

    def set(self, key, value):
        with self.connection:
            self.connection.execute(
                "INSERT OR REPLACE INTO settings VALUES (?, ?)",
                (key, json.dumps(value)),
            )

    def add_events(self, events):
        with self.connection:
            self.connection.executemany(
                """
                INSERT OR IGNORE INTO events
                    (id, kind, monitor_id, node_id, timestamp, data)
                VALUES (?, ?, ?, ?, ?, ?)
            """,
                [
                    (
                        event["id"],
                        event["kind"],
                        event["monitor_id"],
                        event["node_id"],
                        event["timestamp"],
                        json.dumps(event),
                    )
                    for event in events
                ],
            )

    def latest(self, kind, monitor_id, node_id=None, revision=None):
        query = "SELECT data FROM events WHERE kind = ? AND monitor_id = ?"
        params = [kind, monitor_id]
        if node_id is not None:
            query += " AND node_id = ?"
            params.append(node_id)
        if revision is not None:
            query += " AND json_extract(data, '$.revision') = ?"
            params.append(revision)
        query += " ORDER BY timestamp DESC, id DESC LIMIT 1"
        row = self.connection.execute(query, params).fetchone()
        return json.loads(row["data"]) if row else None

    def incidents(self):
        rows = self.connection.execute("""
            SELECT data FROM events WHERE kind = 'incident'
            ORDER BY timestamp DESC, id DESC LIMIT 30
        """).fetchall()
        return [json.loads(row["data"]) for row in rows]

    def export(self, after, database_id):
        current_id = self.get("database_id")
        if database_id != current_id:
            after = 0
        rows = self.connection.execute(
            "SELECT seq, data FROM events WHERE seq > ? ORDER BY seq LIMIT 500",
            (after,),
        ).fetchall()
        return {
            "database_id": current_id,
            "cursor": rows[-1]["seq"] if rows else after,
            "events": [json.loads(row["data"]) for row in rows],
        }

    def close(self):
        self.connection.close()


def event(kind, monitor_id, node_id, **data):
    return {
        "id": str(uuid.uuid4()),
        "kind": kind,
        "monitor_id": monitor_id,
        "node_id": node_id,
        "timestamp": time.time(),
        **data,
    }
