import base64
import logging

import httpx2
import openai
import pytest

from agent.speech import OpenAITranscriber, TranscriptionError, make_transcriber
from agent.types import Image
from bot.media import quote
from services import finance, records, users
from tests.test_agent import agent as make_agent
from tests.test_agent import say, use
from tests.test_bot import Stand

EXPENSE = {"amount": 45_000, "category": "transport", "description": "taksi"}


class FakeTranscriber:
    def __init__(self, result):
        self.result = result
        self.received = []

    async def transcribe(self, audio, filename):
        self.received.append((audio, filename))
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def voice(stand, **kw):
    return stand.message(voice={"file_id": "v", "file_unique_id": "v", "duration": 3, "file_size": 1000, **kw})


def photo(stand, **kw):
    sizes = [{"file_id": f, "file_unique_id": f, "width": w, "height": w, "file_size": 10}
             for f, w in (("kichik", 90), ("katta", 1280))]
    return stand.message(photo=sizes, **kw)


def document(stand, mime, size=10):
    return stand.message(document={
        "file_id": "d", "file_unique_id": "d", "mime_type": mime, "file_size": size, "file_name": "a"})


# --- ovoz ---


async def test_voice_is_transcribed_and_executed(db, ctx):
    t = FakeTranscriber("Taksiga qirq besh ming ketdi")
    stand = Stand(db, use(("add_expense", EXPENSE)), say("Tekshiring"), transcriber=t)
    await stand.feed(message=voice(stand))
    assert t.received == [(b"fayl", "voice.ogg")]
    assert stand.telegram.texts[0].startswith('🎙 "Taksiga qirq besh ming ketdi"\n\nTekshiring\n\n💰')
    assert stand.claude.requests[0]["messages"][-1]["content"] == "[ovozdan yozildi] Taksiga qirq besh ming ketdi"
    await stand.text("ha")
    assert (await finance.get_summary(ctx, ctx.today, ctx.today))["expense"] == 45_000


@pytest.mark.parametrize("result,expected", [
    ("", "eshitilmadi"), (TranscriptionError("Ovozni hozir..."), "Ovozni hozir..."),
])
async def test_voice_problems_are_explained(db, result, expected):
    stand = Stand(db, transcriber=FakeTranscriber(result))
    await stand.feed(message=voice(stand))
    assert expected in stand.telegram.texts[0] and stand.claude.requests == []


async def test_voice_without_key_and_too_long(db):
    stand = Stand(db)
    await stand.feed(message=voice(stand))
    assert "sozlanmagan" in stand.telegram.texts[0]
    t = FakeTranscriber("x")
    stand = Stand(db, transcriber=t)
    await stand.feed(message=voice(stand, duration=301))
    assert "uzun" in stand.telegram.texts[0] and t.received == []


async def test_voice_yes_confirms_delete(db, ctx):
    e = await finance.add_expense(ctx, 45_000, "transport")
    stand = Stand(db, use(("delete_record", {"kind": "expense", "record_id": e["id"]})), say("Topdim."),
                  transcriber=FakeTranscriber("Ha."))
    await stand.text("oxirgisini o'chir")
    await stand.feed(message=voice(stand))
    assert await records.get_recent(ctx) == []


def test_quote_is_short():
    assert quote("a\nb") == '🎙 "a b"'
    assert len(quote("so'z " * 500)) < 310


async def test_download_failure_hides_token(db, caplog):
    stand = Stand(db, transcriber=FakeTranscriber("x"))
    stand.telegram.file = RuntimeError("https://api.telegram.org/file/bot1:test/x")
    with caplog.at_level(logging.DEBUG):
        await stand.feed(message=voice(stand))
    assert "yuklab bo'lmadi" in stand.telegram.texts[0]
    assert "bot1:test" not in caplog.text


# --- rasm ---


async def test_receipt_photo_reaches_claude_and_history(db, ctx):
    stand = Stand(db, use(("add_expense", EXPENSE)), say("Chekni o'qidim"), say("ok"))
    await stand.feed(message=photo(stand, caption="Azizning to'yi uchun"))
    image, text = stand.claude.requests[0]["messages"][-1]["content"]
    assert image["source"] == {
        "type": "base64", "media_type": "image/jpeg", "data": base64.b64encode(b"fayl").decode()}
    assert text["text"] == "[rasm yuborildi] Azizning to'yi uchun"
    assert stand.telegram.named("GetFile")[0].file_id == "katta"
    await stand.text("ha")
    assert (await finance.get_summary(ctx, ctx.today, ctx.today))["expense"] == 45_000
    await stand.text("rahmat")  # tarixda rasm emas, faqat belgi
    assert stand.claude.requests[2]["messages"][0]["content"] == "[rasm yuborildi] Azizning to'yi uchun"


