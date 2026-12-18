"""Ordered, explicit per-task routes. Never infer consent from an unrelated key."""

import logging
import os
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import lru_cache

from openai import APIError, OpenAI

log = logging.getLogger(__name__)
ENDPOINTS = {
    "openrouter": ("https://openrouter.ai/api/v1", "openrouter/free"),
    "groq": ("https://api.groq.com/openai/v1", "openai/gpt-oss-120b"),
    "gemini": (
        "https://generativelanguage.googleapis.com/v1beta/openai",
        "gemini-3.5-flash-lite",
    ),
    "cloudflare": (
        "https://api.cloudflare.com/client/v4/accounts/{account}/ai/v1",
        "@cf/meta/llama-3.3-70b-instruct-fp8-fast",
    ),
    "ollama": ("http://127.0.0.1:11434/v1", "qwen3:8b"),
    "lmstudio": ("http://127.0.0.1:1234/v1", "local-model"),
}


class ProviderError(RuntimeError):
    """Safe to communicate to the client."""


class InvalidOutput(ValueError):
    pass


@dataclass(frozen=True)
class Provider:
    name: str
    model: str
    url: str
    key: str = field(repr=False)

    def client(self):
        return _client(self.url, self.key)


@lru_cache(maxsize=8)
def _client(url, key):
    return OpenAI(base_url=url, api_key=key, timeout=45.0, max_retries=0)


def configured_routes(task: str) -> list[Provider]:
    default = os.getenv("LLM_PROVIDER", "openrouter")
    order = os.getenv(f"{task}_PROVIDERS") or os.getenv("LLM_PROVIDERS") or default
    providers = []
    for name in dict.fromkeys(part.strip().lower() for part in order.split(",")):
        if name not in ENDPOINTS:
            raise ProviderError("Unknown model provider in server configuration.")
        url, model = ENDPOINTS[name]
        prefix = name.upper()
        key = os.getenv(f"{prefix}_API_KEY", "").strip()
        if name in {"ollama", "lmstudio"}:
            key = key or "local"
            url = os.getenv(f"{prefix}_BASE_URL") or url
        if name == "cloudflare":
            account = os.getenv("CLOUDFLARE_ACCOUNT_ID", "")
            if not re.fullmatch("[a-zA-Z0-9_-]+", account):
                continue
            url = url.format(account=account)
        if key:
            providers.append(
                Provider(name, os.getenv(f"{prefix}_MODEL") or model, url, key)
            )
    return providers


def route[T](task: str, operation: Callable[[Provider], T]) -> T:
    candidates = configured_routes(task)
    if not candidates:
        raise ProviderError(
            "No provider configured for this task. Check the server settings."
        )
    invalid = False
    for provider in candidates:
        try:
            return operation(provider)
        except (
            APIError,
            InvalidOutput,
            TimeoutError,
            ConnectionError,
            IndexError,
        ) as exc:
            invalid |= isinstance(exc, InvalidOutput)
            log.warning(
                "%s failed for %s (%s)", task, provider.name, type(exc).__name__
            )
    if task == "EXTRACTION" and invalid:
        raise ValueError(
            "Could not validate the extracted fields. Check the PDF and totals."
        )
    raise ProviderError(
        "No configured model returned a usable response. Check provider availability and quotas."
    )
