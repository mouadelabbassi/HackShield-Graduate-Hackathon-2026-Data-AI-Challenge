import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

from .cli import encode_json


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def serialized(value):
    return json.dumps(value, default=encode_json, allow_nan=False)


class DemoStore:
    def __init__(self, path):
        self.path = path
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS claims (
                    id TEXT PRIMARY KEY, claim_id TEXT NOT NULL, phase TEXT NOT NULL, created_at TEXT NOT NULL,
                    fixture INTEGER NOT NULL, data TEXT, form TEXT, seconds REAL, error TEXT
                );
                CREATE TABLE IF NOT EXISTS reviews (
                    id INTEGER PRIMARY KEY, claim_key TEXT NOT NULL REFERENCES claims(id), recorded_at TEXT NOT NULL,
                    outcome TEXT NOT NULL, justification TEXT NOT NULL
                );
            """)
            db.execute("UPDATE claims SET phase='failed', error='Processing was interrupted.' "
                       "WHERE phase IN ('queued','validating','extracting','analyzing','deciding')")

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            with db:
                yield db
        finally:
            db.close()

    def enqueue(self, key, claim_id, form):
        with self.connect() as db:
            db.execute("INSERT INTO claims(id,claim_id,phase,created_at,fixture,form) VALUES(?,?,?,?,?,?)",
                       (key, claim_id, "queued", now(), 0, serialized(form)))

    def phase(self, key, phase):
        with self.connect() as db:
            db.execute("UPDATE claims SET phase=? WHERE id=? AND data IS NULL", (phase, key))

    def fail(self, key):
        with self.connect() as db:
            db.execute("UPDATE claims SET phase='failed',error=? WHERE id=? AND data IS NULL",
                       ("Processing could not finish. Submit the test dossier again to retry.", key))

    def complete(self, key, row, elapsed):
        with self.connect() as db:
            db.execute("UPDATE claims SET phase='complete', data=?, seconds=? WHERE id=? AND data IS NULL",
                       (serialized(row), elapsed, key))

    def seed(self, records):
        with self.connect() as db:
            db.executemany("INSERT OR IGNORE INTO claims(id,claim_id,phase,created_at,fixture,data,form,seconds) "
                           "VALUES(?,?,'complete',?,1,?,?,?)", records)

    def list_claims(self):
        with self.connect() as db:
            rows = db.execute("""SELECT *, (SELECT outcome FROM reviews WHERE claim_key=claims.id
                              ORDER BY id DESC LIMIT 1) AS review_outcome FROM claims
                              ORDER BY created_at DESC, id""").fetchall()
        result = []
        for row in rows:
            payload = json.loads(row["data"]) if row["data"] else {}
            decision = payload.get("decision", {})
            result.append({key: row[key] for key in ("id", "claim_id", "phase", "created_at", "fixture", "review_outcome",
                                                    "error")}
                          | {"outcome": decision.get("outcome"), "route": decision.get("route"),
                             "confidence": (decision.get("decision_confidence") or {}).get("level"),
                             "citation": decision.get("citation_validation"),
                             "risk": (decision.get("fraud") or {}).get("risk_level"),
                             "review_pending": decision.get("outcome") == "human_review"
                             and row["review_outcome"] not in {"covered", "not_covered"},
                             "incident_date": ((payload.get("claim") or {}).get("incident") or {}).get("date")})
        return result

    def detail(self, key):
        with self.connect() as db:
            row = db.execute("SELECT * FROM claims WHERE id=?", (key,)).fetchone()
            if row is None:
                raise KeyError(key)
            history = db.execute("SELECT id, recorded_at, outcome, justification FROM reviews WHERE claim_key=? ORDER BY id",
                                 (key,)).fetchall()
        return {**dict(row), "data": json.loads(row["data"]) if row["data"] else None,
                "form": json.loads(row["form"]) if row["form"] else None,
                "reviews": [dict(item) | {"reviewer": "Local reviewer"} for item in history]}

    def save_review(self, key, outcome, justification):
        if outcome not in ("covered", "not_covered", "request_information"):
            raise ValueError("Choose a supported reviewer outcome.")
        if type(justification) is not str or not 10 <= len(justification.strip()) <= 1500:
            raise ValueError("Provide a justification of 10 to 1,500 characters.")
        record = self.detail(key)
        decision = (record["data"] or {}).get("decision", {})
        if record["phase"] != "complete" or decision.get("outcome") != "human_review":
            raise ValueError("Only claims routed to human review accept reviewer outcomes.")
        with self.connect() as db:
            db.execute("INSERT INTO reviews(claim_key,recorded_at,outcome,justification) VALUES(?,?,?,?)",
                       (key, now(), outcome, justification.strip()))
        return self.detail(key)
