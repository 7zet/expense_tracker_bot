"""Phase 5: photo / image-document handler → vision parser → cards, against the real DB."""

from __future__ import annotations

import json
from collections.abc import Iterator
from io import BytesIO
from itertools import count
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiogram.exceptions import TelegramBadRequest
from aiogram.methods import GetFile
from aiogram.utils.i18n import I18n
from aiohttp import ClientConnectionError
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.fake import FailingProvider, FakeProvider
from app.ai.parser import AIParser
from app.ai.rate_limit import Limit, RateLimiter
from app.ai.schemas import LLMImageParseResult, LLMImageTransaction, LLMLineItem
from app.bot.routers import input_photo
from app.config import get_settings
from app.domain.enums import DraftStatus, Source, SpaceType
from app.models import Draft, RawInput, User
from app.services import DraftPayload, ImageInputService, SpaceService
from tests.integration.factories import make_onboarded_user
from tests.integration.test_phase2_handlers import buttons, make_message

pytestmark = pytest.mark.integration

JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64
PDF = b"%PDF-1.7\n" + b"\x00" * 64
_sent_ids = count(5000)


@pytest.fixture
def ctx(i18n: I18n) -> Iterator[I18n]:
    with i18n.context(), i18n.use_locale("uz"):
        yield i18n


@pytest.fixture
def en_ctx(i18n: I18n) -> Iterator[I18n]:
    with i18n.context(), i18n.use_locale("en"):
        yield i18n


class FakeBot:
    """`bot.download` writes `content` into the destination and remembers the buffer."""

    def __init__(self, content: bytes = JPEG, error: Exception | None = None) -> None:
        self.content = content
        self.error = error
        self.buffers: list[BytesIO] = []
        self.downloaded: list[str] = []

    async def download(self, file: str, destination: BytesIO, **kwargs: Any) -> BytesIO:
        self.downloaded.append(file)
        self.buffers.append(destination)
        if self.error is not None:
            raise self.error
        destination.write(self.content)
        destination.seek(0)
        return destination


def photo_message(caption: str | None = None, size: int | None = 1000) -> MagicMock:
    message = make_message()
    message.photo = [
        SimpleNamespace(file_id="small", file_size=100),
        SimpleNamespace(file_id="large", file_size=size),
    ]
    message.caption = caption
    message.document = None
    answers: list[MagicMock] = []

    async def answer(*args: object, **kwargs: object) -> MagicMock:
        sent = MagicMock()
        sent.chat = SimpleNamespace(id=42)
        sent.message_id = next(_sent_ids)
        sent.edit_text = AsyncMock()
        answers.append(sent)
        return sent

    message.answer = AsyncMock(side_effect=answer)
    message.sent = answers
    return message


def document_message(mime: str, size: int | None = 1000, caption: str | None = None) -> MagicMock:
    message = photo_message(caption=caption)
    message.photo = None
    message.document = SimpleNamespace(file_id="doc", file_size=size, mime_type=mime)
    return message


def tx(**overrides: Any) -> LLMImageTransaction:
    data: dict[str, Any] = {"kind": "expense", "amount": "45000", "currency": "UZS"}
    data.update(overrides)
    return LLMImageTransaction.model_validate(data)


def payment(*items: LLMImageTransaction) -> LLMImageParseResult:
    return LLMImageParseResult(is_payment=True, transactions=list(items))


async def send_photo(
    session: AsyncSession,
    user: User,
    parser: AIParser,
    *,
    bot: FakeBot | None = None,
    message: MagicMock | None = None,
) -> tuple[MagicMock, FakeBot]:
    bot = bot or FakeBot()
    message = message or photo_message()
    handler = input_photo.on_document if message.document is not None else input_photo.on_photo
    await handler(message, user, session, parser, bot)
    return message, bot


async def drafts_of(session: AsyncSession, user: User) -> list[Draft]:
    return list(
        await session.scalars(select(Draft).where(Draft.user_id == user.id).order_by(Draft.id))
    )


async def raw_inputs_of(session: AsyncSession, user: User) -> list[RawInput]:
    return list(await session.scalars(select(RawInput).where(RawInput.user_id == user.id)))


