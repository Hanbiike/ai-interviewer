# -*- coding: utf-8 -*-
"""Voice processing utilities for the AI interview bot.

Provides async wrappers for OpenAI Speech-to-Text and Text-to-Speech.

Environment variables:
    OPENAI_API_KEY          - required
    VOICE_STT_MODEL         - STT model  (default: gpt-4o-transcribe)
    VOICE_TTS_MODEL         - TTS model  (default: gpt-4o-mini-tts)
    VOICE_TTS_VOICE         - TTS voice  (default: marin)

Public API:
    transcribe_voice(audio_bytes)    -> str | None
    synthesize_speech(text)          -> bytes          (Telegram: OGG Opus)
    stream_synthesize_speech(text)   -> AsyncGenerator  (Web: MP3 chunks)
"""

from __future__ import annotations

import asyncio
import os
from io import BytesIO
from typing import Optional

from openai import AsyncOpenAI, OpenAI
from typing import AsyncGenerator


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

VOICE_STT_MODEL: str = os.getenv("VOICE_STT_MODEL", "gpt-4o-transcribe")
VOICE_TTS_MODEL: str = os.getenv("VOICE_TTS_MODEL", "gpt-4o-mini-tts")
VOICE_TTS_VOICE: str = os.getenv("VOICE_TTS_VOICE", "marin")

_TTS_INSTRUCTIONS = (
    "Ты профессиональный интервьюер. "
    "Говори чётко, спокойно и нейтрально, без эмоций и слов-паразитов. "
    "Всегда говори только на русском языке."
)


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _get_client() -> OpenAI:
    """Return a new OpenAI client (picks up OPENAI_API_KEY from environment)."""
    return OpenAI()


# ---------------------------------------------------------------------------
# Speech-to-Text
# ---------------------------------------------------------------------------


def _transcribe_sync(audio_bytes: bytes, filename: str) -> Optional[str]:
    """Blocking STT call – always run via asyncio.to_thread."""
    client = _get_client()
    buf = BytesIO(audio_bytes)
    buf.name = filename  # SDK uses filename extension for MIME detection
    result = client.audio.transcriptions.create(
        model=VOICE_STT_MODEL,
        file=buf,  # type: ignore[arg-type]
        language="ru",
    )
    return getattr(result, "text", None)


async def transcribe_voice(audio_bytes: bytes, filename: str = "voice.ogg") -> Optional[str]:
    """Transcribe voice audio bytes to text.

    Args:
        audio_bytes: raw audio bytes (OGG, WebM, MP4, WAV, …).
        filename: original filename including extension — the OpenAI SDK uses
            the extension to determine the MIME type.  Pass the name that
            matches the actual format of *audio_bytes*.

    Returns:
        Recognised text string, or None on error.
    """
    return await asyncio.to_thread(_transcribe_sync, audio_bytes, filename)


# ---------------------------------------------------------------------------
# Text-to-Speech
# ---------------------------------------------------------------------------


def _synthesize_sync(text: str) -> bytes:
    """Blocking TTS call – always run via asyncio.to_thread."""
    client = _get_client()
    response = client.audio.speech.create(
        model=VOICE_TTS_MODEL,
        voice=VOICE_TTS_VOICE,  # type: ignore[arg-type]
        input=text,
        instructions=_TTS_INSTRUCTIONS,
        response_format="opus",  # OGG Opus – native Telegram voice format
    )
    return response.read()


async def synthesize_speech(text: str) -> bytes:
    """Convert text to OGG Opus audio bytes using OpenAI TTS.

    Args:
        text: text to synthesize.

    Returns:
        Raw OGG Opus bytes suitable for Telegram answer_voice.

    Raises:
        Exception: propagates any OpenAI API errors.
    """
    return await asyncio.to_thread(_synthesize_sync, text)


# ---------------------------------------------------------------------------
# Streaming Text-to-Speech  (web / browser)
# ---------------------------------------------------------------------------


async def stream_synthesize_speech(text: str) -> AsyncGenerator[bytes, None]:
    """Stream MP3 audio bytes from OpenAI TTS as they are generated.

    Yields 4 KiB chunks before the full audio file is ready, allowing the
    browser to begin playback while the model is still synthesising.

    Uses ``with_streaming_response`` so that the HTTP connection to OpenAI
    is kept open and chunks are forwarded immediately.

    Args:
        text: text to synthesise.

    Yields:
        Raw MP3 bytes (4096-byte chunks).
    """
    client = AsyncOpenAI()
    async with client.audio.speech.with_streaming_response.create(
        model=VOICE_TTS_MODEL,
        voice=VOICE_TTS_VOICE,  # type: ignore[arg-type]
        input=text,
        instructions=_TTS_INSTRUCTIONS,
        response_format="mp3",
    ) as response:
        async for chunk in response.iter_bytes(chunk_size=4096):
            yield chunk


__all__ = [
    "transcribe_voice",
    "synthesize_speech",
    "stream_synthesize_speech",
]