"""Chat streaming: SSE framing and persistence of the assistant turn."""

import pytest
import json
import httpx
from contextlib import contextmanager
from app import main, models
from app.database import session_scope


def native_event(answer='A reply\n'):
    return {
        'type': 'native_turn',
        'format_version': 1,
        'messages_json': json.dumps([
            {'kind': 'request', 'parts': [{'part_kind': 'user-prompt', 'content': 'Hello'}]},
            {'kind': 'response', 'parts': [{'part_kind': 'text', 'content': answer}]},
        ]),
    }


def sse(event):
    return f'data: {json.dumps(event)}\n\n'


def test_native_history_is_session_scoped_ordered_and_loaded_in_one_query(client, session_id, project_payload, monkeypatch):
    from sqlalchemy import event

    other_project = client.post('/api/v1/projects', json=project_payload).json()
    other_session = client.post('/api/v1/chat/sessions', json={
        'project_id': other_project['id'], 'scope_type': 'project',
    }).json()['id']
    with session_scope() as db:
        for request_id in ('old', 'middle', 'latest'):
            main.crud.save_native_turn(db, int(session_id), request_id, native_event(request_id)['messages_json'])
        main.crud.save_native_turn(db, int(other_session), 'foreign', native_event('foreign')['messages_json'])
        db.commit()

    statements = []
    def capture(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    with session_scope() as db:
        bind = db.get_bind()
        event.listen(bind, 'before_cursor_execute', capture)
        try:
            turns = main.crud.get_recent_native_turns(db, int(session_id), limit=2)
            loaded = [(t.id, t.request_id, t.format_version, t.messages_json) for t in turns]
        finally:
            event.remove(bind, 'before_cursor_execute', capture)
    assert len(statements) == 1
    assert [row[1] for row in loaded] == ['middle', 'latest']
    assert loaded[0][0] < loaded[1][0]

    @contextmanager
    def fake_stream(*args, **kwargs):
        forwarded = kwargs['json']['native_turns']
        assert [json.loads(t['messages_json'])[-1]['parts'][0]['content'] for t in forwarded] == ['old', 'middle', 'latest']
        assert all(t['format_version'] == 1 for t in forwarded)
        yield httpx.Response(200, request=httpx.Request('POST', 'http://agent/chat'),
                             text='data: {"error":"Test stops after checking transport"}\n\n')
    monkeypatch.setattr(main, 'USE_MOCK_AGENT', False)
    monkeypatch.setattr(main.httpx, 'stream', fake_stream)
    response = client.post(f'/api/v1/chat/sessions/{session_id}/messages', json={'content': 'Next question'})
    assert 'Test stops after checking transport' in response.text


def test_request_replay_does_not_duplicate_messages(client, session_id):
    url = f'/api/v1/chat/sessions/{session_id}/messages'
    body = {'content': 'Hello', 'request_id': 'retry-test'}
    first = client.post(url, json=body)
    second = client.post(url, json=body)
    assert first.text == second.text
    with session_scope() as db:
        assert db.query(models.ChatMessage).filter_by(session_id=int(session_id)).count() == 2
    assert client.post(url, json={**body, 'content': 'Different'}).status_code == 409


def test_in_progress_request_and_other_owner_cannot_start_duplicate(client, session_id):
    with session_scope() as db:
        db.add(models.ChatRequestReceipt(session_id=int(session_id), request_id='pending', content='Hello'))
        db.commit()
    url = f'/api/v1/chat/sessions/{session_id}/messages'
    body = {'content': 'Hello', 'request_id': 'pending'}
    assert client.post(url, json=body).status_code == 409
    assert client.post(url, json=body, headers={'X-User-Id': 'another-user'}).status_code == 404
    with session_scope() as db:
        assert db.query(models.ChatMessage).filter_by(session_id=int(session_id)).count() == 0


def test_fragmented_decision_and_tool_events_stay_out_of_saved_answer(client, session_id, monkeypatch):
    events = [
        {'content': 'Hello'},
        {'type': 'tool_start', 'call_id': 'a', 'name': 'web_search'},
        {'content': ' world\nDE'},
        {'type': 'tool_end', 'call_id': 'a', 'name': 'web_search', 'status': 'error'},
        {'content': 'CISION: Use Postgres\nNext'},
        native_event('Hello world\nDECISION: Use Postgres\nNext'),
    ]
    @contextmanager
    def fake_stream(*args, **kwargs):
        body = ''.join(f'data: {json.dumps(event)}\n\n' for event in events)
        yield httpx.Response(200, request=httpx.Request('POST', 'http://agent/chat'),
                             text=body + 'data: [DONE]\n\n')

    monkeypatch.setattr(main, 'USE_MOCK_AGENT', False)
    monkeypatch.setattr(main.httpx, 'stream', fake_stream)
    monkeypatch.setattr(main, '_embed_decision_in_background', lambda *_: None)
    url = f'/api/v1/chat/sessions/{session_id}/messages'
    body = {'content': 'Hello', 'request_id': 'native-replay'}
    response = client.post(url, json=body)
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
        turn = db.query(models.NativeChatTurn).filter_by(session_id=int(session_id)).one()
        assert turn.messages_json == events[-1]['messages_json']
        assert turn.request_id == body['request_id']
        assert turn.format_version == 1

    def unexpected_call(*args, **kwargs):
        pytest.fail('A replay must not call the agent again')
    monkeypatch.setattr(main.httpx, 'stream', unexpected_call)
    assert client.post(url, json=body).text == response.text
    assert 'native_turn' not in response.text
    with session_scope() as db:
        assert db.query(models.ChatMessage).filter_by(session_id=int(session_id)).count() == 2
        assert db.query(models.NativeChatTurn).filter_by(session_id=int(session_id)).count() == 1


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
                             text='data: {"content":"A reply\\n"}\n\n' + sse(native_event()) + ending)

    monkeypatch.setattr(main, 'USE_MOCK_AGENT', False)
    monkeypatch.setattr(main.httpx, 'stream', fake_stream)
    response = client.post(f'/api/v1/chat/sessions/{session_id}/messages', json={'content': 'Hello'})
    assert ('data: [DONE]' in response.text) == success
    assert ('"error"' in response.text) != success
    with session_scope() as db:
        replies = db.query(models.ChatMessage).filter_by(session_id=int(session_id), role='assistant').all()
        assert len(replies) == int(success)
        assert db.query(models.NativeChatTurn).filter_by(session_id=int(session_id)).count() == int(success)


