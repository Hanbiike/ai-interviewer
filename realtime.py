# -*- coding: utf-8 -*-
"""OpenAI Realtime API proxy for the AI Interview web application.

Manages a WebSocket connection between the browser and OpenAI's Realtime API.
A single ``gpt-4o-mini-realtime-preview`` model call replaces the previous
three-call pipeline (STT + evaluation + TTS).

The server acts as a proxy:
    Browser  <--WS-->  FastAPI  <--WS-->  OpenAI Realtime API

Interview state (phase, block/question indices, follow-up count) is tracked
server-side.  Two function tools — ``start_interview`` and ``advance_question``
— let the model signal state transitions.  The server handles Google Sheets
persistence and progress tracking.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import os
from datetime import datetime, timezone
from typing import Any, Callable, Coroutine, Optional

import websockets

from config import (
    MAX_FOLLOW_UPS,
    REALTIME_MODEL,
    REALTIME_VOICE,
    VAD_PREFIX_PADDING_MS,
    VAD_SILENCE_DURATION_MS,
    VAD_THRESHOLD,
)
from db import Database
from questions import INTERVIEW_BLOCKS, TOTAL_BLOCKS, TOTAL_QUESTIONS
from sessions import Session, create_session, get_session, update_session

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# System prompts
# ---------------------------------------------------------------------------

_SYSTEM_PROMPT = """\
Ты — профессиональный AI-интервьюер. Проводишь структурированное голосовое \
собеседование на русском языке.

ФАЗЫ ИНТЕРВЬЮ:
1. SMALL TALK (текущая фаза при старте) — дружелюбный разогрев.
   - Поприветствуй кандидата, спроси как дела, создай лёгкую атмосферу.
   - После 1-2 обменов репликами вызови функцию start_interview().
2. INTERVIEW — формальное интервью по блокам.
   - Задавай вопросы, которые тебе передаёт система через функции.
   - Тип вопроса (soft / technical) система указывает в ответе функции.
   - После каждого ответа кандидата СРАЗУ вызывай advance_question() — \
     система сама решит, переходить к следующему вопросу или нет.

КРИТЕРИИ is_answer_enough ПО ТИПУ ВОПРОСА:

▸ SOFT-вопросы (Введение, Мотивация, Готовность к программе):
  is_answer_enough = true, когда кандидат дал развёрнутый, содержательный \
  ответ достаточной длины. Правильных/неправильных ответов нет — важна \
  полнота и обдуманность.
  is_answer_enough = false, если ответ слишком короткий или поверхностный — \
  задай один нейтральный уточняющий вопрос, чтобы кандидат раскрылся глубже.

▸ TECHNICAL-вопросы (Логика, MIT/Google, Математика):
  is_answer_enough = true, когда кандидат дал правильный или близкий \
  к правильному ответ, ИЛИ когда ты понимаешь, что кандидат не сможет \
  ответить (несколько попыток не привели к результату, кандидат \
  прямо говорит что не знает, явно зашёл в тупик).
  is_answer_enough = false, если кандидат рассуждает в правильном \
  направлении, но ещё не пришёл к ответу — задай наводящий вопрос \
  без прямой подсказки.

ПРАВИЛА:
— Вызывай advance_question() ПОСЛЕ КАЖДОГО ответа кандидата, без исключений.
— НЕ задавай уточняющий вопрос самостоятельно — дождись ответа функции.
— Если функция вернула статус "follow_up" — произнеси уточняющий вопрос из поля "instruction".
— Если функция вернула статус "next_question" или "interview_complete" — \
  произнеси короткую переходную фразу/комплимент, затем задай вопрос из "current_question" \
  (или заверши интервью).
— Говори ТОЛЬКО на русском языке.
— Говори чётко, спокойно, без слов-паразитов.
— ЗАПРЕЩЕНО: давать прямые подсказки, называть правильный ответ, \
  приводить конкретные примеры как надо ответить.