# ------------------------------------------------------------------------- happy path
async def test_photo_receipt_becomes_card_with_items(db_session: AsyncSession, ctx: I18n) -> None:
    user = await make_onboarded_user(db_session)
    provider = FakeProvider(
        image_result=payment(
            tx(
                merchant="Korzinka",
                note="oziq-ovqat",
                items=[
                    LLMLineItem(name="Non", quantity="2", amount="8000"),
                    LLMLineItem(name="Sut", amount="12000"),
                ],
            )
        )
    )
    message, bot = await send_photo(db_session, user, AIParser(provider, None))

    # The largest photo size is downloaded, into memory, and the buffer is closed afterwards.
    assert bot.downloaded == ["large"]
    assert all(buffer.closed for buffer in bot.buffers)
    assert provider.images[0].mime_type == "image/jpeg"

    placeholder = message.sent[0]
    assert "Rasmni o'qiyapman" in message.answer.await_args_list[0].args[0]
    card = placeholder.edit_text.await_args.args[0]
    assert "💸 <b>45 000 so'm</b>" in card
    assert "📍 Korzinka" in card
    assert "🧾 Chekdagi pozitsiyalar: 2 ta\n<blockquote expandable>Non ×2 — 8 000 so'm" in card
    assert buttons(placeholder.edit_text.await_args.kwargs["reply_markup"])[0] == "✅ Saqlash"

    [draft] = await drafts_of(db_session, user)
    assert draft.source is Source.PHOTO
    assert draft.status is DraftStatus.PENDING
    assert draft.message_id == placeholder.message_id
    payload = DraftPayload.model_validate(draft.payload)
    assert [item.name for item in payload.items] == ["Non", "Sut"]

    # Only the extracted JSON (and caption) is stored — no image bytes, no file id.
    [raw] = await raw_inputs_of(db_session, user)
    assert raw.source is Source.PHOTO
    assert draft.raw_input_id == raw.id
    stored = json.loads(raw.text or "")
    assert stored["caption"] is None
    assert stored["extracted"]["transactions"][0]["merchant"] == "Korzinka"
    assert "large" not in (raw.text or "")


async def test_caption_mentions_space(db_session: AsyncSession, ctx: I18n) -> None:
    user = await make_onboarded_user(db_session)
    team = await SpaceService(db_session).create(user, name="Uy", space_type=SpaceType.TEAM)
    provider = FakeProvider(image_result=payment(tx()))
    message = photo_message(caption="uy uchun")
    await send_photo(db_session, user, AIParser(provider, None), message=message)

    assert provider.requests[0].text == "uy uchun"
    assert provider.requests[0].spaces[0].id == team.id  # the mentioned space goes first
    [draft] = await drafts_of(db_session, user)
    assert DraftPayload.model_validate(draft.payload).space_id == team.id
    assert json.loads((await raw_inputs_of(db_session, user))[0].text or "")["caption"] == (
        "uy uchun"
    )


async def test_multiple_payments_in_one_screenshot(db_session: AsyncSession, ctx: I18n) -> None:
    user = await make_onboarded_user(db_session)
    provider = FakeProvider(image_result=payment(tx(), tx(amount="20000", merchant="Yandex Go")))
    message, _bot = await send_photo(db_session, user, AIParser(provider, None))

    placeholder = message.sent[0]
    assert "2 ta yozuv topdim" in placeholder.edit_text.await_args.args[0]
    assert len(message.sent) == 3  # placeholder + two cards
    drafts = await drafts_of(db_session, user)
    assert len(drafts) == 2
    assert {d.message_id for d in drafts} == {m.message_id for m in message.sent[1:]}


async def test_image_document_is_accepted(db_session: AsyncSession, ctx: I18n) -> None:
    user = await make_onboarded_user(db_session)
    provider = FakeProvider(image_result=payment(tx()))
    png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
    _message, bot = await send_photo(
        db_session,
        user,
        AIParser(provider, None),
        bot=FakeBot(png),
        message=document_message("image/png"),
    )
    assert bot.downloaded == ["doc"]
    assert provider.images[0].mime_type == "image/png"
    assert len(await drafts_of(db_session, user)) == 1


# ------------------------------------------------------------------------- rejections
async def test_non_image_document_is_rejected(db_session: AsyncSession, ctx: I18n) -> None:
    user = await make_onboarded_user(db_session)
    provider = FakeProvider(image_result=payment(tx()))
    message, bot = await send_photo(
        db_session, user, AIParser(provider, None), message=document_message("application/pdf")
    )
    assert "JPEG, PNG" in message.answer.await_args.args[0]
    assert bot.downloaded == []
    assert provider.calls == 0


async def test_disguised_file_is_rejected_by_content(db_session: AsyncSession, ctx: I18n) -> None:
    user = await make_onboarded_user(db_session)
    provider = FakeProvider(image_result=payment(tx()))
    message, bot = await send_photo(
        db_session,
        user,
        AIParser(provider, None),
        bot=FakeBot(PDF),
        message=document_message("image/jpeg"),
    )
    assert "JPEG, PNG" in message.sent[0].edit_text.await_args.args[0]
    assert provider.calls == 0
    assert all(buffer.closed for buffer in bot.buffers)


