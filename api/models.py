"""SQLite session storage. One row per form submission."""

import json
import sqlite3
import threading
import time
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
DB_PATH = DATA_DIR / "tessera.db"

# Labeled sessions for training, split by who they came from. The bot file is public. The
# human file is ignored by git and must stay on this computer.
DATASET_PATHS = {
    0: DATA_DIR / "sessions.jsonl",
    1: DATA_DIR / "human_sessions.jsonl",
}
_dataset_lock = threading.Lock()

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

# Proof tokens that have been accepted once. Only a hash of each token's random ID is kept,
# never the token, and nothing here links back to a session.
USED_TOKENS_SCHEMA = """
CREATE TABLE IF NOT EXISTS used_tokens (
    jti_hash     TEXT PRIMARY KEY,
    expires_at   INTEGER NOT NULL  -- Unix time; the row is deleted soon after
)
"""
# Rows outlive their token by a minute, so a token presented in its last instant cannot be
# accepted twice.
USED_TOKEN_GRACE_SECONDS = 60


def connect() -> sqlite3.Connection:
    DATA_DIR.mkdir(exist_ok=True)
    return sqlite3.connect(DB_PATH)


def init_db() -> None:
    with closing(connect()) as conn, conn:
        conn.execute(SCHEMA)
        conn.execute(USED_TOKENS_SCHEMA)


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


def mark_token_used(jti_hash: str, expires_at: int) -> bool:
    """Record a token as used. Returns False if it already was.

    The primary key decides, not a separate lookup, so two simultaneous requests cannot
    both succeed. Expired rows are cleared here, which keeps the table small.
    """
    with closing(connect()) as conn, conn:
        conn.execute("DELETE FROM used_tokens WHERE expires_at < ?",
                     (int(time.time()) - USED_TOKEN_GRACE_SECONDS,))
        added = conn.execute("INSERT OR IGNORE INTO used_tokens VALUES (?, ?)",
                             (jti_hash, expires_at))
        return added.rowcount == 1


def add_to_dataset(session_id: str, label: int, source: str) -> str:
    """Copy a stored session's features to the bot or human dataset, chosen by label.

    The dataset keeps features, label and source only. The session id is used to find
    the features and is not written, and neither is the time, so a row cannot be traced
    back to when someone took part. Returns "saved", "duplicate" or "not_found".
    """
    with closing(connect()) as conn:
        row = conn.execute(
            "SELECT features FROM sessions WHERE id = ?", (session_id,)
        ).fetchone()
    if row is None:
        return "not_found"
    features = json.loads(row[0])

    # Two genuine sessions never match on every timing value, so an exact match means the
    # same session was sent twice. The lock keeps the check and the write together.
    with _dataset_lock, DATASET_PATHS[label].open("a+") as file:
        file.seek(0)
        if any(json.loads(line)["features"] == features for line in file):
            return "duplicate"
        file.write(json.dumps({"label": label, "source": source, "features": features}) + "\n")
    return "saved"
