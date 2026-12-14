"""History replay through the real chat route, using only a local model double."""
import json

import pytest
from fastapi.testclient import TestClient
from pydantic_ai.messages import ModelRequest, ModelResponse, TextPart, ToolCallPart, ToolReturnPart, UserPromptPart
from pydantic_ai.models.test import TestModel

from app import main, react
from app.history import deserialize_turn, estimate_history_tokens, prepare_turn_for_replay, select_recent_history, serialize_turn


@pytest.fixture
def chat_client(monkeypatch):
    snapshots = []
    tool_calls = []

    class RecordingModel(TestModel):
        def _request(self, messages, model_settings, model_request_parameters):
            snapshots.append(deserialize_turn(serialize_turn(messages)))
            return super()._request(messages, model_settings, model_request_parameters)

    model = RecordingModel(call_tools=['query_decisions'], custom_output_text='You chose PostgreSQL.')
    monkeypatch.setattr(react, 'GoogleModel', lambda *args, **kwargs: model)
    monkeypatch.setattr(react, 'GoogleProvider', lambda **kwargs: None)
    monkeypatch.setattr(react, 'get_chat_client', lambda: None)

    async def query_decisions(project_id, query):
        tool_calls.append(project_id)
        return {'hits': [{'content': 'Use PostgreSQL'}]}

    monkeypatch.setattr(react.tools, 'query_decisions', query_decisions)
    with TestClient(main.app) as client:
        yield client, snapshots, tool_calls


def request_body(**changes):
    body = dict(session_id='1', project_id='7', scope_type='project',
                project_context={'idea': 'OLDER_PROJECT_CONTEXT', 'goal': 'Demo', 'steps': []},
                history=[], new_message='What database did we choose?')
    body.update(changes)
    return body


def native_from(response):
    assert response.status_code == 200, response.text
    assert response.text.endswith('data: [DONE]\n\n'), response.text
    events = [json.loads(line[6:]) for line in response.text.splitlines()
              if line.startswith('data: ') and line != 'data: [DONE]']
    turns = [event for event in events if event.get('type') == 'native_turn']
    assert len(turns) == 1
    return {'id': 1, 'format_version': 1, 'messages_json': turns[0]['messages_json']}


def test_followup_reuses_tool_results_with_current_instructions_and_only_saves_new_messages(chat_client):
    client, snapshots, tool_calls = chat_client
    first = native_from(client.post('/agent/chat', json=request_body()))
    assert tool_calls == ['7']
    snapshots.clear()
    second = native_from(client.post('/agent/chat', json=request_body(
        native_turns=[first], new_message='Why does that fit?',
        history=[{'role': 'user', 'content': 'LEGACY_HISTORY_MUST_NOT_BE_DUPLICATED'}],
        project_context={'idea': 'CURRENT_PROJECT_CONTEXT', 'goal': 'Demo', 'steps': []},
    )))
    replay = snapshots[0]
    calls = [p for m in replay for p in m.parts if isinstance(p, ToolCallPart)]
    results = [p for m in replay for p in m.parts if isinstance(p, ToolReturnPart)]
    assert len(calls) == len(results) == 1
    assert calls[0].tool_call_id == results[0].tool_call_id
    assert results[0].content['hits'][0]['content'] == 'Use PostgreSQL'
    assert tool_calls == ['7']  # Reading history does not execute the old call.
    instructions = '\n'.join(m.instructions or '' for m in replay if isinstance(m, ModelRequest))
    assert 'CURRENT_PROJECT_CONTEXT' in instructions
    assert 'OLDER_PROJECT_CONTEXT' not in instructions
    assert 'LEGACY_HISTORY_MUST_NOT_BE_DUPLICATED' not in serialize_turn(replay)
    new_messages = deserialize_turn(second['messages_json'])
    prompts = [p.content for m in new_messages for p in m.parts if isinstance(p, UserPromptPart)]
    assert prompts == ['Why does that fit?']
    assert not any(isinstance(p, (ToolCallPart, ToolReturnPart)) for m in new_messages for p in m.parts)


def test_legacy_history_is_used_only_without_native_turns(chat_client, monkeypatch):
    client, snapshots, _ = chat_client
    first = native_from(client.post('/agent/chat', json=request_body(
        history=[{'role': 'user', 'content': 'LEGACY_MESSAGE'}],
    )))
    assert 'LEGACY_MESSAGE' in serialize_turn(snapshots[0])
    snapshots.clear()
    monkeypatch.setattr(main, 'CHAT_HISTORY_ESTIMATED_TOKEN_BUDGET', 0)
    native_from(client.post('/agent/chat', json=request_body(
        native_turns=[first], new_message='New question',
        history=[{'role': 'user', 'content': 'LEGACY_MESSAGE'}],
    )))
    assert 'LEGACY_MESSAGE' not in serialize_turn(snapshots[0])
    assert 'What database did we choose?' not in serialize_turn(snapshots[0])


def test_corrupt_native_history_returns_controlled_error_without_model_call(chat_client):
    client, snapshots, _ = chat_client
    response = client.post('/agent/chat', json=request_body(
        native_turns=[{'id': 1, 'format_version': 1, 'messages_json': 'broken JSON'}],
    ))
    assert response.status_code == 502
    assert response.json()['detail'] == 'Saved chat history could not be restored.'
    assert snapshots == []


def test_selection_keeps_a_contiguous_suffix_in_order_and_handles_budget_edges():
    def payload(text):
        return serialize_turn([ModelRequest(parts=[UserPromptPart(content=text)]),
                               ModelResponse(parts=[TextPart(content=text)])])
    old, middle, newest = [payload(text) for text in ('old', 'middle', 'newest')]
    expected = prepare_turn_for_replay(middle) + prepare_turn_for_replay(newest)
    budget = estimate_history_tokens(expected)
    assert serialize_turn(select_recent_history([old, middle, newest], max_estimated_tokens=budget)) == serialize_turn(expected)
    large = payload('large ' * 1000)
    assert serialize_turn(select_recent_history([old, large, newest], max_estimated_tokens=budget)) == serialize_turn(prepare_turn_for_replay(newest))
    assert select_recent_history([old, large], max_estimated_tokens=budget) == []
    assert select_recent_history([], max_estimated_tokens=budget) == []
    assert select_recent_history([newest], max_estimated_tokens=0) == []
    with pytest.raises(ValueError):
        select_recent_history([newest], max_estimated_tokens=-1)
