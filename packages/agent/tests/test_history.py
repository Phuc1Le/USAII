from pydantic_ai.messages import (
    ModelRequest,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)

from app.history import deserialize_turn, serialize_turn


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