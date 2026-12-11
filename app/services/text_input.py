"""Text message → drafts. Orchestrates space resolution, parsing and draft creation.

Space resolution (CLAUDE.md §2.4, Phase 2 subset):
1. explicit mention in the text ("uy uchun", "for the trip");
3. the LLM's suggestion (already validated against the user's spaces);
4. the active space.
(Step 2 — learned SpaceHint rules — arrives in Phase 4; hints are already being recorded.)
Only spaces where the user may add records are considered.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Final

from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.parser import AIParser, ParseStatus
from app.ai.schemas import CategoryContext, ParseRequest, SpaceContext
from app.domain.enums import Source
from app.domain.money import SUPPORTED_CURRENCIES
from app.domain.suggestion import find_space_mention
from app.models import User
from app.repositories import CategoryRepository
from app.services.drafts import DraftService, DraftView, user_tz, utcnow
from app.services.errors import NoWritableSpaceError
from app.services.fx import FxService
from app.services.spaces import SpaceView

MAX_INPUT_LENGTH: Final = 1000


@dataclass(frozen=True, slots=True)
class TextInputResult:
    status: ParseStatus
    drafts: list[DraftView] = field(default_factory=list)


def _ordered(views: list[SpaceView], first_id: int | None) -> list[SpaceView]:
    return sorted(views, key=lambda v: v.space.id != first_id)


class TextInputService:
    def __init__(
        self, session: AsyncSession, parser: AIParser, *, fx: FxService | None = None
    ) -> None:
        self.session = session
        self.parser = parser
        self.drafts = DraftService(session, fx=fx)
        self.categories = CategoryRepository(session)

    async def build_request(self, user: User, text: str, spaces: list[SpaceView]) -> ParseRequest:
        primary = spaces[0].space
        categories = await self.categories.list_for_spaces(v.space.id for v in spaces)
        return ParseRequest(
            text=text,
            today=utcnow().astimezone(user_tz(user)).date(),
            timezone=user_tz(user).key,
            language=user.language,
            default_currency=primary.base_currency,
            spaces=tuple(
                SpaceContext(
                    id=v.space.id,
                    name=v.space.name,
                    type=v.space.type,
                    base_currency=v.space.base_currency,
                    description=v.space.description,
                )
                for v in spaces
            ),
            categories=tuple(
                CategoryContext(
                    id=c.id, space_id=c.space_id, name=c.name(user.language), kind=c.kind
                )
                for c in categories
            ),
            allowed_currencies=tuple(sorted(SUPPORTED_CURRENCIES)),
        )

    async def handle(
        self, user: User, text: str, *, source: Source = Source.TEXT
    ) -> TextInputResult:
        text = text.strip()[:MAX_INPUT_LENGTH]
        writable = await self.drafts.writable_spaces(user)
        if not writable:
            raise NoWritableSpaceError(f"user {user.id} cannot add records anywhere")
        writable_ids = {v.space.id for v in writable}

        mention = find_space_mention(text, ((v.space.id, v.space.name) for v in writable))
        if mention is not None and mention.remaining_text:
            text_for_parser, explicit_space = mention.remaining_text, mention.space_id
        else:
            text_for_parser, explicit_space = text, None
        active = user.active_space_id if user.active_space_id in writable_ids else None
        default_space = explicit_space or active or writable[0].space.id

        request = await self.build_request(user, text_for_parser, _ordered(writable, default_space))
        raw = await self.drafts.record_raw_input(user, source, text)
        outcome = await self.parser.parse(request, user_id=user.id)
        if outcome.status is not ParseStatus.OK:
            return TextInputResult(outcome.status)

        drafts = []
        for parsed in outcome.transactions:
            space_id = (
                explicit_space
                or (parsed.space_id if parsed.space_id in writable_ids else None)
                or default_space
            )
            if explicit_space is not None:
                parsed = parsed.model_copy(
                    update={"confidence": parsed.confidence.model_copy(update={"space": 1.0})}
                )
            drafts.append(
                await self.drafts.create(
                    user, parsed, space_id=space_id, source=source, raw_input_id=raw.id
                )
            )
        return TextInputResult(ParseStatus.OK, drafts)