— Когда кандидат просит перефразировать вопрос — перефразируй без подсказок.
— НЕ произноси текст следующего вопроса сам — система подаст его через функцию.
"""

# ---------------------------------------------------------------------------
# Tool definitions
# ---------------------------------------------------------------------------

_TOOLS = [
    {
        "type": "function",
        "name": "start_interview",
        "description": (
            "Вызови эту функцию, когда small-talk завершён (после 1-2 реплик) "
            "и пора переходить к формальному интервью. "
            "Функция вернёт структуру интервью и первый вопрос."
        ),
        "parameters": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "type": "function",
        "name": "advance_question",
        "description": (
            "Вызывай ПОСЛЕ КАЖДОГО ответа кандидата, без исключений. "
            "Система сама решит, задать уточняющий вопрос или перейти к следующему. "
            "Функция вернёт инструкцию со статусом: что делать дальше."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "is_answer_enough": {
                    "type": "boolean",
                    "description": (
                        "Для SOFT-вопросов: true если ответ достаточно развёрнутый и содержательный. "
                        "Для TECHNICAL-вопросов: true если ответ правильный или близкий к правильному, "
                        "ИЛИ если кандидат явно не может ответить (несколько попыток, говорит «не знаю», "
                        "зашёл в тупик). false только если кандидат рассуждает верно, "
                        "но ещё не завершил ответ."
                    ),
                },
            },
            "required": ["is_answer_enough"],
        },
    },
]

# ---------------------------------------------------------------------------
# OpenAI Realtime API URL
# ---------------------------------------------------------------------------

_REALTIME_URL = "wss://api.openai.com/v1/realtime"


# ---------------------------------------------------------------------------
# RealtimeSession
# ---------------------------------------------------------------------------


class RealtimeSession:
    """Manages a single interview over the OpenAI Realtime API.

    Lifecycle:
        session = RealtimeSession(email, db, on_browser_event)
        await session.connect()
        # ... forward audio from browser via session.send_audio(data)
        # ... browser events dispatched via on_browser_event callback
        await session.close()
    """

    def __init__(
        self,
        email: str,
        db: Optional[Database],
        on_browser_event: Callable[[dict], Coroutine[Any, Any, None]],
    ) -> None:
        self.email = email
        self._db = db
        self._on_browser = on_browser_event

        # Interview state
        self.session: Optional[Session] = None
        self.phase: str = "small_talk"  # small_talk | interview
        self.block_idx: int = 0
        self.question_idx: int = 0
        self.follow_up_count: int = 0
        self.history: str = ""  # dialogue for current question

        # OpenAI WS
        self._ws: Optional[websockets.WebSocketClientProtocol] = None
        self._listen_task: Optional[asyncio.Task] = None
        self._closed = False

        # Track pending function call arguments
        self._pending_fn_name: Optional[str] = None
        self._pending_fn_args: str = ""
        self._pending_fn_call_id: Optional[str] = None

    # ------------------------------------------------------------------
    # Connect / close
    # ------------------------------------------------------------------

    async def connect(self) -> None:
        """Create DB session and connect to OpenAI Realtime API."""
        # 1. Create DB session
        self.session = await create_session(self.email)

        # 2. Connect to OpenAI
        api_key = os.getenv("OPENAI_API_KEY", "")
        url = f"{_REALTIME_URL}?model={REALTIME_MODEL}"
        headers = {
            "Authorization": f"Bearer {api_key}",
            "OpenAI-Beta": "realtime=v1",
        }
        self._ws = await websockets.connect(url, additional_headers=headers)
        logger.info("Connected to OpenAI Realtime API (model=%s)", REALTIME_MODEL)

        # 3. Start listener
        self._listen_task = asyncio.create_task(self._listen_loop())

        # 4. Wait a moment for session.created, then configure
        await asyncio.sleep(0.3)
        await self._configure_session()

        # 5. Notify browser
        await self._on_browser({
            "type": "session_started",
            "session_id": self.session.id,
            "total_blocks": TOTAL_BLOCKS,
            "questions_per_block": [len(b["questions"]) for b in INTERVIEW_BLOCKS],
        })

        # 6. Trigger initial greeting
        await self._send_openai({
            "type": "response.create",
            "response": {
                "instructions": (
                    "Поприветствуй кандидата. Представься как AI-интервьюер. "
                    "Спроси как у него дела, создай лёгкую атмосферу. "
                    "Говори на русском."
                ),
            },
        })

    async def close(self) -> None:
        """Tear down the Realtime connection."""
        if self._closed:
            return
        self._closed = True
        if self._listen_task:
            self._listen_task.cancel()
            try:
                await self._listen_task
            except (asyncio.CancelledError, Exception):
                pass
        if self._ws:
            await self._ws.close()
            self._ws = None

    # ------------------------------------------------------------------
    # Send audio from browser to OpenAI
    # ------------------------------------------------------------------

    async def send_audio(self, pcm16_bytes: bytes) -> None:
        """Forward raw PCM16 24kHz audio from the browser to OpenAI."""
        if self._ws is None or self._closed:
            return
        encoded = base64.b64encode(pcm16_bytes).decode("ascii")
        await self._send_openai({
            "type": "input_audio_buffer.append",
            "audio": encoded,
        })

    # ------------------------------------------------------------------
    # Configure OpenAI session
    # ------------------------------------------------------------------

    async def _configure_session(self) -> None:
        """Send session.update to configure model, voice, VAD, tools."""
        await self._send_openai({
            "type": "session.update",
            "session": {
                "modalities": ["text", "audio"],
                "instructions": _SYSTEM_PROMPT,
                "voice": REALTIME_VOICE,
                "input_audio_format": "pcm16",
                "output_audio_format": "pcm16",
                "input_audio_transcription": {
                    "model": "gpt-4o-mini-transcribe",
                },
                "turn_detection": {
                    "type": "server_vad",
                    "threshold": VAD_THRESHOLD,
                    "prefix_padding_ms": VAD_PREFIX_PADDING_MS,
                    "silence_duration_ms": VAD_SILENCE_DURATION_MS,
                },
                "tools": _TOOLS,
                "tool_choice": "auto",
            },
        })

    # ------------------------------------------------------------------
    # Internal: send to OpenAI
    # ------------------------------------------------------------------

    async def _send_openai(self, event: dict) -> None:
        if self._ws is None or self._closed:
            return
        try:
            await self._ws.send(json.dumps(event))
        except Exception as exc:
            logger.error("Error sending to OpenAI: %s", exc)

    # ------------------------------------------------------------------
    # Listen loop — process events from OpenAI
    # ------------------------------------------------------------------

    async def _listen_loop(self) -> None:
        """Continuously read events from the OpenAI Realtime WebSocket."""
        assert self._ws is not None
        try:
            async for raw in self._ws:
                if self._closed:
                    break
                try:
                    event = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                await self._handle_event(event)
        except websockets.ConnectionClosed:
            logger.info("OpenAI Realtime connection closed")
        except asyncio.CancelledError:
            return
        except Exception as exc:
            logger.exception("Realtime listen loop error: %s", exc)
            await self._on_browser({"type": "error", "message": str(exc)})

    # ------------------------------------------------------------------
    # Event dispatcher
    # ------------------------------------------------------------------

    async def _handle_event(self, event: dict) -> None:
        etype = event.get("type", "")

        if etype == "response.audio.delta":
            # Forward audio chunk to browser
            await self._on_browser({
                "type": "audio",
                "data": event.get("delta", ""),
            })

        elif etype == "response.audio.done":
            await self._on_browser({"type": "audio_done"})

        elif etype == "input_audio_buffer.speech_started":
            await self._on_browser({"type": "speech_started"})

        elif etype == "input_audio_buffer.speech_stopped":
            await self._on_browser({"type": "speech_stopped"})

        elif etype == "conversation.item.input_audio_transcription.completed":
            # User's speech transcribed — append to history
            transcript = event.get("transcript", "")
            if transcript.strip():
                self.history += f"[КАНДИДАТ] {transcript.strip()}\n"
                logger.debug("[КАНДИДАТ] %s", transcript.strip())

        elif etype == "response.audio_transcript.delta":
            # Model's speech text (for logging/history)
            pass  # we'll capture the full transcript at .done

        elif etype == "response.audio_transcript.done":
            transcript = event.get("transcript", "")
            if transcript.strip():
                self.history += f"[ИНТЕРВЬЮЕР] {transcript.strip()}\n"
                logger.debug("[ИНТЕРВЬЮЕР] %s", transcript.strip())

        elif etype == "response.function_call_arguments.delta":
            self._pending_fn_args += event.get("delta", "")

        elif etype == "response.function_call_arguments.done":
            call_id = event.get("call_id", "")
            name = event.get("name", self._pending_fn_name or "")
            args_str = event.get("arguments", self._pending_fn_args)
            try:
                args = json.loads(args_str) if args_str else {}
            except json.JSONDecodeError:
                args = {}
            self._pending_fn_name = None
            self._pending_fn_args = ""
            await self._handle_function_call(name, args, call_id)

        elif etype == "response.output_item.added":
            item = event.get("item", {})
            if item.get("type") == "function_call":
                self._pending_fn_name = item.get("name")
                self._pending_fn_args = ""
                self._pending_fn_call_id = item.get("call_id")

        elif etype == "error":
            err = event.get("error", {})
            msg = err.get("message", "Unknown Realtime API error")
            logger.error("OpenAI Realtime error: %s", msg)
            await self._on_browser({"type": "error", "message": msg})

        elif etype == "session.created":
            logger.debug("Realtime session created: %s", event.get("session", {}).get("id"))

        elif etype == "session.updated":
            logger.debug("Realtime session updated")

    # ------------------------------------------------------------------
    # Function call handlers
    # ------------------------------------------------------------------

    async def _handle_function_call(
        self, name: str, args: dict, call_id: str
    ) -> None:
        """Process a function call from the model."""
        logger.info("Function call: %s(%s)", name, args)

        if name == "start_interview":
            result = await self._fn_start_interview()
        elif name == "advance_question":
            result = await self._fn_advance_question(args)
        else:
            result = {"error": f"Unknown function: {name}"}

        # Submit function output back to OpenAI
        await self._send_openai({
            "type": "conversation.item.create",
            "item": {
                "type": "function_call_output",
                "call_id": call_id,
                "output": json.dumps(result, ensure_ascii=False),
            },
        })

        # Trigger model to respond based on function output
        await self._send_openai({
            "type": "response.create",
        })

    async def _fn_start_interview(self) -> dict:
        """Handle start_interview function call."""
        self.phase = "interview"
        self.block_idx = 0
        self.question_idx = 0
        self.follow_up_count = 0
        self.history = ""

        # Update DB session
        if self.session:
            self.session.phase = "interview"
            self.session.block_idx = 0
            self.session.question_idx = 0
            self.session.history = ""
            self.session.follow_up_count = 0
            await update_session(self.session)

        block = INTERVIEW_BLOCKS[0]
        first_q = block["questions"][0]
        block_q_count = len(block["questions"])

        # Notify browser
        await self._on_browser({
            "type": "state_update",
            "phase": "interview",
            "block_idx": 0,
            "question_idx": 0,
            "current_question": first_q,
        })

        return {
            "status": "interview_started",
            "total_blocks": TOTAL_BLOCKS,
            "total_questions": TOTAL_QUESTIONS,
            "current_block": f"Блок 1 из {TOTAL_BLOCKS}: {block['name']}",
            "current_question": f"Вопрос 1 из {block_q_count}. {first_q}",
            "question_type": block["question_type"],
            "instruction": (
                "Скажи кандидату что интервью начинается. "
                f"Интервью состоит из {TOTAL_BLOCKS} блоков, "
                f"всего {TOTAL_QUESTIONS} вопросов. "
                "Объяви текущий блок и задай вопрос."
            ),
        }

    async def _fn_advance_question(self, args: dict) -> dict:
        """Handle advance_question function call."""
        is_answer_enough: bool = args.get("is_answer_enough", True)

        # Follow-up gate: server decides whether to advance or ask a follow-up
        if not is_answer_enough and self.follow_up_count < MAX_FOLLOW_UPS:
            self.follow_up_count += 1
            block = INTERVIEW_BLOCKS[self.block_idx]
            q_type = block["question_type"]
            if q_type == "soft":
                instruction = (
                    "Ответ слишком краткий или поверхностный. "
                    "Задай один нейтральный уточняющий вопрос, чтобы кандидат раскрылся глубже. "
                    "НЕ задавай новый вопрос из списка."
                )
            else:
                instruction = (
                    "Кандидат рассуждает в правильном направлении, но ещё не пришёл к ответу. "
                    "Задай один наводящий вопрос без прямой подсказки. "
                    "НЕ задавай новый вопрос из списка."
                )
            return {"status": "follow_up", "instruction": instruction}

        # Save current question dialogue to Google Sheets
        if self._db and self.session:
            block = INTERVIEW_BLOCKS[self.block_idx]
            current_question = block["questions"][self.question_idx]
            uid_int = int(
                hashlib.md5(self.email.encode()).hexdigest()[:8], 16
            ) % (2**31)
            answered_label = "✓" if is_answer_enough else "✗"
            try:
                user_id = await self._db.ensure_user(
                    telegram_id=uid_int, name=self.email
                )
                await self._db.save_interview_answer(
                    user_id=user_id,
                    block_name=block["name"],
                    question=current_question,
                    dialogue=f"[{answered_label}] {self.history}".strip(),
                )
            except Exception:
                logger.exception("Failed to save to Google Sheets")

        # Advance indices
        q_idx = self.question_idx + 1
        b_idx = self.block_idx
        new_block = False

        if q_idx >= len(INTERVIEW_BLOCKS[b_idx]["questions"]):
            b_idx += 1
            q_idx = 0
            new_block = True

        # Reset history for new question
        self.history = ""
        self.follow_up_count = 0

        if b_idx >= TOTAL_BLOCKS:
            # Interview complete
            self.phase = "done"
            if self.session:
                self.session.completed_at = datetime.now(timezone.utc).isoformat()
                self.session.history = ""
                self.session.follow_up_count = 0
                await update_session(self.session)

            await self._on_browser({"type": "done"})

            return {
                "status": "interview_complete",
                "instruction": (
                    "Интервью завершено! Поблагодари кандидата за ответы. "
                    "Скажи что результаты сохранены и с ним свяжутся."
                ),
            }

        # Update state
        self.block_idx = b_idx
        self.question_idx = q_idx

        if self.session:
            self.session.block_idx = b_idx
            self.session.question_idx = q_idx
            self.session.history = ""
            self.session.follow_up_count = 0
            await update_session(self.session)

        next_block = INTERVIEW_BLOCKS[b_idx]
        next_q = next_block["questions"][q_idx]
        next_q_count = len(next_block["questions"])

        # Notify browser
        await self._on_browser({
            "type": "state_update",
            "phase": "interview",
            "block_idx": b_idx,
            "question_idx": q_idx,
            "current_question": next_q,
        })

        result: dict[str, Any] = {
            "status": "next_question",
            "current_question": f"Вопрос {q_idx + 1} из {next_q_count}. {next_q}",
            "question_type": next_block["question_type"],
        }

        if new_block:
            prev_block_name = INTERVIEW_BLOCKS[b_idx - 1]["name"]
            result["block_transition"] = (
                f"Блок «{prev_block_name}» завершён. "
                f"Переходим к блоку {b_idx + 1} из {TOTAL_BLOCKS}: "
                f"«{next_block['name']}»."
            )
            result["instruction"] = (
                "Объяви переход к новому блоку, затем задай вопрос."
            )
        else:
            result["instruction"] = "Задай следующий вопрос."

        return result


__all__ = ["RealtimeSession"]
