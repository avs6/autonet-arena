"""Model connection settings. Provider credentials stay on the server."""

import os
from contextlib import contextmanager
from typing import Literal
from urllib.parse import urlsplit

import httpx
from langchain_ollama import ChatOllama
from langchain_openai import ChatOpenAI
from langchain_openrouter import ChatOpenRouter
from pydantic import BaseModel, Field, SecretStr, field_validator, model_validator

OLLAMA_URL = os.environ.get("ANL4_OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
OPENROUTER_URL = "https://openrouter.ai/api/v1"
DEFAULT_MODEL = os.environ.get("ANL4_MODEL", "qwen3.5:9b")
PROVIDER_LABELS = {"ollama": "Ollama", "openrouter": "OpenRouter", "openai": "OpenAI-compatible"}


class Settings(BaseModel):
    provider: Literal["ollama", "openrouter", "openai"] = "ollama"
    endpoint: str | None = Field(default=None, max_length=500)
    model: str = Field(default=DEFAULT_MODEL, min_length=1, max_length=200)
    temperature: float = Field(default=0, ge=0, le=1)
    failure_threshold: int = Field(default=3, ge=1, le=6)

    @field_validator("model", mode="before")
    @classmethod
    def strip_model(cls, value):
        return value.strip() if isinstance(value, str) else value

    @field_validator("endpoint")
    @classmethod
    def check_endpoint(cls, value):
        value = (value or "").strip().rstrip("/")
        if not value:
            return None
        parsed = urlsplit(value)
        if (
            parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username is not None
            or parsed.query or parsed.fragment or any(char.isspace() or char == "\\" for char in value)
        ):
            raise ValueError("Enter an HTTP(S) base URL without credentials, query parameters, or fragments.")
        if parsed.port == 0:
            raise ValueError("Enter a valid endpoint port.")
        return value

    @model_validator(mode="after")
    def validate_provider(self):
        if self.provider == "openai" and not self.endpoint:
            raise ValueError("Enter the OpenAI-compatible base URL, including its API path.")
        if self.provider == "openrouter" and self.endpoint not in (None, OPENROUTER_URL):
            raise ValueError("Use the custom provider to set a different endpoint.")
        return self

    @property
    def base_url(self):
        if self.provider == "openrouter":
            return OPENROUTER_URL
        return self.endpoint or OLLAMA_URL

    @property
    def identity(self):
        return self.provider, self.base_url


class SettingsUpdate(Settings):
    api_key: SecretStr | None = Field(default=None, max_length=4096)
    clear_key: bool = False


def environment_key(settings):
    if settings.provider == "openrouter":
        return os.environ.get("OPENROUTER_API_KEY") or None
    configured_url = os.environ.get("ANL4_OPENAI_BASE_URL", "").rstrip("/")
    if settings.provider == "openai" and settings.base_url == configured_url:
        return os.environ.get("ANL4_OPENAI_API_KEY") or None
    return None


def check_key_transport(settings, key):
    if key:
        parsed = urlsplit(settings.base_url)
        if parsed.scheme != "https" and parsed.hostname not in {"localhost", "127.0.0.1", "::1"}:
            raise ValueError("Use HTTPS when sending an API key to a non-loopback endpoint.")


@contextmanager
def chat_model(settings, key, *, timeout=75, token_limit=700):
    check_key_transport(settings, key)
    if settings.provider == "ollama":
        yield ChatOllama(
            model=settings.model,
            base_url=settings.base_url,
            temperature=settings.temperature,
            num_ctx=8192,
            num_predict=token_limit,
            reasoning=False,
            client_kwargs={"timeout": timeout, "follow_redirects": False},
        )
    elif settings.provider == "openrouter":
        if not key:
            raise ValueError("Add an OpenRouter API key to start an investigation.")
        yield ChatOpenRouter(
            model=settings.model, openrouter_api_key=key, openrouter_api_base=OPENROUTER_URL,
            temperature=settings.temperature, max_tokens=token_limit, timeout=timeout, max_retries=0,
        )
    else:
        def omit_placeholder(request):
            if not key:
                request.headers.pop("authorization", None)

        with httpx.Client(timeout=timeout, follow_redirects=False, event_hooks={"request": [omit_placeholder]}) as client:
            yield ChatOpenAI(
                model=settings.model, base_url=settings.base_url, api_key=key or "unused",
                temperature=settings.temperature, max_tokens=token_limit, timeout=timeout, max_retries=0,
                http_client=client, use_responses_api=False, stream_usage=False,
            )