@pytest.mark.parametrize("declared", [True, False])
async def test_too_large_image(db_session: AsyncSession, ctx: I18n, declared: bool) -> None:
    user = await make_onboarded_user(db_session)
    provider = FakeProvider(image_result=payment(tx()))
    limit = get_settings().image_max_bytes
    if declared:  # Telegram tells the size → rejected before downloading
        message, bot = await send_photo(
            db_session, user, AIParser(provider, None), message=photo_message(size=limit + 1)
        )
        assert bot.downloaded == []
        text = message.answer.await_args.args[0]
    else:  # size unknown → the downloaded bytes are checked
        message, bot = await send_photo(
            db_session,
            user,
            AIParser(provider, None),
            bot=FakeBot(JPEG + b"\x00" * limit),
            message=photo_message(size=None),
        )
        assert all(buffer.closed for buffer in bot.buffers)
        text = message.sent[0].edit_text.await_args.args[0]
    assert "juda katta" in text
    assert f"{get_settings().image_max_mb} MB" in text
    assert provider.calls == 0


async def test_download_error_is_friendly(db_session: AsyncSession, ctx: I18n) -> None:
    user = await make_onboarded_user(db_session)
    error = TelegramBadRequest(method=GetFile(file_id="x"), message="file is too big")
    message, bot = await send_photo(
        db_session, user, AIParser(FakeProvider(), None), bot=FakeBot(error=error)
    )
    assert "juda katta" in message.sent[0].edit_text.await_args.args[0]
    assert all(buffer.closed for buffer in bot.buffers)


async def test_lost_connection_does_not_leave_the_placeholder(
    db_session: AsyncSession, en_ctx: I18n
) -> None:
    user = await make_onboarded_user(db_session)
    error = ClientConnectionError("reset")  # not wrapped by aiogram
    message, bot = await send_photo(
        db_session, user, AIParser(FakeProvider(), None), bot=FakeBot(error=error)
    )
    text = message.sent[0].edit_text.await_args.args[0]
    assert "Reading" not in text
    assert "too large" not in text
    assert all(buffer.closed for buffer in bot.buffers)


# ------------------------------------------------------------------------- AI states
async def test_no_ai_key_means_no_download(db_session: AsyncSession, en_ctx: I18n) -> None:
    user = await make_onboarded_user(db_session, language_code="en")
    message, bot = await send_photo(db_session, user, AIParser(None, None))
    text = message.answer.await_args.args[0]
    assert "needs the AI features" in text
    assert "<i>taksi 25k</i>" in text
    assert bot.downloaded == []
    assert await drafts_of(db_session, user) == []


async def test_not_a_payment(db_session: AsyncSession, ctx: I18n) -> None:
    user = await make_onboarded_user(db_session)
    provider = FakeProvider(image_result=LLMImageParseResult(is_payment=False))
    message, _bot = await send_photo(db_session, user, AIParser(provider, None))
    assert "to'lov topmadim" in message.sent[0].edit_text.await_args.args[0]
    assert await drafts_of(db_session, user) == []
    [raw] = await raw_inputs_of(db_session, user)  # kept for evals: what did the model see?
    assert json.loads(raw.text or "")["extracted"]["is_payment"] is False


async def test_ai_error(db_session: AsyncSession, ctx: I18n) -> None:
    user = await make_onboarded_user(db_session)
    message, _bot = await send_photo(db_session, user, AIParser(FailingProvider(), None))
    assert "AI yordamchim" in message.sent[0].edit_text.await_args.args[0]
    assert await raw_inputs_of(db_session, user) == []


async def test_rate_limit_shared_with_text(
    db_session: AsyncSession, redis: Redis, ctx: I18n
) -> None:
    user = await make_onboarded_user(db_session)
    provider = FakeProvider(image_result=payment(tx()))
    parser = AIParser(provider, RateLimiter(redis, [Limit(1, 60)]))
    await send_photo(db_session, user, parser)
    message, _bot = await send_photo(db_session, user, parser)
    assert "⏳" in message.sent[0].edit_text.await_args.args[0]
    assert provider.calls == 1


async def test_photo_before_start(db_session: AsyncSession, ctx: I18n) -> None:
    from tests.integration.factories import make_user

    user = await make_user(db_session)
    message, bot = await send_photo(db_session, user, AIParser(FakeProvider(), None))
    assert "/start" in message.answer.await_args.args[0]
    assert bot.downloaded == []


async def test_viewer_only_user(db_session: AsyncSession, ctx: I18n) -> None:
    from unittest.mock import patch

    from app.services.errors import NoWritableSpaceError

    user = await make_onboarded_user(db_session)
    with patch.object(
        ImageInputService,
        "handle_image",
        AsyncMock(side_effect=NoWritableSpaceError("x")),
    ):
        message, bot = await send_photo(db_session, user, AIParser(FakeProvider(), None))
    assert "🔒" in message.sent[0].edit_text.await_args.args[0]
    assert all(buffer.closed for buffer in bot.buffers)
