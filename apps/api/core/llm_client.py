import os
from urllib.parse import urlsplit, urlunsplit

from openai import APIConnectionError, APITimeoutError, OpenAI
from apps.api.core.config import settings


def _resolve_base_url(base_url: str) -> str:
    # In containers, localhost points to the container itself.
    # Map localhost to host.docker.internal so host-based LLM endpoints still work.
    if not os.path.exists("/.dockerenv"):
        return base_url

    parsed = urlsplit(base_url)
    if parsed.hostname not in {"localhost", "127.0.0.1", "::1"}:
        return base_url

    netloc = parsed.netloc.replace(parsed.hostname, "host.docker.internal")
    return urlunsplit((parsed.scheme, netloc, parsed.path, parsed.query, parsed.fragment))


_BASE_URL = _resolve_base_url(settings.LLM_BASE_URL)
_client = OpenAI(
    base_url=_BASE_URL,
    api_key=settings.LLM_API_KEY,
    timeout=settings.LLM_TIMEOUT_SEC,
)

def chat(messages: list[dict], max_tokens: int = 1024, temperature: float = 0.1):
    try:
        resp = _client.chat.completions.create(
            model=settings.LLM_MODEL,
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
            top_p=0.9,
        )
        return resp.choices[0].message.content
    except (APIConnectionError, APITimeoutError) as exc:
        raise RuntimeError(
            "LLM connection error: "
            f"base_url={_BASE_URL}, model={settings.LLM_MODEL}. "
            "Проверьте, что локальный OpenAI-compatible endpoint доступен с API контейнера."
        ) from exc
