"""Proof tokens: short-lived signed statements that a session was allowed.

The signing secret comes from the TESSERA_SECRET environment variable. Create one with
    python3 -c "import secrets; print(secrets.token_hex(32))"
and set it in the shell or the host's secret settings. Never commit it. Changing it makes
every outstanding token invalid.

A token is signed, not encrypted: whoever holds it can read its contents. So it carries
only a random ID, the verdict and the times. The score and reasons stay on the server,
where a bot that got through cannot use them to improve.

Each token is accepted once, so one person's token cannot vouch for many submissions.
"""

import hashlib
import logging
import os
import secrets
from datetime import datetime, timedelta, timezone

import jwt

from api import models

LIFETIME = timedelta(minutes=10)
ALGORITHM = "HS256"
MIN_SECRET_BYTES = 32  # HS256 needs a key at least as long as its 256-bit output

# UNSAFE FOR PRODUCTION: this value is public, so anyone could sign their own tokens.
DEV_SECRET = "unsafe-dev-secret-do-not-use-in-production"

SECRET = os.environ.get("TESSERA_SECRET") or DEV_SECRET
if len(SECRET.encode()) < MIN_SECRET_BYTES:
    raise RuntimeError(f"TESSERA_SECRET must be at least {MIN_SECRET_BYTES} bytes long.")


def warn_if_unsafe():
    if SECRET == DEV_SECRET:
        logging.getLogger("uvicorn.error").warning(
            "TESSERA_SECRET is not set, so tokens use the public development secret. "
            "Fine for local testing, UNSAFE for production.")


def issue(verdict: str) -> str:
    now = datetime.now(timezone.utc)
    claims = {"jti": secrets.token_hex(16), "verdict": verdict, "iat": now, "exp": now + LIFETIME}
    return jwt.encode(claims, SECRET, algorithm=ALGORITHM)


def rejected(reason: str) -> dict:
    return {"human": False, "verdict": None, "reason": reason}


def redeem(token: str) -> dict:
    """Check a token and use it up. Only the first valid call succeeds.

    Failures say only "expired", "invalid" or "already_used". The token's holder could work
    those out anyway; anything more would help someone who is trying to forge one.
    """
    try:
        claims = jwt.decode(
            token, SECRET,
            algorithms=[ALGORITHM],  # never trust the algorithm named inside the token
            options={"require": ["jti", "verdict", "iat", "exp"]},
        )
    except jwt.ExpiredSignatureError:
        return rejected("expired")
    except jwt.InvalidTokenError:
        return rejected("invalid")

    jti_hash = hashlib.sha256(claims["jti"].encode()).hexdigest()
    if not models.mark_token_used(jti_hash, claims["exp"]):
        return rejected("already_used")
    return {"human": claims["verdict"] == "ALLOW", "verdict": claims["verdict"]}
