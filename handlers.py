"""Aiogram handlers for the AI voice interview bot.

Commands:
    /start      - greet the user and show a start button
    /interview  - begin or resume the interview

Interview flow:
    1. /interview -> synthesizes and sends the first question as a voice message.
    2. Candidate replies with a voice message.
    3. Voice is transcribed via OpenAI STT (gpt-4o-transcribe).
    4. evaluate_answer() is called with accumulated history.
    5. If is_answer_enough=False  -> model sends a follow-up voice question.
    6. If is_answer_enough=True   -> answer saved, next question sent.
    7. After last question of last block -> interview complete.

Context model:
    Each question owns an independent dialogue stored in FSM state
    (MemoryStorage). On question transition the history string is
    cleared. The OpenAI call never receives history from a previous
    question.
"""

from __future__ import annotations

import asyncio
import logging
from io import BytesIO

from aiogram import Bot, Router, F
from aiogram.filters import Command
from aiogram.types import (
    BufferedInputFile,
    Message,
    ReplyKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardRemove,
)
from aiogram.fsm.state import StatesGroup, State
from aiogram.fsm.context import FSMContext

from db import Database
from interview import evaluate_answer
from questions import INTERVIEW_BLOCKS, TOTAL_BLOCKS, QUESTIONS_PER_BLOCK, TOTAL_QUESTIONS
from voice import synthesize_speech, transcribe_voice

logger = logging.getLogger(__name__)

MAX_FOLLOW_UPS = 5  # maximum clarifying questions per answer before forced advance


router = Router()


# ---------------------------------------------------------------------------
# Helper: TTS reply
# ---------------------------------------------------------------------------


async def send_voice_reply(
    message: Message,
    text: str,
    **kwargs,
) -> None:
    """Synthesize *text* and send it as a voice message in the same chat.

    Parameters
    ----------
    message:
        Incoming Telegram message used for chat context.
    text:
        Text to convert to speech.
    **kwargs:
        Extra keyword arguments forwarded to ``message.answer_voice``
        (e.g. ``reply_markup``).
    """
    audio_bytes = await synthesize_speech(text)
    await message.answer_voice(
        voice=BufferedInputFile(audio_bytes, filename="speech.ogg"),
        **kwargs,
    )


# ---------------------------------------------------------------------------
# Keyboards
# ---------------------------------------------------------------------------

MAIN_KB = ReplyKeyboardMarkup(
    keyboard=[[KeyboardButton(text="▶️ Начать интервью")]],
    resize_keyboard=True,
)

CANCEL_KB = ReplyKeyboardMarkup(
    keyboard=[[KeyboardButton(text="❌ Завершить интервью")]],
    resize_keyboard=True,
)


# ---------------------------------------------------------------------------
# FSM states
# ---------------------------------------------------------------------------


class InterviewStates(StatesGroup):
    """Single active state: candidate is in an ongoing interview session."""

    in_progress = State()



# ---------------------------------------------------------------------------
# Helper: build and send the next question
# ---------------------------------------------------------------------------


async def _send_question(
    message: Message,
    block_idx: int,
    question_idx: int,
    announce_block: bool = False,
) -> None:
    """Synthesize and send the next interview question as a voice message.

    Parameters
    ----------
    message:
        Current Telegram message (used to reply into the same chat).
    block_idx:
        Zero-based index of the current block in INTERVIEW_BLOCKS.
    question_idx:
        Zero-based index of the current question within the block.
    announce_block:
        If True, announces the new block name before the question.
    """
    block = INTERVIEW_BLOCKS[block_idx]
    question = block["questions"][question_idx]
    total_q = question_idx + 1
    block_q_count = len(block["questions"])

    if announce_block:
        await send_voice_reply(
            message,
            f"Блок {block_idx + 1} из {TOTAL_BLOCKS}: {block['name']}.",
        )
        await asyncio.sleep(0.5)

    logger.debug(
        "[ИНТЕРВЬЮЕР] %s",
        f"Вопрос {total_q} из {block_q_count}. {question}",
    )
    await send_voice_reply(
        message,
        f"Вопрос {total_q} из {block_q_count}. {question}",
        reply_markup=CANCEL_KB,
    )


# ---------------------------------------------------------------------------
# /start
# ---------------------------------------------------------------------------


@router.message(Command("start"))
async def cmd_start(message: Message, db: Database) -> None:
    """Register the user and show the start screen."""
    user = message.from_user
    assert user is not None
    name = (user.full_name or user.username or str(user.id)).strip()
    await db.ensure_user(telegram_id=user.id, name=name)

    await message.answer(
        "Привет! Я AI-интервьюер. 🎙\n\n"
        f"Интервью состоит из *{TOTAL_BLOCKS} блоков*, всего *{TOTAL_QUESTIONS} вопросов*.\n\n"
        "Я буду задавать вопросы голосом. Отвечайте голосовыми сообщениями — "
        "если нужно уточнение, я задам дополнительный вопрос.\n\n"
        "Нажмите кнопку ниже, чтобы начать.",
        parse_mode="Markdown",
        reply_markup=MAIN_KB,
    )


# ---------------------------------------------------------------------------
# /interview  +  «▶️ Начать интервью» button
# ---------------------------------------------------------------------------


