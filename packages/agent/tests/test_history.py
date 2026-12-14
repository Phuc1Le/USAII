from pydantic_ai.messages import (
    ModelRequest,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
    SystemPromptPart,
)

from app.history import deserialize_turn, serialize_turn, prepare_turn_for_replay


def test_tool_exchange_survives_storage():
    original = [
        ModelRequest(
            parts=[
                UserPromptPart(
                    content="What did we decide about storage?"
                )
            ]
        ),
        ModelResponse(
            parts=[
                ToolCallPart(
                    tool_name="query_decisions",
                    args={"query": "storage"},
                    tool_call_id="call-1",
                )
            ]
        ),
        ModelRequest(
            parts=[
                ToolReturnPart(
                    tool_name="query_decisions",
                    content={
                        "hits": [{"content": "Use PostgreSQL"}]
                    },
                    tool_call_id="call-1",
                )
            ]
        ),
        ModelResponse(
            parts=[
                TextPart(content="You chose PostgreSQL.")
            ]
        ),
    ]

    payload = serialize_turn(original)
    restored = deserialize_turn(payload)

    assert isinstance(payload, str)
    assert len(restored) == 4

    call = restored[1].parts[0]
    result = restored[2].parts[0]

    assert isinstance(call, ToolCallPart)
    assert isinstance(result, ToolReturnPart)
    assert call.tool_call_id == result.tool_call_id == "call-1"
    assert call.args == {"query": "storage"}
    assert result.content["hits"][0]["content"] == "Use PostgreSQL"
    assert restored[3].parts[0].content == "You chose PostgreSQL."

    # Verify that serialization preserves the stored representation.
    assert serialize_turn(restored) == payload

    # Replay preparation must preserve tool-call/result pairs and their IDs.
    prepared = prepare_turn_for_replay(payload)
    assert serialize_turn(prepared) == payload


def test_replay_removes_old_instructions_without_changing_storage():
    original = [
        ModelRequest(
            parts=[
                SystemPromptPart(content="Current step status: todo"),
                UserPromptPart(content="What should I do next?"),
            ],
            instructions="Old project context",
        ),
        ModelResponse(
            parts=[TextPart(content="Start building the API.")]
        ),
    ]
    payload = serialize_turn(original)

    prepared = prepare_turn_for_replay(payload)

    assert len(prepared) == 2
    assert isinstance(prepared[0], ModelRequest)
    assert len(prepared[0].parts) == 1
    assert isinstance(prepared[0].parts[0], UserPromptPart)
    assert prepared[0].instructions is None
    assert isinstance(prepared[1], ModelResponse)
    assert isinstance(prepared[1].parts[0], TextPart)
    assert prepared[1].parts[0].content == "Start building the API."

    # Preparing a replay must not rewrite the saved record.
    stored = deserialize_turn(payload)
    assert isinstance(stored[0], ModelRequest)
    assert isinstance(stored[0].parts[0], SystemPromptPart)
    assert stored[0].instructions == "Old project context"
