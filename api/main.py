"""Tessera API. Run from the repo root: uvicorn api.main:app --reload"""

import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from api import models, tokens
from api.features import Features
from api.score import score_session

DEMO_DIR = Path(__file__).resolve().parent.parent / "demo"

# Labeling is off unless the server is started with TESSERA_COLLECT=1. Otherwise anyone
# who can reach the API could poison the training data.
COLLECT_ENABLED = os.environ.get("TESSERA_COLLECT") == "1"


@asynccontextmanager
async def lifespan(app: FastAPI):
    models.init_db()
    tokens.warn_if_unsafe()
    yield


app = FastAPI(title="Tessera", lifespan=lifespan)


class ScoreRequest(BaseModel):
    """One submission. Both levels reject unknown names; see api/features.py."""

    model_config = ConfigDict(extra="forbid")

    features: Features


class HumanLabel(BaseModel):
    """People are recorded under a code such as p01, never a name."""

    model_config = ConfigDict(extra="forbid")

    session_id: str
    label: Literal[1]
    source: Annotated[str, Field(pattern=r"^p[0-9]{2,3}$")]


class BotLabel(BaseModel):
    """Bots are recorded under their attacker config name."""

    model_config = ConfigDict(extra="forbid")

    session_id: str
    label: Literal[0]
    source: Annotated[str, Field(pattern=r"^bot_[a-z0-9_]{1,40}$")]


@app.exception_handler(RequestValidationError)
async def reject_invalid(request: Request, error: RequestValidationError):
    """Say which rule failed without echoing the rejected value, as FastAPI does by
    default. Rejected data then never reaches a response or an error-tracking log."""
    problems = [{"type": e["type"], "message": e["msg"]} for e in error.errors()]
    return JSONResponse(status_code=422, content={"errors": problems})


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/score")
def score(request: ScoreRequest):
    """Score one submission and store the result.

    This response goes to the visitor's browser, so it holds only the verdict and, for
    ALLOW, a proof token. The score and reasons stay in the database: showing them here
    would tell bot authors what to fix.
    """
    features = request.features.model_dump()
    result = score_session(features)
    session_id = models.save_session(features, result)
    allowed = result["verdict"] == "ALLOW"
    response = {
        "verdict": result["verdict"],
        "token": tokens.issue("ALLOW") if allowed else None,
    }
    if COLLECT_ENABLED:
        response["session_id"] = session_id  # collect mode needs it to label the session
    return response


@app.get("/verify")
def verify(response: Response, token: str = ""):
    """Called once by the site's server before it accepts a submission.

    This uses the token up: a second call with the same token is refused.
    """
    response.headers["Cache-Control"] = "no-store"  # a cached answer would defeat single use
    return tokens.redeem(token)


@app.post("/collect")
def collect(request: HumanLabel | BotLabel):
    """Collect mode: add an already scored session to the training dataset."""
    if not COLLECT_ENABLED:
        raise HTTPException(404, "Collect mode is off. Start the server with TESSERA_COLLECT=1.")
    status = models.add_to_dataset(request.session_id, request.label, request.source)
    if status == "not_found":
        raise HTTPException(404, "No such session.")
    return {"status": status, "source": request.source}


# Serving the demo from the API keeps everything on one origin, so no CORS setup yet.
app.mount("/demo", StaticFiles(directory=DEMO_DIR, html=True), name="demo")
