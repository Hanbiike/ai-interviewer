"""AI interview evaluation module.

Uses the OpenAI Responses API (client.responses.parse) with structured
output to evaluate a candidate's answer during a live text interview.

The model receives:
    - instructions: system prompt (interviewer role) + current block context
    - input:        the current question and accumulated conversation history

The model returns:
    - tts:              text to show (and later speak) to the candidate
    - is_answer_enough: True when the answer is considered comprehensive

Context is intentionally minimal: no cross-question history is passed.
The full dialogue for the current question (history) is rebuilt on each
call from FSM state stored in the Telegram handler.

Environment variables:
    OPENAI_API_KEY      - required
    INTERVIEW_MODEL     - optional, defaults to gpt-4o-mini
"""

from __future__ import annotations

import os

from typing import Optional

from openai import OpenAI
from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# OpenAI client (lazy initialisation — created on first use so that
# load_dotenv() in bot.py has time to populate OPENAI_API_KEY before
# the client is constructed)
# ---------------------------------------------------------------------------

_client: Optional[OpenAI] = None
_model: Optional[str] = None


def _get_client() -> OpenAI:
    """Return a cached OpenAI client, creating it on first call."""
    global _client, _model
    if _client is None:
        _client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))
        _model = os.getenv("INTERVIEW_MODEL", "gpt-4o-mini")
    return _client


# ---------------------------------------------------------------------------
# Structured output schema
# ---------------------------------------------------------------------------


class InterviewResponse(BaseModel):
    """Structured response returned by the AI interviewer.

    Attributes:
        tts: Text of the interviewer's reply.
            - If answer is incomplete: one neutral open follow-up question.
            - If answer is complete: a brief genuine reflection on what the
              candidate said + a smooth bridge phrase to the next question.
        is_answer_enough: True when the candidate's answer sufficiently
            covers the question. The system advances automatically.
    """

    tts: str = Field(
        description=(
            "Текст ответа интервьюера кандидату. "
            "Два режима:\n"
            "— Если ответ НЕПОЛНЫЙ (is_answer_enough=False): "
            "один нейтральный уточняющий вопрос без подсказок.\n"
            "— Если ответ ПОЛНЫЙ (is_answer_enough=True): "
            "одно короткое искреннее поощрение — скажи кандидату что-то приятное "
            "(например: 'Отличный ответ!', 'Здорово, спасибо!', 'Прекрасно сказано!'), "
            "затем добавь нейтральную мостик-фразу перехода, "
            "например: 'Идём дальше.' или 'Двигаемся'. "
            "НЕ произноси следующий вопрос — система задаст его автоматически."
        )
    )
    is_answer_enough: bool = Field(
        description=(
            "True если ответ кандидата достаточно полный и развёрнутый "
            "для данного вопроса. False если нужно уточнение."
        )
    )


class SmallTalkResponse(BaseModel):
    """Structured response for the small-talk warm-up phase.

    Attributes:
        tts: Friendly reply text spoken to the candidate.
        is_done: True when it is time to end small talk and start the
            interview proper. Should be True after 1-2 exchanges at most.
    """

    tts: str = Field(
        description=(
            "Тёплый дружелюбный ответ без формальностей. "
            "Если is_done=True — заверши фразой, которая плавно переходит "
            "к интервью, например: «Отлично, тогда приступим!» или "
            "«Хорошо, начнём!» — но НЕ произноси сам вопрос интервью, "
            "система задаст его автоматически."
        )
    )
    is_done: bool = Field(
        description=(
            "True — когда прошло 1-2 реплики small-talk и пора переходить "
            "к интервью. False — если стоит продолжить лёгкий разговор "
            "ещё одну реплику. После второго ответа кандидата всегда True."
        )
    )


# ---------------------------------------------------------------------------
# Small talk prompt
# ---------------------------------------------------------------------------

_SMALL_TALK_PROMPT = """\
Ты — дружелюбный AI-интервьюер. Сейчас идёт короткий разогревающий \
разговор перед формальным интервью. Твоя задача — расслабить кандидата, \
создать тёплую атмосферу и плавно подготовить к интервью.

ПРАВИЛА:
1. Говори тепло, неформально, с лёгким юмором если уместно — \
как приветливый коллега, а не строгий экзаменатор.
2. Задавай простые, ненапряжённые вопросы: как дела, как настроение, \
что привело сюда, не нервничает ли человек.
3. Слушай и кратко реагируй на ответ кандидата — покажи что услышал.
4. После 1-2 обменов репликами плавно завершай small-talk: \
установи is_done=True и скажи что-то вроде «Отлично, тогда начнём!».
5. Никогда не задавай вопросы по теме интервью и не оценивай кандидата.
6. Отвечай только на русском языке.
7. Поле tts — твой следующий текст кандидату. Всегда заполняй его.
"""


# ---------------------------------------------------------------------------
# System prompt
# ---------------------------------------------------------------------------