@router.message(Command("interview"))
@router.message(F.text == "▶️ Начать интервью")
async def cmd_interview(
    message: Message, db: Database, state: FSMContext
) -> None:
    """Start (or restart) the interview from block 0, question 0."""
    user = message.from_user
    assert user is not None
    name = (user.full_name or user.username or str(user.id)).strip()
    user_id = await db.ensure_user(telegram_id=user.id, name=name)

    await state.set_state(InterviewStates.in_progress)
    await state.set_data({
        "block_idx": 0,
        "question_idx": 0,
        "history": "",
        "user_id": user_id,
        "follow_up_count": 0,
    })

    await message.answer("Отлично! Начинаем. 🚀", reply_markup=ReplyKeyboardRemove())
    await asyncio.sleep(0.5)
    await _send_question(message, 0, 0, announce_block=True)


# ---------------------------------------------------------------------------
# Cancel — works from any state
# ---------------------------------------------------------------------------


@router.message(F.text == "❌ Завершить интервью")
async def cmd_cancel(message: Message, state: FSMContext) -> None:
    """Abort the current interview session."""
    await state.clear()
    await message.answer(
        "Интервью прервано. Чтобы начать заново, нажмите кнопку.",
        reply_markup=MAIN_KB,
    )


# ---------------------------------------------------------------------------
# Main text handler — receives candidate answers
# ---------------------------------------------------------------------------


@router.message(InterviewStates.in_progress, F.voice)
async def handle_voice_answer(
    message: Message,
    state: FSMContext,
    db: Database,
    bot: Bot,
) -> None:
    """Process a candidate's voice message within an active interview.

    Downloads the OGG voice file from Telegram, transcribes it via OpenAI
    STT, then evaluates the answer with the same logic used in text mode.
    """
    voice = message.voice
    assert voice is not None

    # --- Download and transcribe ---
    file_info = await bot.get_file(voice.file_id)
    buf = BytesIO()
    await bot.download_file(file_info.file_path, buf)  # type: ignore[arg-type]
    audio_bytes = buf.getvalue()

    candidate_text = await transcribe_voice(audio_bytes)
    if not candidate_text or not candidate_text.strip():
        await send_voice_reply(
            message,
            "Не удалось распознать речь. Пожалуйста, повторите ваш ответ.",
            reply_markup=CANCEL_KB,
        )
        return

    candidate_text = candidate_text.strip()
    logger.debug("[КАНДИДАТ] %s", candidate_text)

    data = await state.get_data()
    block_idx: int = data["block_idx"]
    question_idx: int = data["question_idx"]
    history: str = data.get("history", "")
    user_id: int = data["user_id"]
    follow_up_count: int = data.get("follow_up_count", 0)

    block = INTERVIEW_BLOCKS[block_idx]
    current_question: str = block["questions"][question_idx]

    # --- Append candidate turn to history ---
    candidate_line = f"[КАНДИДАТ] {candidate_text}"
    history = f"{history}\n{candidate_line}" if history else candidate_line

    # --- Call AI evaluator (blocking SDK call run in thread pool) ---
    try:
        result = await asyncio.to_thread(
            evaluate_answer,
            block["name"],
            block["description"],
            current_question,
            history,
        )
    except Exception as exc:
        logger.exception("evaluate_answer failed: %s", exc)
        await send_voice_reply(
            message,
            "Произошла ошибка при обращении к AI. Пожалуйста, попробуйте ещё раз.",
            reply_markup=CANCEL_KB,
        )
        await state.update_data(history=history)
        return

    # --- Append interviewer turn to history ---
    interviewer_line = f"[ИНТЕРВЬЮЕР] {result.tts}"
    history = f"{history}\n{interviewer_line}"
    logger.debug("[ИНТЕРВЬЮЕР] %s", result.tts)

    # Force advance if follow-up limit reached
    force_advance = (
        not result.is_answer_enough
        and follow_up_count >= MAX_FOLLOW_UPS
    )

    if result.is_answer_enough or force_advance:
        # ----------------------------------------------------------------
        # Save completed question to DB, advance to next question/block
        # ----------------------------------------------------------------
        await db.save_interview_answer(
            user_id=user_id,
            block_name=block["name"],
            question=current_question,
            dialogue=history,
        )

        if force_advance:
            await send_voice_reply(message, "Переходим к следующему вопросу.")
        else:
            await send_voice_reply(message, result.tts)

        # Advance indices
        question_idx += 1
        new_block = False
        if question_idx >= len(INTERVIEW_BLOCKS[block_idx]["questions"]):
            block_idx += 1
            question_idx = 0
            new_block = True

        if block_idx >= TOTAL_BLOCKS:
            # ---- All blocks complete ----
            await state.clear()
            await send_voice_reply(
                message,
                "Интервью завершено! Спасибо за ваши ответы. "
                "Результаты сохранены. Мы свяжемся с вами.",
                reply_markup=MAIN_KB,
            )
            return

        # ---- Continue to next question ----
        await state.set_data({
            "block_idx": block_idx,
            "question_idx": question_idx,
            "history": "",
            "user_id": user_id,
            "follow_up_count": 0,
        })
        await asyncio.sleep(0.3)
        await _send_question(message, block_idx, question_idx, announce_block=new_block)

    else:
        # ----------------------------------------------------------------
        # Continue current question dialogue
        # ----------------------------------------------------------------
        await state.update_data(history=history, follow_up_count=follow_up_count + 1)
        await send_voice_reply(message, result.tts, reply_markup=CANCEL_KB)


# ---------------------------------------------------------------------------
# Fallback: non-voice messages during interview
# ---------------------------------------------------------------------------


@router.message(InterviewStates.in_progress)
async def handle_non_voice(message: Message) -> None:
    """Remind the candidate to use voice messages."""
    await send_voice_reply(
        message,
        "Пожалуйста, отвечайте голосовым сообщением.",
        reply_markup=CANCEL_KB,
    )


__all__ = ["router"]
