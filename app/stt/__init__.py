"""Speech-to-text (CLAUDE.md §4): providers, Uzbek cascade, audio utils, routing, worker status.

Heavy packages (`faster_whisper`, `transformers`, `torch`) are imported lazily inside the
providers, so importing `app.stt` is cheap and works in every image and in unit tests.
"""

from app.stt.base import SpeechProvider, SttError, Transcript

__all__ = ["SpeechProvider", "SttError", "Transcript"]
