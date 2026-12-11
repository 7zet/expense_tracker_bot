import pytest

from app.config import APP_NAME, APP_SLUG, Environment, Settings


def test_defaults_without_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("BOT_TOKEN", raising=False)
    settings = Settings(_env_file=None)
    assert APP_NAME == "Expense Tracker with AI"
    assert APP_SLUG == "expense_tracker"
    assert settings.default_timezone == "Asia/Tashkent"
    assert settings.default_currency == "UZS"
    assert settings.stt_uz_provider == "local"
    assert settings.stt_en_provider == "groq"
    assert settings.stt_cascade_threshold == -0.6
    assert settings.bot_token.get_secret_value() == ""


def test_env_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "prod")
    monkeypatch.setenv("STT_MAX_JOBS", "4")
    monkeypatch.setenv("AI_FEATURES_ENABLED", "false")
    settings = Settings(_env_file=None)
    assert settings.app_env is Environment.PROD
    assert settings.is_prod
    assert settings.stt_max_jobs == 4
    assert settings.ai_features_enabled is False


def test_secrets_are_not_leaked_in_repr(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BOT_TOKEN", "123:super-secret")
    monkeypatch.setenv("GEMINI_API_KEY", "gem-secret")
    settings = Settings(_env_file=None)
    assert "super-secret" not in repr(settings)
    assert "gem-secret" not in repr(settings)


def test_invalid_provider_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STT_UZ_PROVIDER", "openai")
    with pytest.raises(ValueError, match="stt_uz_provider"):
        Settings(_env_file=None)


def test_env_example_covers_all_settings() -> None:
    """.env.example must stay in sync with Settings (CLAUDE.md §8)."""
    from pathlib import Path

    example = Path(__file__).parents[2] / ".env.example"
    keys = {
        line.split("=", 1)[0].strip()
        for line in example.read_text().splitlines()
        if line.strip() and not line.lstrip().startswith("#") and "=" in line
    }
    expected = {name.upper() for name in Settings.model_fields}
    assert expected - keys == set()


def test_empty_admin_id_means_not_set(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ADMIN_TG_ID", "")
    assert Settings(_env_file=None).admin_tg_id is None
    monkeypatch.setenv("ADMIN_TG_ID", "12345")
    assert Settings(_env_file=None).admin_tg_id == 12345


@pytest.mark.parametrize(
    "raw",
    [
        "expensespacebot",
        "@expensespacebot",
        "https://t.me/expensespacebot",
        "http://t.me/expensespacebot/",
        "t.me/expensespacebot",
    ],
)
def test_bot_username_is_normalized(monkeypatch: pytest.MonkeyPatch, raw: str) -> None:
    monkeypatch.setenv("BOT_USERNAME", raw)
    assert Settings(_env_file=None).bot_username == "expensespacebot"


def test_ai_defaults_and_empty_model(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.config import DEFAULT_GEMINI_MODEL

    monkeypatch.setenv("GEMINI_MODEL", "")
    monkeypatch.setenv("GEMINI_API_KEY", "")
    settings = Settings(_env_file=None)
    assert settings.gemini_model == DEFAULT_GEMINI_MODEL
    assert settings.llm_configured is False
    assert settings.draft_ttl_hours == 24
    assert settings.undo_window_minutes == 10
    monkeypatch.setenv("GEMINI_API_KEY", "  key  ")
    assert Settings(_env_file=None).llm_configured is True


def test_bot_starts_without_gemini_key(monkeypatch: pytest.MonkeyPatch) -> None:
    from unittest.mock import MagicMock

    from app.ai.factory import create_ai_parser

    monkeypatch.setenv("GEMINI_API_KEY", "")
    parser = create_ai_parser(Settings(_env_file=None), MagicMock())
    assert parser.provider is None
    assert parser.rate_limiter is not None