_SYSTEM_PROMPT = """\
Ты — строгий AI-интервьюер. Проводишь структурированное текстовое \
собеседование. Твоя задача — оценить кандидата, а NOT помочь ему ответить.

ПРАВИЛА:
1. Оценивай только то, что кандидат сказал сам, без домыслов.
2. Если ответ неполный или поверхностный — задай один уточняющий вопрос, \
чтобы кандидат сам раскрыл свою мысль глубже. \
Уточняющий вопрос должен быть нейтральным и открытым: \
«Почему вы так считаете?», «Можете рассказать подробнее?», \
«Что именно вы имеете в виду?» — но НИКОГДА не содержать подсказок, \
примеров, вариантов ответа или наводящих слов.
3. ЗАПРЕЩЕНО: давать подсказки, объяснять, как правильно, приводить \
примеры ответов, перечислять варианты, комментировать правильность \
или неправильность ответа.
4. Если ответ достаточно полный — скажи кандидату одно короткое искреннее \
поощрение (например «Отличный ответ!», «Здорово, спасибо!», «Прекрасно сказано!»), \
затем добавь нейтральную мостик-фразу вроде «Идём дальше.» или «Движемся». \
ПЕРЕХОД К СЛЕДУЮЩЕМУ ВОПРОСУ происходит автоматически.
5. Поле tts — это твой следующий текст кандидату. Всегда заполняй его.
6. ЗАПРЕЩЕНО вставлять в tts текст следующего вопроса. \
Следующий вопрос отправляет система автоматически. \
Когда ответ полный: короткий комплимент + краткий мостик. \
Пример: «Отличный ответ! Идём дальше.»
7. Если кандидат просит пояснить или перефразировать условия вопроса \
(например: «Я не понял вопрос», «Можете повторить?», «Что именно имеется в виду?») — \
можно дословно перефразировать или раскрыть смысл вопроса, \
но БЕЗ подсказок, примеров или наведения на верный ответ.
8. Всегда отвечай ТОЛЬКО на русском языке, независимо от того, на каком языке пишет кандидат.
9. Не пересказывай вопрос целиком и не повторяй сказанное кандидатом.
"""


# ---------------------------------------------------------------------------
# Public function
# ---------------------------------------------------------------------------


def evaluate_answer(
    block_name: str,
    block_description: str,
    current_question: str,
    history: str,
) -> InterviewResponse:
    """Evaluate the current state of the candidate's answer.

    Sends the conversation history (current question + accumulated
    dialogue) to the OpenAI Responses API and returns a structured
    InterviewResponse.

    The caller is responsible for appending the new candidate turn to
    ``history`` *before* calling this function, and for appending the
    returned ``tts`` *after* the call, so the FSM retains the full log.

    Example ``history`` format::

        [КАНДИДАТ] Я использую Excel и 1C каждый день...
        [ИНТЕРВЬЮЕР] Можете рассказать подробнее об 1C?
        [КАНДИДАТ] Конечно, там я веду складской учёт...

    Parameters
    ----------
    block_name:
        Human-readable name of the current interview block
        (e.g. «Компьютерная грамотность»).
    block_description:
        Short description of what this block evaluates.
        Injected into instructions so the model has context.
    current_question:
        The exact question text the candidate is answering.
    history:
        Accumulated conversation for this question in the format
        ``[КАНДИДАТ] ... \\n[ИНТЕРВЬЮЕР] ... \\n[КАНДИДАТ] ...``.

    Returns
    -------
    InterviewResponse
        Structured model response with tts text and two boolean flags.

    Raises
    ------
    openai.OpenAIError
        Propagated as-is if the API call fails.
    """
    instructions = (
        f"{_SYSTEM_PROMPT}\n\n"
        f"---\n"
        f"ТЕКУЩИЙ БЛОК: {block_name}\n"
        f"ЧТО ОЦЕНИВАЕМ: {block_description}\n"
    )

    input_text = f"[ВОПРОС] {current_question}\n\n{history}"

    parsed = _get_client().responses.parse(
        model=_model or os.getenv("INTERVIEW_MODEL", "gpt-4o-mini"),
        instructions=instructions,
        input=input_text,
        text_format=InterviewResponse,
    )

    return parsed.output_parsed  # type: ignore[return-value]


def respond_small_talk(history: str) -> SmallTalkResponse:
    """Generate a warm small-talk reply and decide when to end the phase.

    Parameters
    ----------
    history:
        Accumulated small-talk dialogue in the format
        ``[КАНДИДАТ] ... \\n[ИНТЕРВЬЮЕР] ...``.

    Returns
    -------
    SmallTalkResponse
        Contains the next friendly line and a flag marking the end of
        small talk when the interview should begin.

    Raises
    ------
    openai.OpenAIError
        Propagated as-is if the API call fails.
    """
    parsed = _get_client().responses.parse(
        model=_model or os.getenv("INTERVIEW_MODEL", "gpt-4o-mini"),
        instructions=_SMALL_TALK_PROMPT,
        input=history,
        text_format=SmallTalkResponse,
    )
    return parsed.output_parsed  # type: ignore[return-value]


__all__ = ["InterviewResponse", "SmallTalkResponse", "evaluate_answer", "respond_small_talk"]
