"""One bounded request policy for generation, embeddings, and chat models."""
from functools import lru_cache

import httpx
from fastapi import HTTPException
from google import genai
from google.genai import types

from app.config import GEMINI_API_KEY

MODEL_TIMEOUT_SECONDS = 20
CHAT_TIMEOUT_SECONDS = 150
# Worst normal model request: 3 x 20s plus a few seconds of backoff.
# Backend requests wait 90s; decision-search tools wait 100s.


def http_options() -> types.HttpOptions:
    return types.HttpOptions(
        timeout=MODEL_TIMEOUT_SECONDS * 1000,
        retry_options=types.HttpRetryOptions(
            attempts=3, initial_delay=1, max_delay=2, exp_base=2, jitter=0.5,
            http_status_codes=[408, 429, 500, 502, 503, 504],
        ),
    )


@lru_cache(maxsize=1)
def get_client() -> genai.Client:
    if not GEMINI_API_KEY:
        raise RuntimeError('GEMINI_API_KEY is required')
    return genai.Client(api_key=GEMINI_API_KEY, http_options=http_options())


@lru_cache(maxsize=1)
def get_chat_client() -> genai.Client:
    if not GEMINI_API_KEY:
        raise RuntimeError('GEMINI_API_KEY is required')
    options = http_options()
    # Chat reasoning needs more time per attempt. The entire tool loop remains
    # bounded by CHAT_TIMEOUT_SECONDS, below the backend's 180s relay timeout.
    options.timeout = 60_000
    options.retry_options.attempts = 2
    return genai.Client(api_key=GEMINI_API_KEY, http_options=options)


def ai_error(exc: Exception) -> HTTPException:
    """Keep provider credentials and raw response bodies out of client errors."""
    status = getattr(exc, 'status_code', None) or getattr(exc, 'code', None)
    if status == 429:
        return HTTPException(429, 'The AI service has reached a rate or quota limit. Please try again later or check the API quota.')
    if status in (401, 403):
        # A provider credential failure is not a user-session 401.
        return HTTPException(502, 'Gemini authentication failed. Check the configured API key and its permissions.')
    if status == 404:
        return HTTPException(502, 'The configured Gemini model was not found or is unavailable to this API key.')
    if status in (408, 504) or isinstance(exc, (httpx.TimeoutException, TimeoutError)):
        return HTTPException(504, 'The AI service took too long to respond. Please try again.')
    if isinstance(exc, httpx.TransportError) or (isinstance(status, int) and status >= 500):
        return HTTPException(503, 'The AI service is temporarily unavailable. Please try again shortly.')
    return HTTPException(502, 'The AI service could not return a valid response. Please try again.')