async def test_photo_without_caption(ctx):
    a, client = make_agent(say("Bu nima?"))
    await a.handle(ctx, "", image=Image(b"x", "image/png"))
    assert client.requests[0]["messages"][-1]["content"][1]["text"] == "[rasm yuborildi]"
    assert (await users.get_history(ctx))[0]["user"] == "[rasm yuborildi]"


async def test_photo_captioned_yes_never_confirms_delete(ctx):
    e = await finance.add_expense(ctx, 45_000, "transport")
    await records.request_delete(ctx, "expense", e["id"])
    a, _ = make_agent(say("Bu nima?"))
    await a.handle(ctx, "ha", image=Image(b"x", "image/png"))
    assert len(await records.get_recent(ctx)) == 1
    assert await records.pending_deletes(ctx) == []


async def test_image_documents(db):
    stand = Stand(db, say("ok"))
    await stand.feed(message=document(stand, "image/png"))
    assert stand.claude.requests[0]["messages"][-1]["content"][0]["source"]["media_type"] == "image/png"
    await stand.feed(message=document(stand, "image/heic"))
    await stand.feed(message=document(stand, "image/png", 6 * 1024 * 1024))
    await stand.feed(message=document(stand, "application/pdf"))
    assert len(stand.claude.requests) == 1
    for text, part in zip(stand.telegram.texts[1:], ("JPG yoki PNG", "juda katta", "tushunmadim"), strict=True):
        assert part in text


# --- OpenAI transkripsiyasi: haqiqiy SDK, soxta tarmoq ---


def transcriber(respond, model="gpt-transcribe"):
    bodies = []

    def server(request):
        bodies.append(request.content.decode("utf-8", "replace"))
        status, payload = respond(bodies[-1])
        return httpx2.Response(status, json=payload)

    http = openai.DefaultAsyncHttpxClient(transport=httpx2.MockTransport(server))
    client = openai.AsyncOpenAI(api_key="test", http_client=http, max_retries=0)
    return OpenAITranscriber(client, model), bodies


async def test_transcribe_sends_uzbek_hint():
    t, bodies = transcriber(lambda body: (200, {"text": " Salom "}))
    assert await t.transcribe(b"OggS", "voice.ogg") == "Salom"
    for part in ('filename="voice.ogg"', 'name="prompt"', "Uzbek", 'name="keywords[]"', "gpt-transcribe"):
        assert part in bodies[0]
    assert 'name="language' not in bodies[0]  # OpenAI "uz" kodini rad etadi
    t, bodies = transcriber(lambda body: (200, {"text": "x"}), "gpt-4o-transcribe")
    await t.transcribe(b"OggS", "voice.ogg")
    assert 'name="prompt"' in bodies[0] and "keywords" not in bodies[0]


async def test_rejected_hints_fall_back_once():
    error = {"error": {"message": "unsupported prompt"}}
    t, bodies = transcriber(lambda body: (400, error) if 'name="prompt"' in body else (200, {"text": "Salom"}))
    assert await t.transcribe(b"x", "voice.ogg") == "Salom"
    assert await t.transcribe(b"x", "voice.ogg") == "Salom"
    assert len(bodies) == 3  # ikkinchi ovozda keraksiz urinish yo'q


async def test_bad_audio_does_not_turn_hints_off():
    broken = True
    t, bodies = transcriber(lambda body: (400, {"error": {"message": "bad"}}) if broken else (200, {"text": "ok"}))
    with pytest.raises(TranscriptionError, match="o'qib bo'lmadi"):
        await t.transcribe(b"x", "voice.ogg")
    broken = False
    await t.transcribe(b"x", "voice.ogg")
    assert 'name="prompt"' in bodies[-1]


@pytest.mark.parametrize("status,expected", [(401, "kaliti"), (500, "Birozdan keyin"), (429, "Birozdan keyin")])
async def test_transcription_errors(status, expected):
    t, _ = transcriber(lambda body: (status, {"error": {"message": "x"}}))
    with pytest.raises(TranscriptionError, match=expected):
        await t.transcribe(b"x", "voice.ogg")


@pytest.mark.parametrize("error", [
    {"message": "You have no credits remaining. Add credits to continue using the API."},
    {"message": "x", "code": "insufficient_quota"},
])
async def test_no_credits_is_not_reported_as_temporary(error):
    t, _ = transcriber(lambda body: (429, {"error": error}))
    with pytest.raises(TranscriptionError, match="mablag' tugagan"):
        await t.transcribe(b"x", "voice.ogg")


def test_no_key_means_no_transcriber():
    assert make_transcriber("", "gpt-transcribe") is None
    assert make_transcriber("sk-ant-api03-x", "gpt-transcribe") is None  # OpenAI'ga yuborilmaydi
    assert make_transcriber("k", "gpt-transcribe") is not None
