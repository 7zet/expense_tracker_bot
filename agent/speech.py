"""Ovozni matnga aylantirish. Boshqa provayderga o'tish uchun Transcriber'ga mos
yangi klass yozib, make_transcriber() da tanlash kifoya."""

import logging
from typing import Any, Protocol

import openai

log = logging.getLogger(__name__)

# OpenAI "uz" til kodini rad etadi, shuning uchun til matn bilan aytiladi
PROMPT = "Ovozli xabar o'zbek tilida (Uzbek), lotin yozuvida."
KEYWORDS = ["so'm", "ming", "mln", "avans", "to'y", "s'yomka", "montaj", "deadline", "mijoz", "qarz"]


class TranscriptionError(Exception):
    """Matni foydalanuvchiga ko'rsatiladi."""


class Transcriber(Protocol):
    async def transcribe(self, audio: bytes, filename: str) -> str:
        """Matn, nutq topilmasa bo'sh satr. Xatoda TranscriptionError."""
        ...


class OpenAITranscriber:
    def __init__(self, client: Any, model: str):
        self._client = client
        self._model = model
        self._hints: dict[str, Any] = {"prompt": PROMPT}
        if model.startswith("gpt-transcribe"):  # oldingi modellar "keywords" olmaydi
            self._hints["keywords"] = KEYWORDS

    async def transcribe(self, audio: bytes, filename: str) -> str:
        try:
            try:
                return await self._request(audio, filename, self._hints)
            except openai.BadRequestError as error:
                if not self._hints:
                    raise
                # Model ko'rsatmalarni qabul qilmasa, til avtomatik aniqlanadi
                log.warning("transkripsiya ko'rsatmalarsiz qayta yuborilmoqda: %s", error)
                text = await self._request(audio, filename, {})
                self._hints = {}
                return text
        except openai.APIError as error:
            log.exception("transkripsiya xatosi")
            raise TranscriptionError(_error_text(error)) from error

    async def _request(self, audio: bytes, filename: str, hints: dict[str, Any]) -> str:
        result = await self._client.audio.transcriptions.create(
            model=self._model, file=(filename, audio), **hints
        )
        return result.text.strip()


def _no_credits(error: openai.APIError) -> bool:
    """429 ikki xil: so'rov ko'p (kutish yordam beradi) yoki pul tugagan (yordam bermaydi)."""
    return error.code == "insufficient_quota" or "no credits" in str(error).lower()


def _error_text(error: openai.APIError) -> str:
    if isinstance(error, openai.AuthenticationError | openai.PermissionDeniedError):
        return "Ovozni matnga aylantirish kaliti ishlamayapti. Bot egasi sozlamalarni tekshirishi kerak."
    if isinstance(error, openai.RateLimitError) and _no_credits(error):
        return (
            "Ovozni matnga aylantirish uchun OpenAI hisobida mablag' tugagan. "
            "Bot egasi hisobni to'ldirishi kerak. Hozircha matn bilan yozing."
        )
    if isinstance(error, openai.BadRequestError):
        return "Bu ovozni o'qib bo'lmadi. Qayta yuborib ko'ring yoki matn bilan yozing."
    return "Ovozni hozir matnga aylantirib bo'lmadi. Birozdan keyin yuboring yoki matn bilan yozing."


def make_transcriber(api_key: str, model: str) -> Transcriber | None:
    """Kalit bo'lmasa None: bot matn va rasm bilan ishlayveradi."""
    if not api_key:
        return None
    if api_key.startswith("sk-ant-"):
        # Adashib qo'yilgan Anthropic kaliti begona serverga yuborilmasin
        log.warning("OPENAI_API_KEY qatorida Anthropic kaliti turibdi, u ishlatilmaydi")
        return None
    return OpenAITranscriber(openai.AsyncOpenAI(api_key=api_key, timeout=60.0, max_retries=2), model)
