import logging
from collections.abc import Iterator
from typing import TypeVar

from fastapi import HTTPException
from google.genai import types
from pydantic import BaseModel

from app.config import EMBEDDING_MODEL, GEMINI_MODEL
from app.reliability import get_client, ai_error
from app.usage import track_usage


logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)



def json_call(prompt: str, response_schema: type[T]) -> T:
    try:
        with track_usage(response_schema.__name__, GEMINI_MODEL) as usage:
            response = get_client().models.generate_content(
                model=GEMINI_MODEL,
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=response_schema,
                ),
            )

            usage.response(response)
            parsed = getattr(response, "parsed", None)
            if isinstance(parsed, response_schema):
                return parsed
            if parsed is not None:
                return response_schema.model_validate(parsed)

            text = getattr(response, "text", None)
            if not text:
                raise ValueError("Gemini returned an empty JSON response")
            return response_schema.model_validate_json(text)
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Gemini JSON call failed")
        raise ai_error(exc) from exc


def stream_text(
    contents: list[types.Content],
    *,
    system_instruction: str | None = None,
) -> Iterator[str]:
    try:
        with track_usage("stream", GEMINI_MODEL) as usage:
            stream = get_client().models.generate_content_stream(
                model=GEMINI_MODEL,
                contents=contents,
                config=types.GenerateContentConfig(system_instruction=system_instruction),
            )
            for chunk in stream:
                usage.response(chunk)
                text = getattr(chunk, "text", None)
                if text:
                    yield text
    except Exception as exc:
        logger.exception("Gemini stream failed")
        raise ai_error(exc) from exc


def embed_text(text: str) -> list[float]:
    try:
        with track_usage("embedding", EMBEDDING_MODEL) as usage:
            response = get_client().models.embed_content(
                model=EMBEDDING_MODEL,
                contents=text,
            )
            usage.response(response)
            return list(response.embeddings[0].values)
    except Exception as exc:
        raise ai_error(exc) from exc
