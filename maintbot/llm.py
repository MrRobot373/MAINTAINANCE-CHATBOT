"""Streaming client for NVIDIA's API, and any other endpoint that speaks the OpenAI protocol."""

import json
import logging
import time
from collections.abc import Iterator

import httpx

log = logging.getLogger(__name__)

FIRST_TEXT_SECONDS = 45  # people on site cannot wait longer than this for an answer to start
RETRY_STATUSES = {500, 502, 503, 504}
MAX_ANSWER_TOKENS = 4096

_http = httpx.Client(timeout=httpx.Timeout(FIRST_TEXT_SECONDS, connect=10))


class LLMError(Exception):
    """The model could not answer. `advice` is what an admin should know; the rest is for logs."""

    def __init__(self, message: str, advice: str = "The AI service could not be reached or sent a broken answer."):
        super().__init__(message)
        self.advice = advice


def _advice(status: int, model: str) -> str:
    return {
        401: "NVIDIA rejected the API key. Check it, or add a new one.",
        402: "The NVIDIA account has no credits left.",
        403: "This API key is not allowed to use the model. Check the key, or choose another model.",
        404: f"The model {model} is not available to this account. Choose another model.",
        410: f"The model {model} has been retired. Choose another model.",
        429: "NVIDIA's request limit was reached. Wait a minute, or raise the limit on the NVIDIA account.",
    }.get(status, f"The AI service answered with an error (HTTP {status}).")


class ModelClient:
    def __init__(self, base_url: str, api_key: str, model: str, think: bool = False, http: httpx.Client | None = None):
        self.name = model
        self._url = f"{base_url}/chat/completions"
        self._headers = {"Authorization": f"Bearer {api_key}"}
        self._think = think
        self._http = http or _http

    def stream(self, system: str, messages: list[dict]) -> Iterator[str]:
        """Yield the answer piece by piece."""
        payload = {
            "model": self.name,
            "messages": [{"role": "system", "content": system}, *messages],
            "max_tokens": MAX_ANSWER_TOKENS,
            "stream": True,
        }
        if not self._think:
            # Reasoning models otherwise think for up to a minute before writing anything.
            payload["chat_template_kwargs"] = {"enable_thinking": False}
        deadline = time.monotonic() + FIRST_TEXT_SECONDS
        answering = False
        for event in self._events(payload):
            for choice in event.get("choices", [])[:1]:
                if text := (choice.get("delta") or {}).get("content"):
                    answering = True
                    yield text
            if not answering and time.monotonic() > deadline:
                raise LLMError(
                    f"No text after {FIRST_TEXT_SECONDS} seconds",
                    f"The model {self.name} was too slow to answer. Choose a faster one, or turn off thinking.",
                )

    def _events(self, payload: dict) -> Iterator[dict]:
        """POST and yield each server-sent event. Retries once, only before any output."""
        for attempt in (1, 2):
            try:
                with self._http.stream("POST", self._url, headers=self._headers, json=payload) as response:
                    status = response.status_code
                    if status == 200:
                        for line in response.iter_lines():
                            data = line[5:].strip() if line.startswith("data:") else ""
                            if data == "[DONE]":
                                return
                            if data:
                                yield json.loads(data)
                        return
                    response.read()
                    if attempt == 1 and status == 400 and "chat_template_kwargs" in payload:
                        # Some models do not know this option.
                        payload = {k: v for k, v in payload.items() if k != "chat_template_kwargs"}
                        continue
                    if attempt == 2 or status not in RETRY_STATUSES:
                        raise LLMError(f"HTTP {status}: {response.text[:300]}", _advice(status, self.name))
            except httpx.ConnectError as error:
                if attempt == 2:
                    raise LLMError(f"Connection failed: {error}") from error
            except httpx.TimeoutException as error:
                raise LLMError(
                    f"Timed out: {error}", f"The model {self.name} was too slow to answer. Choose a faster one."
                ) from error
            except (httpx.HTTPError, json.JSONDecodeError) as error:
                raise LLMError(f"{type(error).__name__}: {error}") from error
            time.sleep(0.8)


def list_models(base_url: str, api_key: str, http: httpx.Client | None = None) -> list[str]:
    """Names of the models on offer, or an empty list when they cannot be fetched."""
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    try:
        response = (http or _http).get(f"{base_url}/models", headers=headers, timeout=5)
        response.raise_for_status()
        return sorted(m["id"] for m in response.json()["data"])
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as error:
        log.warning("Could not list models: %s", error)
        return []
