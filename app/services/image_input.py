"""Photo / image document → drafts.

Same pipeline as text (space suggestion, drafts, cards); the differences:

* the parser is the vision model (no fast path) and the caption, if any, is extra context —
  an explicit space mention in it ("uy uchun") wins, as in text;
* the image bytes live only in memory for the duration of the call and are never stored;
  `RawInput.text` keeps the caption and the JSON the model extracted (no image, no file id).
"""

from __future__ import annotations

import json
from typing import Final

from app.ai.parser import ParseOutcome, ParseStatus
from app.ai.schemas import ImageInput
from app.bank_parsers.sanitize import sanitize_user_text
from app.domain.enums import Source
from app.domain.privacy import mask_full_cards
from app.domain.suggestion import find_space_mention
from app.models import User
from app.services.errors import NoWritableSpaceError
from app.services.text_input import TextInputResult, TextInputService, ordered_spaces

MAX_CAPTION_LENGTH: Final = 500


def raw_input_json(caption: str, outcome: ParseOutcome) -> str:
    """What is kept in `raw_inputs.text` for a photo: caption + the model's (untrusted) JSON."""
    result = outcome.raw_image_result
    raw = json.dumps(
        {
            "caption": caption or None,
            "extracted": result.model_dump(mode="json") if result is not None else None,
        },
        ensure_ascii=False,
    )
    return mask_full_cards(raw)  # a receipt may show a card number the model copied


class ImageInputService(TextInputService):
    async def handle_image(
        self, user: User, image: ImageInput, *, caption: str | None = None
    ) -> TextInputResult:
        caption = sanitize_user_text((caption or "").strip()[:MAX_CAPTION_LENGTH])
        writable = await self.drafts.writable_spaces(user)
        if not writable:
            raise NoWritableSpaceError(f"user {user.id} cannot add records anywhere")
        writable_ids = [v.space.id for v in writable]

        mention = (
            find_space_mention(caption, ((v.space.id, v.space.name) for v in writable))
            if caption
            else None
        )
        explicit_space = mention.space_id if mention is not None else None
        active = user.active_space_id if user.active_space_id in writable_ids else None
        default_space = explicit_space or active or writable[0].space.id

        request = await self.build_request(user, caption, ordered_spaces(writable, default_space))
        outcome = await self.parser.parse_image(request, image, user_id=user.id)
        if outcome.status not in (ParseStatus.OK, ParseStatus.NOT_UNDERSTOOD):
            return TextInputResult(outcome.status)
        raw = await self.drafts.record_raw_input(
            user, Source.PHOTO, raw_input_json(caption, outcome)
        )
        if outcome.status is not ParseStatus.OK:
            return TextInputResult(outcome.status)

        drafts = await self.create_drafts(
            user,
            outcome.transactions,
            explicit_space=explicit_space,
            writable_ids=writable_ids,
            active=active,
            source=Source.PHOTO,
            raw_input_id=raw.id,
            used_llm=True,
        )
        return TextInputResult(ParseStatus.OK, drafts)
