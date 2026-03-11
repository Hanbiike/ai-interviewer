# -*- coding: utf-8 -*-
"""Central configuration for the AI Interview application.

All values can be overridden via environment variables or a .env file.
"""

from __future__ import annotations

import os

# ---------------------------------------------------------------------------
# OpenAI models
# ---------------------------------------------------------------------------

INTERVIEW_MODEL: str = os.getenv("INTERVIEW_MODEL", "gpt-4o-mini")
VOICE_STT_MODEL: str = os.getenv("VOICE_STT_MODEL", "gpt-4o-transcribe")
VOICE_TTS_MODEL: str = os.getenv("VOICE_TTS_MODEL", "gpt-4o-mini-tts")
VOICE_TTS_VOICE: str = os.getenv("VOICE_TTS_VOICE", "marin")

# ---------------------------------------------------------------------------
# OpenAI Realtime API  (web interview via WebSocket)
# ---------------------------------------------------------------------------

REALTIME_MODEL: str = os.getenv("REALTIME_MODEL", "gpt-realtime-mini")
REALTIME_VOICE: str = os.getenv("REALTIME_VOICE", VOICE_TTS_VOICE)

# ---------------------------------------------------------------------------
# Automatic Turn Detection  (browser-side VAD)
#
# These values are served to the browser via GET /api/config/vad so that
# the same .env controls both server and client behaviour.
# ---------------------------------------------------------------------------

# RMS amplitude threshold (0..1). Levels above this are treated as speech.
# Lower values increase sensitivity but risk false triggers from background
# noise. Typical microphone noise floor sits around 0.005-0.01.
VAD_THRESHOLD: float = float(os.getenv("VAD_THRESHOLD", "0.012"))

# Milliseconds of audio to prepend before the detected speech onset.
# Prevents clipping the very first syllable.
VAD_PREFIX_PADDING_MS: int = int(os.getenv("VAD_PREFIX_PADDING_MS", "400"))

# Milliseconds of continuous silence required to consider the turn complete.
# 2 seconds is a good balance: allows short pauses while the candidate
# thinks, but does not make them wait too long.
VAD_SILENCE_DURATION_MS: int = int(
    os.getenv("VAD_SILENCE_DURATION_MS", "2000")
)

# Minimum duration (ms) of speech before a turn can end. Prevents very
# short noise bursts from being submitted as an answer.
VAD_MIN_SPEECH_MS: int = int(os.getenv("VAD_MIN_SPEECH_MS", "600"))

# Number of consecutive above-threshold frames required to trigger
# speech onset. Acts as a debounce so that a single loud frame
# (door slam / click) does not start recording.
VAD_ONSET_FRAMES: int = int(os.getenv("VAD_ONSET_FRAMES", "4"))

# ---------------------------------------------------------------------------
# Sessions
# ---------------------------------------------------------------------------

SESSIONS_DB_PATH: str = os.getenv("SESSIONS_DB_PATH", "sessions.db")

# Seconds a one-time TTS audio token stays valid in the in-memory cache.
AUDIO_TOKEN_TTL: int = int(os.getenv("AUDIO_TOKEN_TTL", "120"))

# ---------------------------------------------------------------------------
# Interview logic
# ---------------------------------------------------------------------------

MAX_FOLLOW_UPS: int = int(os.getenv("MAX_FOLLOW_UPS", "2"))

__all__ = [
    "INTERVIEW_MODEL",
    "VOICE_STT_MODEL",
    "VOICE_TTS_MODEL",
    "VOICE_TTS_VOICE",
    "REALTIME_MODEL",
    "REALTIME_VOICE",
    "VAD_THRESHOLD",
    "VAD_PREFIX_PADDING_MS",
    "VAD_SILENCE_DURATION_MS",
    "VAD_MIN_SPEECH_MS",
    "VAD_ONSET_FRAMES",
    "SESSIONS_DB_PATH",
    "AUDIO_TOKEN_TTL",
    "MAX_FOLLOW_UPS",
]
