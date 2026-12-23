"""Streaming clients for Gemini and for any OpenAI-compatible endpoint."""

import json
import logging
import time
from collections.abc import Iterator
from dataclasses import dataclass, field

import httpx

from .config import Config

log = logging.getLogger(__name__)

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:streamGenerateContent"
FIRST_TEXT_SECONDS = 45  # reasoning models can think for minutes: people on site cannot wait that long
TIMEOUT = httpx.Timeout(FIRST_TEXT_SECONDS, connect=10)
RETRY_STATUSES = {500, 502, 503, 504}
MAX_OUTPUT_TOKENS = 8192


class LLMError(Exception):
    """The model could not produce an answer. The message is for logs, not users."""


@dataclass
class WebResults:
    """Google Search grounding returned with an answer."""

    links: list[dict] = field(default_factory=list)
    # Google's terms require showing this search-suggestion markup with grounded answers.
    suggestions_html: str = ""


def _stream_json(client: httpx.Client, url: str, headers: dict, payload: dict) -> Iterator[dict]:
    """POST and yield each server-sent JSON event. Retries once, only before any output."""
    for attempt in (1, 2):
        started = False
        try:
            with client.stream("POST", url, headers=headers, json=payload) as response:
                if response.status_code in RETRY_STATUSES and attempt == 1:
                    log.warning("Model returned HTTP %s, retrying", response.status_code)
                elif response.status_code != 200:
                    response.read()
                    raise LLMError(f"HTTP {response.status_code}: {response.text[:300]}")
                else:
                    for line in response.iter_lines():
                        if line.startswith("data:"):
                            data = line[5:].strip()
                            if data == "[DONE]":
                                return
                            if data:
                                started = True
                                yield json.loads(data)
                    return
        except httpx.ConnectError as error:
            if attempt == 2:
                raise LLMError(f"Connection failed: {error}") from error
        except (httpx.HTTPError, json.JSONDecodeError) as error:
            when = "mid-answer" if started else "before answering"
            raise LLMError(f"{type(error).__name__} {when}: {error}") from error
        time.sleep(0.8)


class _Patience:
    """Gives up on an answer that has not started within FIRST_TEXT_SECONDS."""

    def __init__(self):
        self._deadline = time.monotonic() + FIRST_TEXT_SECONDS
        self.answering = False

    def check(self):
        if not self.answering and time.monotonic() > self._deadline:
            raise LLMError(f"No text after {FIRST_TEXT_SECONDS} seconds")


class GeminiClient:
    supports_web = True

    def __init__(self, api_key: str, model: str, http: httpx.Client | None = None):
        self.name = model
        self._headers = {"x-goog-api-key": api_key}
        self._url = GEMINI_URL.format(model=model) + "?alt=sse"
        self._http = http or httpx.Client(timeout=TIMEOUT)

    def stream(self, system: str, messages: list[dict], web: bool = False) -> Iterator[str | WebResults]:
        payload = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [
                {"role": "model" if m["role"] == "assistant" else "user", "parts": [{"text": m["content"]}]}
                for m in messages
            ],
            "generationConfig": {"maxOutputTokens": MAX_OUTPUT_TOKENS},
        }
        if web:
            payload["tools"] = [{"google_search": {}}]
        links, suggestions = {}, ""
        patience = _Patience()
        for event in _stream_json(self._http, self._url, self._headers, payload):
            patience.check()
            for candidate in event.get("candidates", [])[:1]:
                for part in candidate.get("content", {}).get("parts", []):
                    if part.get("text") and not part.get("thought"):
                        patience.answering = True
                        yield part["text"]
                grounding = candidate.get("groundingMetadata", {})
                for chunk in grounding.get("groundingChunks", []):
                    page = chunk.get("web", {})
                    if page.get("uri", "").startswith("https://"):
                        links[page["uri"]] = page.get("title") or page["uri"]
                suggestions = grounding.get("searchEntryPoint", {}).get("renderedContent") or suggestions
        if links or suggestions:
            yield WebResults([{"url": u, "title": t} for u, t in links.items()], suggestions)


class OpenAICompatibleClient:
    supports_web = False

    def __init__(self, base_url: str, api_key: str, model: str, http: httpx.Client | None = None):
        self.name = model
        self._headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._url = f"{base_url}/chat/completions"
        self._http = http or httpx.Client(timeout=TIMEOUT)

    def stream(self, system: str, messages: list[dict], web: bool = False) -> Iterator[str]:
        payload = {
            "model": self.name,
            "messages": [{"role": "system", "content": system}, *messages],
            "stream": True,
        }
        patience = _Patience()
        for event in _stream_json(self._http, self._url, self._headers, payload):
            patience.check()
            for choice in event.get("choices", [])[:1]:
                if text := (choice.get("delta") or {}).get("content"):
                    patience.answering = True
                    yield text


def create_client(config: Config) -> GeminiClient | OpenAICompatibleClient | None:
    if config.gemini_api_key:
        return GeminiClient(config.gemini_api_key, config.gemini_model)
    if config.llm_base_url:
        if not config.llm_model:
            raise ValueError("LLM_MODEL is required when LLM_BASE_URL is set")
        return OpenAICompatibleClient(config.llm_base_url, config.llm_api_key, config.llm_model)
    return None
