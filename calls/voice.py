"""Qo'ng'iroqda o'qiladigan matn va uni ovozga aylantirish. Natija: 48 kHz, mono, 16 bitli xom ovoz."""

import logging
from typing import Any

import numpy as np
import openai

log = logging.getLogger(__name__)

RATE = 48_000
SOURCE_RATE = 24_000  # OpenAI "pcm" formati
MAX_ITEMS, MAX_TITLE = 3, 150
STYLE = (
    "Speak in Uzbek (Latin script text, Uzbekistan pronunciation) unless the text is in another language. "
    "Calm, friendly and clear, a little slower than normal, like a personal assistant calling on the phone."
)
WORDS = {
    "uz": {
        "reminder": "Assalomu alaykum! Eslatma.", "due": "Assalomu alaykum! Vazifa vaqti keldi.",
        "overdue": "Assalomu alaykum! Muddati o'tgan vazifalaringiz bor.",
        "test": "Assalomu alaykum! Bu sinov qo'ng'irog'i. Hammasi ishlayapti.",
        "more": "Va yana {} ta.", "again": "Takrorlayman.",
    },
    "ru": {
        "reminder": "Здравствуйте! Напоминание.", "due": "Здравствуйте! Пришло время задачи.",
        "overdue": "Здравствуйте! У вас есть просроченные задачи.",
        "test": "Здравствуйте! Это пробный звонок. Всё работает.",
        "more": "И ещё {}.", "again": "Повторяю.",
    },
    "en": {
        "reminder": "Hello! This is your reminder.", "due": "Hello! It is time for your task.",
        "overdue": "Hello! You have overdue tasks.",
        "test": "Hello! This is a test call. Everything works.",
        "more": "And {} more.", "again": "Once again.",
    },
}


def script(reason: str, titles: list[str], language: str) -> str:
    words = WORDS.get(language, WORDS["uz"])
    if not titles:
        return words[reason]
    body = " ".join(f"{t[:MAX_TITLE].rstrip('.!? ')}." for t in titles[:MAX_ITEMS])
    if len(titles) > MAX_ITEMS:
        body += " " + words["more"].format(len(titles) - MAX_ITEMS)
    return f"{words[reason]} {body} {words['again']} {body}"


def _resample(pcm: bytes) -> np.ndarray:
    source = np.frombuffer(pcm[: len(pcm) // 2 * 2], dtype="<i2").astype(np.float64)
    if not len(source):
        raise ValueError("bo'sh ovoz")
    return np.interp(np.arange(len(source) * 2) / 2, np.arange(len(source)), source)


def _silence(seconds: float) -> np.ndarray:
    return np.zeros(int(RATE * seconds))


def beep() -> np.ndarray:
    """Ovoz yaratib bo'lmasa: uchta qisqa signal. Matni baribir xabarda turadi."""
    wave = 8_000 * np.sin(2 * np.pi * 880 * np.arange(int(RATE * 0.4)) / RATE)
    return np.concatenate([np.concatenate([wave, _silence(0.4)]) for _ in range(3)])


class Voice:
    def __init__(self, client: Any, model: str):
        self._client, self._model = client, model

    async def speak(self, text: str) -> bytes:
        try:
            result = await self._client.audio.speech.create(
                model=self._model, voice="coral", input=text, instructions=STYLE, response_format="pcm",
            )
            sound = _resample(result.content)
        except (openai.APIError, ValueError):
            log.exception("qo'ng'iroq ovozi yaratilmadi, signal chalinadi")
            sound = beep()
        # Odam telefonni qulog'iga olib borguncha birinchi so'z yo'qolmasin
        return np.concatenate([_silence(1.2), sound, _silence(0.8)]).astype("<i2").tobytes()
