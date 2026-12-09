"""Serialization of native agent messages
for server-side storage."""

from pydantic_ai.messages import (
    ModelMessage,
    ModelMessagesTypeAdapter,
)


def serialize_turn(messages: list[ModelMessage]) -> str:
    """Convert one turn's native messages into JSON text."""
    return ModelMessagesTypeAdapter.dump_json(messages).decode("utf-8")


def deserialize_turn(payload: str) -> list[ModelMessage]:
    """Validate stored JSON and restore native message objects."""
    return ModelMessagesTypeAdapter.validate_json(payload)
