"""Chat streaming: SSE framing and persistence of the assistant turn."""

import pytest
import json
import httpx
from contextlib import contextmanager
from app import main, models
from app.database import session_scope


def test_fragmented_decision_and_tool_events_stay_out_of_saved_answer(client, session_id, monkeypatch):
    events = [
        {'content': 'Hello'},
        {'type': 'tool_start', 'call_id': 'a', 'name': 'web_search'},
        {'content': ' world\nDE'},
        {'type': 'tool_end', 'call_id': 'a', 'name': 'web_search', 'status': 'error'},
        {'content': 'CISION: Use Postgres\nNext'},
    ]
    @contextmanager
    def fake_stream(*args, **kwargs):
        body = ''.join(f'data: {json.dumps(event)}\n\n' for event in events)
        yield httpx.Response(200, request=httpx.Request('POST', 'http://agent/chat'),
                             text=body + 'data: [DONE]\n\n')

    monkeypatch.setattr(main, 'USE_MOCK_AGENT', False)
    monkeypatch.setattr(main.httpx, 'stream', fake_stream)
    monkeypatch.setattr(main, '_embed_decision_in_background', lambda *_: None)
    response = client.post(f'/api/v1/chat/sessions/{session_id}/messages', json={'content': 'Hello'})
    output = [json.loads(line[6:]) for line in response.text.splitlines()
              if line.startswith('data: ') and line != 'data: [DONE]']
    assert output[0] == {'content': 'Hello'}
    assert ''.join(event.get('content', '') for event in output) == 'Hello world\nNext'
    assert [event for event in output if event.get('type')] == [events[1], events[3]]
    assert {'decision': True} in output
    assert response.text.endswith('data: [DONE]\n\n')
    with session_scope() as db:
        reply = db.query(models.ChatMessage).filter_by(session_id=int(session_id), role='assistant').one()
        assert reply.content == 'Hello world\nNext'
        project_id = db.query(models.ChatSession).filter_by(id=int(session_id)).one().project_id
        assert db.query(models.Decision).filter_by(project_id=project_id, content='Use Postgres').count() == 1


@pytest.fixture
def session_id(client, project_payload):
    project = client.post("/api/v1/projects", json=project_payload).json()
    res = client.post(
        "/api/v1/chat/sessions",
        json={"project_id": project["id"], "scope_type": "project"},
    )
    assert res.status_code == 200, res.text
    return res.json()["id"]


def test_send_message_streams_sse_and_terminates(client, session_id):
    res = client.post(
        f"/api/v1/chat/sessions/{session_id}/messages",
        json={"content": "What should I do first?"},
    )
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/event-stream")

    body = res.text
    assert body.startswith("data: ")
    # the literal terminator the frontend and the backend's own parser both rely on
    assert body.endswith("data: [DONE]\n\n")


def test_both_turns_are_persisted(client, session_id):
    client.post(
        f"/api/v1/chat/sessions/{session_id}/messages",
        json={"content": "Hello there"},
    )

    session = client.post(
        "/api/v1/chat/sessions",
        json={
            "project_id": client.get("/api/v1/projects").json()[-1]["id"],
            "scope_type": "project",
        },
    ).json()
    assert session["id"] == session_id, "opening the same scope must reuse the session"

    roles = [m["role"] for m in session["messages"]]
    assert roles == ["user", "assistant"]
    assert session["messages"][0]["content"] == "Hello there"
    assert session["messages"][1]["content"], "the assistant turn must not be saved empty"


def test_message_to_missing_session_is_404(client):
    res = client.post("/api/v1/chat/sessions/999999/messages", json={"content": "hi"})
    assert res.status_code == 404


@pytest.mark.parametrize('ending,success', [
    ('data: {"error":"Quota exhausted"}\n\n', False),
    ('', False),
    ('data: [DONE]\n\n', True),
])
def test_real_stream_only_persists_completed_answers(client, session_id, monkeypatch, ending, success):
    @contextmanager
    def fake_stream(*args, **kwargs):
        steps = kwargs['json']['project_context']['steps']
        assert steps and all(isinstance(step['id'], str) and step['id'] for step in steps)
        yield httpx.Response(200, request=httpx.Request('POST', 'http://agent/chat'),
                             text='data: {"content":"A reply\\n"}\n\n' + ending)

    monkeypatch.setattr(main, 'USE_MOCK_AGENT', False)
    monkeypatch.setattr(main.httpx, 'stream', fake_stream)
    response = client.post(f'/api/v1/chat/sessions/{session_id}/messages', json={'content': 'Hello'})
    assert ('data: [DONE]' in response.text) == success
    assert ('"error"' in response.text) != success
    with session_scope() as db:
        replies = db.query(models.ChatMessage).filter_by(session_id=int(session_id), role='assistant').all()
        assert len(replies) == int(success)
