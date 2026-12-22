"""SQLite session storage. One row per form submission."""

import json
import sqlite3
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
DB_PATH = DATA_DIR / "tessera.db"
DATASET_PATH = DATA_DIR / "sessions.jsonl"  # labeled sessions for training

# There is deliberately no column for answers, names, IP addresses or user agents.
# model_score stays NULL until the model is served (step 6).
SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id           TEXT PRIMARY KEY,
    created_at   TEXT NOT NULL,   -- UTC, ISO 8601
    features     TEXT NOT NULL,   -- JSON object of timing/interaction features
    rules_score  REAL,
    model_score  REAL,
    verdict      TEXT,            -- ALLOW / CHALLENGE / BLOCK
    reasons      TEXT             -- JSON list of top-3 explanations
)
"""


def connect() -> sqlite3.Connection:
    DATA_DIR.mkdir(exist_ok=True)
    return sqlite3.connect(DB_PATH)


def init_db() -> None:
    with closing(connect()) as conn, conn:
        conn.execute(SCHEMA)


def save_session(features: dict, result: dict) -> str:
    """Store one session with its rules result and return its server-generated id."""
    session_id = str(uuid.uuid4())
    created_at = datetime.now(timezone.utc).isoformat()
    # closing() closes the connection; the inner `conn` context commits or rolls back.
    with closing(connect()) as conn, conn:
        conn.execute(
            "INSERT INTO sessions (id, created_at, features, rules_score, verdict, reasons)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (session_id, created_at, json.dumps(features), result["score"],
             result["verdict"], json.dumps(result["explanations"])),
        )
    return session_id


def add_to_dataset(session_id: str, label: int, source: str) -> bool:
    """Copy a stored session's features to the training dataset with a label.

    Reading the features from the database means the dataset holds exactly what was
    scored. Returns False if the session does not exist.
    """
    with closing(connect()) as conn:
        row = conn.execute(
            "SELECT created_at, features FROM sessions WHERE id = ?", (session_id,)
        ).fetchone()
    if row is None:
        return False
    record = {
        "session_id": session_id, "created_at": row[0], "label": label,
        "source": source, "features": json.loads(row[1]),
    }
    with DATASET_PATH.open("a") as file:
        file.write(json.dumps(record) + "\n")
    return True
