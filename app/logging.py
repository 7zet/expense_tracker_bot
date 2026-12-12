"""structlog setup: pretty console output in dev, JSON lines in prod.

Standard-library loggers (aiogram, uvicorn, sqlalchemy, arq) are routed through the same
processor chain so every log line has one format.

Secrets never belong in a log call, but exception texts and tracebacks come from libraries:
:class:`RedactingFormatter` masks anything that looks like one of our credentials in the final
line, whoever wrote it.
"""

from __future__ import annotations

import logging
import re
import sys
from typing import Any, Final

import structlog

# Loggers of libraries that install their own handlers (uvicorn, arq): taken over, so their
# lines are formatted and redacted like ours and not printed twice.
_TAKEN_OVER: Final = ("uvicorn", "uvicorn.error", "uvicorn.access", "arq", "arq.worker")

_SECRETS: Final = (
    (re.compile(r"\d{6,}:[A-Za-z0-9_-]{30,}"), "<token>"),  # Telegram bot token
    (re.compile(r"\bAIza[A-Za-z0-9_-]{30,}"), "<google-key>"),
    (re.compile(r"\bgsk_[A-Za-z0-9]{20,}"), "<groq-key>"),
    (re.compile(r"(?<=://)[^\s:/@]*:[^\s/@]+(?=@)"), "<credentials>"),  # user:password in URLs
    (
        re.compile(r"(?i)\btma\s+[^\s\"']+=[^\s\"']+"),
        "tma <init-data>",
    ),  # Mini App Authorization header
)


def redact(text: str) -> str:
    """Mask credentials in a text that is about to be logged, stored or shown."""
    for pattern, replacement in _SECRETS:
        text = pattern.sub(replacement, text)
    return text


class RedactingFormatter(structlog.stdlib.ProcessorFormatter):
    def format(self, record: logging.LogRecord) -> str:
        return redact(super().format(record))


def setup_logging(level: str = "INFO", *, json: bool = False) -> None:
    shared: list[Any] = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        structlog.processors.StackInfoRenderer(),
    ]
    renderer: Any = (
        structlog.processors.JSONRenderer()
        if json
        else structlog.dev.ConsoleRenderer(
            colors=sys.stderr.isatty(),
            # Never the variant that prints local variables (tokens, message texts).
            exception_formatter=structlog.dev.plain_traceback,
        )
    )

    structlog.configure(
        processors=[*shared, structlog.stdlib.ProcessorFormatter.wrap_for_formatter],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )

    formatter = RedactingFormatter(
        foreign_pre_chain=shared,
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            *([structlog.processors.format_exc_info] if json else []),
            renderer,
        ],
    )
    handler = logging.StreamHandler()
    handler.setFormatter(formatter)

    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level.upper())
    for name in _TAKEN_OVER:
        taken = logging.getLogger(name)
        taken.handlers.clear()
        taken.propagate = True
    # Quiet down chatty libraries.
    logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)
    logging.getLogger("httpx").setLevel(logging.WARNING)


def get_logger(name: str | None = None) -> structlog.stdlib.BoundLogger:
    logger: structlog.stdlib.BoundLogger = structlog.stdlib.get_logger(name)
    return logger
