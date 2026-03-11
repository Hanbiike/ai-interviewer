"""Interview question blocks for the AI interview bot.

Grант Data Engineering — голосовое интервью (~15 минут).
6 блоков с разным количеством вопросов (всего 15).

Each block has:
    name        - short display name shown to the candidate
    description - context passed to the AI model (not shown to candidate)
    questions   - list of question strings (may vary per block)
"""

from __future__ import annotations

from typing import Dict, List, TypedDict


class Block(TypedDict):
    """Type definition for a single interview block."""

    name: str
    description: str
    questions: List[str]
    question_type: str  # "soft" | "technical"


INTERVIEW_BLOCKS: List[Block] = [
    {
        "name": "Введение",
        "question_type": "soft",
        "description": (
            "Soft Skills. Оцениваем умение кратко представить себя, "
            "осознанность выбора программы и способность выделить собственные достижения."
        ),
        "questions": [
            "Расскажите коротко о себе. Чем вы сейчас занимаетесь и почему решили подать заявку на этот грант?",
            "Назовите одно достижение, которым вы больше всего гордитесь. Это может быть учёба, работа или личный проект.",
        ],
    },
    {
        "name": "Мотивация",
        "question_type": "soft",
        "description": (
            "Оцениваем осознанность выбора направления Data Engineering, "
            "устойчивость к трудностям и долгосрочную профессиональную цель."
        ),
        "questions": [
            "Почему вы выбрали направление Data Engineering?",
            "Представьте ситуацию: во время обучения вы получили сложное задание и не понимаете, как его решить. Назовите три действия, которые вы сделаете в первую очередь.",
            "Где вы видите себя профессионально через три года?",
        ],
    },
    {
        "name": "Логическое мышление",
        "question_type": "technical",
        "description": (
            "Оцениваем способность рассуждать последовательно, "
            "решать нестандартные задачи и объяснять ход мысли."
        ),
        "questions": [
            "Последовательность чисел: 2, 6, 18, 54. Какое число будет следующим?",
            "У вас есть 10 файлов и 3 сервера. Каждый сервер может хранить максимум 4 файла. Можно ли разместить все файлы? Если да — как?",
            "В комнате находятся 3 лампочки. За дверью — 3 выключателя. Вы можете зайти в комнату только один раз. Как определить, какой выключатель включает какую лампочку?",
        ],
    },
    {
        "name": "Задачи MIT / Google",
        "question_type": "technical",
        "description": (
            "Инженерные задачи на оптимальные алгоритмы и масштабируемость. "
            "Оцениваем структуру мышления, а не знание правильного ответа."
        ),
        "questions": [
            "У вас есть 8 одинаковых шаров. Один из них легче остальных. У вас есть весы без гирь. Как найти более лёгкий шар за два взвешивания?",
            "Вам нужно обработать 1 миллион строк данных. Ваш код обрабатывает 1 000 строк в секунду. Как можно значительно ускорить обработку? Назовите минимум два способа.",
        ],
    },
    {
        "name": "Базовая математика",
        "question_type": "technical",
        "description": (
            "Проверка числовой грамотности: проценты, среднее значение, теория вероятностей."
        ),
        "questions": [
            "Цена выросла с 8 000 сом до 9 200 сом. На сколько процентов выросла цена?",
            "Найдите среднее значение чисел: 10, 20, 30, 40, 100.",
            "В мешке лежат 3 красных шара, 2 синих и 1 зелёный. Если случайно вытащить один шар, какова вероятность, что он красный?",
        ],
    },
    {
        "name": "Готовность к программе",
        "question_type": "soft",
        "description": (
            "Оцениваем реалистичность ожиданий кандидата и наличие необходимых условий "
            "для полноценного участия в 5-месячной программе."
        ),
        "questions": [
            "Программа длится 5 месяцев и требует около 3–4 часов обучения в день. Сможете ли вы придерживаться такого графика?",
            "Есть ли у вас ноутбук, стабильный интернет и тихое место для обучения?",
        ],
    },
]


# Total number of blocks (6)
TOTAL_BLOCKS: int = len(INTERVIEW_BLOCKS)

# Total questions across all blocks (15)
TOTAL_QUESTIONS: int = sum(len(b["questions"]) for b in INTERVIEW_BLOCKS)

# Kept for backward compatibility — reflects the max block size, not a fixed per-block value.
# Use len(INTERVIEW_BLOCKS[block_idx]["questions"]) for per-block question counts.
QUESTIONS_PER_BLOCK: int = max(len(b["questions"]) for b in INTERVIEW_BLOCKS)


__all__ = ["INTERVIEW_BLOCKS", "TOTAL_BLOCKS", "TOTAL_QUESTIONS", "QUESTIONS_PER_BLOCK", "Block"]
