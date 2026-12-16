"""Text message → drafts. Orchestrates space suggestion, parsing and draft creation.

Space suggestion, per parsed transaction:
1. explicit mention in the text ("uy uchun", "for the trip") — applies to the whole message;
2. learned rule: the merchant went to one space ≥ 3 times with ≥ 80 % share (`SpaceHint`);
3. the LLM's suggestion (already validated against the user's spaces);
4. the active space (or the first writable space if the active one is not writable).
Only spaces where the user may add records (not archived, role ≥ member) are candidates.
The source of every suggestion is logged at debug level.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Final

from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.parser import AIParser, ParseStatus
from app.ai.schemas import CategoryContext, ParsedTransaction, ParseRequest, SpaceContext
from app.bank_parsers.sanitize import sanitize_user_text
from app.domain.categories import guess_category
from app.domain.enums import Source
from app.domain.merchant import merchant_normalize
from app.domain.money import SUPPORTED_CURRENCIES
from app.domain.suggestion import HintCount, SuggestionSource, find_space_mention, hint_rule
from app.logging import get_logger
from app.models import User
from app.repositories import CategoryRepository, SpaceHintRepository
from app.services.drafts import DraftService, DraftView, user_tz, utcnow
from app.services.errors import NoWritableSpaceError
from app.services.fx import FxService
from app.services.spaces import SpaceView

MAX_INPUT_LENGTH: Final = 1000
HINT_SPACE_CONFIDENCE: Final = 0.9
KEYWORD_CATEGORY_CONFIDENCE: Final = 0.8

log = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class Suggestion:
    space_id: int
    source: SuggestionSource
    category_id: int | None = None  # the category last used for this merchant there (hint)


@dataclass(frozen=True, slots=True)
class VoiceMeta:
    """Where a voice transcript came from (stored in `raw_inputs`)."""

    stt_model: str
    avg_logprob: float | None = None


@dataclass(frozen=True, slots=True)
class TextInputResult:
    status: ParseStatus
    drafts: list[DraftView] = field(default_factory=list)


def ordered_spaces(views: list[SpaceView], first_id: int | None) -> list[SpaceView]:
    return sorted(views, key=lambda v: v.space.id != first_id)


class TextInputService:
    def __init__(
        self, session: AsyncSession, parser: AIParser, *, fx: FxService | None = None
    ) -> None:
        self.session = session
        self.parser = parser
        self.drafts = DraftService(session, fx=fx)
        self.categories = CategoryRepository(session)
        self.hints = SpaceHintRepository(session)

    async def suggest_space(
        self,
        user: User,
        parsed: ParsedTransaction,
        *,
        explicit_space: int | None,
        writable_ids: list[int],
        active: int | None,
    ) -> Suggestion:
        """Order: see the module docstring. `writable_ids`: the only candidates, in order."""
        if explicit_space is not None:
            return Suggestion(explicit_space, SuggestionSource.EXPLICIT)
        if key := merchant_normalize(parsed.merchant):
            hints = [
                HintCount(h.space_id, h.hits, h.category_id)
                for h in await self.hints.list_for_merchant(user.id, key)
            ]
            if (best := hint_rule(hints, writable_ids)) is not None:
                return Suggestion(best.space_id, SuggestionSource.HINT, best.category_id)
        if parsed.space_id is not None and parsed.space_id in writable_ids:
            return Suggestion(parsed.space_id, SuggestionSource.LLM)
        if active is not None:
            return Suggestion(active, SuggestionSource.ACTIVE)
        return Suggestion(writable_ids[0], SuggestionSource.FALLBACK)

    @staticmethod
    def _apply(parsed: ParsedTransaction, suggestion: Suggestion) -> ParsedTransaction:
        confidence = parsed.confidence
        update: dict[str, object] = {}
        if suggestion.source is SuggestionSource.EXPLICIT:
            update["confidence"] = confidence.model_copy(update={"space": 1.0})
        elif suggestion.source is SuggestionSource.HINT:
            confidence = confidence.model_copy(
                update={"space": max(confidence.space, HINT_SPACE_CONFIDENCE)}
            )
            if parsed.category_id is None and suggestion.category_id is not None:
                update["category_id"] = suggestion.category_id
                confidence = confidence.model_copy(
                    update={"category": max(confidence.category, HINT_SPACE_CONFIDENCE)}
                )
            update["confidence"] = confidence
        return parsed.model_copy(update=update) if update else parsed

    async def _with_keyword_category(
        self, parsed: ParsedTransaction, space_id: int
    ) -> ParsedTransaction:
        """Category of a fast-path message ("taksi 25k") the user has no history for yet."""
        name_en = guess_category(parsed.merchant, parsed.kind)
        if parsed.category_id is not None or name_en is None:
            return parsed
        for category in await self.categories.list_for_space(space_id, kind=parsed.kind):
            if category.name_en == name_en:
                confidence = parsed.confidence.model_copy(
                    update={"category": KEYWORD_CATEGORY_CONFIDENCE}
                )
                return parsed.model_copy(
                    update={"category_id": category.id, "confidence": confidence}
                )
        return parsed

    async def create_drafts(
        self,
        user: User,
        transactions: list[ParsedTransaction],
        *,
        explicit_space: int | None,
        writable_ids: list[int],
        active: int | None,
        source: Source,
        raw_input_id: int | None,
        used_llm: bool,
        transcript: str | None = None,
    ) -> list[DraftView]:
        """Suggest a space for every parsed transaction and store it as a pending draft."""
        drafts = []
        for parsed in transactions:
            suggestion = await self.suggest_space(
                user,
                parsed,
                explicit_space=explicit_space,
                writable_ids=writable_ids,
                active=active,
            )
            log.debug(
                "space.suggested",
                user_id=user.id,
                space_id=suggestion.space_id,
                source=suggestion.source.value,
                llm=used_llm,
            )
            resolved = self._apply(parsed, suggestion)
            if not used_llm:
                resolved = await self._with_keyword_category(resolved, suggestion.space_id)
            drafts.append(
                await self.drafts.create(
                    user,
                    resolved,
                    space_id=suggestion.space_id,
                    source=source,
                    raw_input_id=raw_input_id,
                    transcript=transcript,
                )
            )
        return drafts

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
        self,
        user: User,
        text: str,
        *,
        source: Source = Source.TEXT,
        voice: VoiceMeta | None = None,
    ) -> TextInputResult:
        """Parse `text` (a message, or a voice transcript when `voice` is given) into drafts."""
        text = " ".join(text.split()) if voice is not None else text.strip()
        text = sanitize_user_text(text[:MAX_INPUT_LENGTH])  # before it is stored or sent anywhere
        writable = await self.drafts.writable_spaces(user)
        if not writable:
            raise NoWritableSpaceError(f"user {user.id} cannot add records anywhere")
        writable_ids = [v.space.id for v in writable]

        mention = find_space_mention(text, ((v.space.id, v.space.name) for v in writable))
        if mention is not None and mention.remaining_text:
            text_for_parser, explicit_space = mention.remaining_text, mention.space_id
        else:
            text_for_parser, explicit_space = text, None
        active = user.active_space_id if user.active_space_id in writable_ids else None
        default_space = explicit_space or active or writable[0].space.id

        request = await self.build_request(
            user, text_for_parser, ordered_spaces(writable, default_space)
        )
        raw = await self.drafts.record_raw_input(
            user,
            source,
            text,
            stt_model=voice.stt_model if voice is not None else None,
            stt_avg_logprob=voice.avg_logprob if voice is not None else None,
        )
        outcome = await self.parser.parse(request, user_id=user.id)
        if outcome.status is not ParseStatus.OK:
            return TextInputResult(outcome.status)

        drafts = await self.create_drafts(
            user,
            outcome.transactions,
            explicit_space=explicit_space,
            writable_ids=writable_ids,
            active=active,
            source=source,
            raw_input_id=raw.id,
            used_llm=outcome.used_llm,
            transcript=text if voice is not None else None,
        )
        return TextInputResult(ParseStatus.OK, drafts)
