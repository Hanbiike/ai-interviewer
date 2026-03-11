# -*- coding: utf-8 -*-
"""FastAPI web application for the AI Interview bot.

Architecture
------------
The interview runs entirely in the browser over a WebSocket connection
that proxies audio to/from the OpenAI Realtime API.  A single
``gpt-4o-mini-realtime-preview`` model call handles STT + reasoning + TTS.

Endpoints
---------
GET  /                       -> SPA (static/index.html)
WS   /ws/interview           -> Realtime API proxy (PCM16 audio + JSON control)
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv

load_dotenv()

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from db import Database
from realtime import RealtimeSession
from sessions import ensure_schema

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# App instance
# ---------------------------------------------------------------------------

app = FastAPI(title="AI Interview", docs_url=None, redoc_url=None)

STATIC_DIR = Path(__file__).parent / "static"
STATIC_DIR.mkdir(exist_ok=True)

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

# ---------------------------------------------------------------------------
# Global state
# ---------------------------------------------------------------------------

_db: Optional[Database] = None

# ---------------------------------------------------------------------------
# Lifecycle
# ---------------------------------------------------------------------------


@app.on_event("startup")
async def _startup() -> None:
    global _db

    if os.getenv("DEBUG", "").lower() in ("1", "true", "yes"):
        logging.getLogger().setLevel(logging.WARNING)
        logging.getLogger("app").setLevel(logging.DEBUG)
        logging.getLogger("realtime").setLevel(logging.DEBUG)
        for _noisy in ("uvicorn", "fastapi", "httpcore", "httpx", "urllib3", "openai"):
            logging.getLogger(_noisy).setLevel(logging.WARNING)
        logging.debug("[DEBUG] Debug mode enabled")
    try:
        _db = Database.from_env()
        await _db.connect()
        await _db.ensure_schema()
    except Exception as exc:
        logger.warning("Google Sheets unavailable: %s — results won't be saved", exc)
        _db = None
    await ensure_schema()
    logger.info("AI Interview server started (Realtime API mode)")


@app.on_event("shutdown")
async def _shutdown() -> None:
    if _db:
        await _db.close()


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


# ---------------------------------------------------------------------------
# WebSocket: Realtime interview
# ---------------------------------------------------------------------------


@app.websocket("/ws/interview")
async def ws_interview(ws: WebSocket) -> None:
    """Bidirectional audio proxy between browser and OpenAI Realtime API.

    Protocol:
        Browser -> Server:
            - JSON text frame: {"type": "start", "email": "..."}
            - Binary frames: raw PCM16 24 kHz audio from microphone
        Server -> Browser:
            - JSON text frames with event types:
              session_started, audio, audio_done, speech_started,
              speech_stopped, state_update, done, error
    """
    await ws.accept()

    session: Optional[RealtimeSession] = None

    async def send_to_browser(event: dict) -> None:
        """Callback: forward an event dict to the browser WebSocket."""
        try:
            await ws.send_text(json.dumps(event, ensure_ascii=False))
        except Exception:
            pass  # browser may have disconnected

    try:
        while True:
            message = await ws.receive()

            if message.get("type") == "websocket.disconnect":
                break

            # --- Text frame (JSON control messages) -----------------------
            if "text" in message:
                try:
                    data = json.loads(message["text"])
                except json.JSONDecodeError:
                    await send_to_browser({"type": "error", "message": "invalid JSON"})
                    continue

                msg_type = data.get("type", "")

                if msg_type == "start":
                    email = (data.get("email") or "").strip().lower()
                    if not email:
                        await send_to_browser(
                            {"type": "error", "message": "email is required"}
                        )
                        continue

                    # Close any previous session
                    if session:
                        await session.close()

                    session = RealtimeSession(
                        email=email,
                        db=_db,
                        on_browser_event=send_to_browser,
                    )
                    try:
                        await session.connect()
                    except Exception as exc:
                        logger.exception("Failed to connect to Realtime API")
                        await send_to_browser(
                            {"type": "error", "message": f"Realtime API connection failed: {exc}"}
                        )
                        session = None

            # --- Binary frame (PCM16 audio from microphone) ---------------
            elif "bytes" in message and message["bytes"]:
                if session:
                    await session.send_audio(message["bytes"])

    except WebSocketDisconnect:
        logger.info("Browser WebSocket disconnected")
    except Exception as exc:
        logger.exception("WebSocket error: %s", exc)
    finally:
        if session:
            await session.close()
