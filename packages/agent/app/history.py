"""Serialization of native agent messages
for server-side storage."""

from dataclasses import replace

from pydantic_ai.messages import (
    ModelMessage,
    ModelMessagesTypeAdapter,
    ModelRequest,
    SystemPromptPart,
)


def serialize_turn(messages: list[ModelMessage]) -> str:
    """Convert one turn's native messages into JSON text."""
    return ModelMessagesTypeAdapter.dump_json(messages).decode("utf-8")


def deserialize_turn(payload: str) -> list[ModelMessage]:
    """Validate stored JSON and restore native message objects."""
    return ModelMessagesTypeAdapter.validate_json(payload)


def prepare_turn_for_replay(payload: str) -> list[ModelMessage]:
    """Restore a saved turn without its old application instructions."""
    messages = deserialize_turn(payload)
    prepared: list[ModelMessage] = []

    for message in messages:
        if isinstance(message, ModelRequest):
            parts = [
                part
                for part in message.parts
                if not isinstance(part, SystemPromptPart)
            ]

            if parts:
                prepared.append(
                    replace(message, parts=parts, instructions=None)
                )
        else:
            prepared.append(message)

    return prepared


def estimate_history_tokens(messages: list[ModelMessage]) -> int:
    """Rough local size estimate, not Gemini's actual token count."""
    if not messages:
        return 0

    size_bytes = len(serialize_turn(messages).encode("utf-8"))
    return (size_bytes + 3) // 4


def select_recent_history(
    turn_payloads: list[str],
    *,
    max_estimated_tokens: int,
) -> list[ModelMessage]:
    """Select a recent sequence of whole turns.
    Input payloads must be ordered oldest to newest.
    """
    if max_estimated_tokens < 0:
        raise ValueError("max_estimated_tokens cannot be negative")

    if max_estimated_tokens == 0:
        return []

    selected: list[ModelMessage] = []

    for payload in reversed(turn_payloads):
        turn = prepare_turn_for_replay(payload)
        candidate = turn + selected
        if estimate_history_tokens(candidate) > max_estimated_tokens:
            break
        selected = candidate
    return selected