@pytest.mark.parametrize('case', ['missing', 'duplicate', 'version', 'malformed', 'empty', 'no_answer', 'write_failure'])
def test_invalid_or_unsaved_native_turn_does_not_commit_answer_or_decisions(client, session_id, monkeypatch, case):
    event = native_event()
    if case == 'version':
        event['format_version'] = 2
    if case == 'malformed':
        event['messages_json'] = 'invalid JSON'
    if case == 'empty':
        event['messages_json'] = '[]'
    native = '' if case == 'missing' else sse(event)
    if case == 'duplicate':
        native += sse(event)
    answer = 'DECISION: Use Postgres\n' if case == 'no_answer' else 'Answer\nDECISION: Use Postgres\n'

    @contextmanager
    def fake_stream(*args, **kwargs):
        yield httpx.Response(200, request=httpx.Request('POST', 'http://agent/chat'),
                             text=sse({'content': answer}) + native + 'data: [DONE]\n\n')

    def fail_write(*args, **kwargs):
        raise RuntimeError('Simulated database failure after flushing answer and decision')

    monkeypatch.setattr(main, 'USE_MOCK_AGENT', False)
    monkeypatch.setattr(main.httpx, 'stream', fake_stream)
    embedded = []
    monkeypatch.setattr(main, '_embed_decision_in_background', embedded.append)
    if case == 'write_failure':
        monkeypatch.setattr(main.crud, 'save_native_turn', fail_write)
    response = client.post(f'/api/v1/chat/sessions/{session_id}/messages', json={'content': 'Hello'})
    assert '"error"' in response.text
    assert 'data: [DONE]' not in response.text
    assert 'native_turn' not in response.text
    assert embedded == []
    with session_scope() as db:
        assert db.query(models.ChatMessage).filter_by(session_id=int(session_id), role='assistant').count() == 0
        assert db.query(models.NativeChatTurn).filter_by(session_id=int(session_id)).count() == 0
        project_id = db.get(models.ChatSession, int(session_id)).project_id
        assert db.query(models.Decision).filter_by(project_id=project_id, content='Use Postgres').count() == 0
