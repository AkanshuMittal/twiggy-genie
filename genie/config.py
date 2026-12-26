from pathlib import Path
from typing import Any

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class GenieSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parents[1] / ".env",
        env_ignore_empty=True,
        extra="ignore",  # .env also holds the backend's settings
    )

    groq_api_key: SecretStr = SecretStr("")
    groq_model: str = "openai/gpt-oss-120b"
    # Used when the first model is rate limited or fails. It has its own limits.
    groq_fallback_model: str = "openai/gpt-oss-20b"
    genie_api_url: str = "http://127.0.0.1:8000"

    @property
    def api_url(self) -> str:
        return self.genie_api_url.rstrip("/")


def build_llm(settings: GenieSettings):
    """The Groq chat model, with a backup. The key stays on the web app's server."""
    from langchain_groq import ChatGroq

    if not settings.groq_api_key.get_secret_value():
        raise RuntimeError("GROQ_API_KEY is not set. Add it to .env.")

    def model(name: str, retries: int):
        extra: dict[str, Any] = {"reasoning_effort": "low"} if "gpt-oss" in name else {}
        return ChatGroq(
            model=name,
            api_key=settings.groq_api_key,
            temperature=0.2,
            max_tokens=900,  # counts against the tokens-per-minute limit
            max_retries=retries,  # the client waits as long as Groq asks
            timeout=45,
            **extra,
        )

    backup = settings.groq_fallback_model
    if not backup or backup == settings.groq_model:
        return model(settings.groq_model, 2)
    return model(settings.groq_model, 0).with_fallbacks([model(backup, 2)])