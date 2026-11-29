"""Metadata-only usage records. Never include prompts, responses, or credentials."""
import json
import logging
from contextlib import contextmanager
from datetime import datetime, timezone
from time import perf_counter

logger = logging.getLogger(__name__)
PREFIX = "GEMINI_USAGE "


class Usage:
    def __init__(self, operation: str, model: str):
        self.record = {"operation": operation, "model": model, "input_tokens": None,
                       "output_tokens": None, "thought_tokens": None,
                       "cached_tokens": None, "total_tokens": None, "model_requests": None}

    def response(self, response):
        metadata = getattr(response, "usage_metadata", None)
        if metadata is None:
            return
        for name, field in [("input_tokens", "prompt_token_count"),
                            ("output_tokens", "candidates_token_count"),
                            ("thought_tokens", "thoughts_token_count"),
                            ("cached_tokens", "cached_content_token_count"),
                            ("total_tokens", "total_token_count")]:
            value = getattr(metadata, field, None)
            if isinstance(value, int):
                self.record[name] = value

    def chat(self, usage):
        # Pydantic AI aggregates usage across the model's tool-call rounds.
        self.record.update(input_tokens=usage.input_tokens, output_tokens=usage.output_tokens,
                           total_tokens=usage.total_tokens, model_requests=usage.requests)


@contextmanager
def track_usage(operation: str, model: str):
    usage = Usage(operation, model)
    started = perf_counter()
    status, error_type, status_code = "ok", None, None
    try:
        yield usage
    except BaseException as exc:
        status, error_type = "error", type(exc).__name__
        code = getattr(exc, "status_code", None) or getattr(exc, "code", None)
        status_code = code if isinstance(code, int) else None
        raise
    finally:
        record = {**usage.record, "timestamp": datetime.now(timezone.utc).isoformat(),
                  "status": status, "error_type": error_type, "status_code": status_code,
                  "duration_ms": round((perf_counter() - started) * 1000)}
        # Monitoring must never prevent a reply if logging is unavailable.
        try:
            logger.info("%s%s", PREFIX, json.dumps(record))
        except Exception:
            pass
