"""Build the chat model. Any provider with tool calling works."""

from __future__ import annotations

import os
import warnings

from langchain_core.language_models import BaseChatModel
from langchain_core.rate_limiters import InMemoryRateLimiter

from .config import Settings

# Some Gemini models ignore temperature and say so on every call.
warnings.filterwarnings("ignore", message=".*fixed sampling defaults.*")


def get_chat_model(settings: Settings | None = None) -> BaseChatModel:
    settings = settings or Settings()
    limiter = InMemoryRateLimiter(requests_per_second=settings.requests_per_second,
                                  check_every_n_seconds=0.1, max_bucket_size=settings.request_burst)
    common = {"model": settings.model_name, "temperature": 0, "rate_limiter": limiter}

    if settings.provider == "ollama":
        from langchain_ollama import ChatOllama
        return ChatOllama(**common)

    if not settings.api_key:
        raise RuntimeError(
            f"SHERLOG_API_KEY is not set. Put your {settings.provider} API key in .env "
            "(see .env.example), or set SHERLOG_PROVIDER=ollama to run a local model.")
    if settings.provider == "groq":
        from langchain_groq import ChatGroq
        return ChatGroq(api_key=settings.api_key, max_retries=6, **common)
    from langchain_google_genai import ChatGoogleGenerativeAI
    return ChatGoogleGenerativeAI(google_api_key=settings.api_key, max_retries=6, **common)


def tracing_callbacks() -> list:
    """Langfuse tracing, switched on when LANGFUSE_PUBLIC_KEY is set."""
    if not os.environ.get("LANGFUSE_PUBLIC_KEY"):
        return []
    from langfuse.langchain import CallbackHandler
    return [CallbackHandler()]
