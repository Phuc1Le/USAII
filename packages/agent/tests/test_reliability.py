import asyncio
from types import SimpleNamespace
from contextlib import asynccontextmanager

import httpx
import pytest
from fastapi import HTTPException
from google import genai
from pydantic import BaseModel

from app import llm, reliability, react


class Answer(BaseModel):
    value: str


def mock_client(monkeypatch, statuses):
    calls = []

    def handle(request):
        calls.append(request)
        status = statuses[min(len(calls) - 1, len(statuses) - 1)]
        if status != 200:
            return httpx.Response(status, json={'error': {'code': status, 'message': 'private-provider-detail'}})
        return httpx.Response(200, json={'candidates': [{
            'content': {'role': 'model', 'parts': [{'text': '{"value":"ok"}'}]},
            'finishReason': 'STOP',
        }]})

    options = reliability.http_options()
    options.retry_options.initial_delay = 0.001
    options.retry_options.max_delay = 0.002
    options.retry_options.jitter = 0.001
    options.httpx_client = httpx.Client(transport=httpx.MockTransport(handle))
    client = genai.Client(api_key='fake-test-key', http_options=options)
    monkeypatch.setattr(llm, 'get_client', lambda: client)
    return client, calls


def test_transient_failures_retry_then_succeed(monkeypatch):
    client, calls = mock_client(monkeypatch, [503, 429, 200])
    try:
        assert llm.json_call('test', Answer).value == 'ok'
        assert len(calls) == 3
    finally:
        client.close()


@pytest.mark.parametrize('status,expected,attempts', [(429, 429, 3), (503, 503, 3), (403, 502, 1), (400, 502, 1)])
def test_retry_cap_and_safe_errors(monkeypatch, status, expected, attempts):
    client, calls = mock_client(monkeypatch, [status])
    try:
        with pytest.raises(HTTPException) as failure:
            llm.json_call('test', Answer)
        assert failure.value.status_code == expected
        assert len(calls) == attempts
        assert 'private-provider-detail' not in failure.value.detail
    finally:
        client.close()


def test_explicit_key_and_timeout_options(monkeypatch):
    seen = {}
    monkeypatch.setenv('GOOGLE_API_KEY', 'other-key')
    monkeypatch.setattr(reliability, 'GEMINI_API_KEY', 'stella-key')
    monkeypatch.setattr(reliability.genai, 'Client', lambda **kwargs: seen.update(kwargs) or object())
    reliability.get_client.cache_clear()
    try:
        reliability.get_client()
        assert seen['api_key'] == 'stella-key'
        assert seen['http_options'].timeout == 20000
        assert seen['http_options'].retry_options.attempts == 3
    finally:
        reliability.get_client.cache_clear()


@pytest.mark.asyncio
async def test_chat_total_deadline_cancels_run(monkeypatch):
    cancelled = []

    @asynccontextmanager
    async def run(*args, **kwargs):
        async def events():
            try:
                await asyncio.sleep(10)
                yield None
            finally:
                cancelled.append(True)
        yield events()

    monkeypatch.setattr(react, 'CHAT_TIMEOUT_SECONDS', 0.01)
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as error:
        async for _ in react.stream_chat(SimpleNamespace(run_stream_events=run), 'test', react.ChatDeps('1'), []):
            pass
    assert 'too long' in error.value.detail
    assert cancelled == [True]


def test_timeout_and_connection_errors_are_distinct():
    assert reliability.ai_error(httpx.ReadTimeout('secret')).status_code == 504
    assert reliability.ai_error(httpx.ConnectError('secret')).status_code == 503


@pytest.mark.asyncio
async def test_successful_chat_with_real_library_result_and_usage(caplog):
    import logging
    import json
    from pydantic_ai import Agent
    from pydantic_ai.models.test import TestModel

    caplog.set_level(logging.INFO)
    agent = Agent(TestModel(custom_output_text='Here is your next step.'))
    events = [event async for event in react.stream_chat(agent, 'Help me', react.ChatDeps('1'), [])]
    answer = ''.join(event.get('content', '') for event in events)
    assert answer == 'Here is your next step.'
    from app.history import deserialize_turn
    native = [event for event in events if event.get('type') == 'native_turn']
    assert len(native) == 1
    assert events[-1] == native[0]
    assert native[0]['format_version'] == 1
    restored = deserialize_turn(native[0]['messages_json'])
    assert restored[0].parts[-1].content == 'Help me'
    assert restored[-1].parts[0].content == answer
    records = [json.loads(r.message.split('GEMINI_USAGE ', 1)[1])
               for r in caplog.records if 'GEMINI_USAGE ' in r.message]
    assert records[-1]['status'] == 'ok'
    assert records[-1]['model_requests'] == 1
    assert records[-1]['total_tokens'] is not None


@pytest.mark.asyncio
async def test_usage_monitor_failure_does_not_discard_answer(monkeypatch):
    from pydantic_ai import Agent
    from pydantic_ai.models.test import TestModel
    from app.usage import Usage

    def fail(*args):
        raise TypeError('metadata unavailable')
    monkeypatch.setattr(Usage, 'chat', fail)
    events = [event async for event in react.stream_chat(Agent(TestModel(custom_output_text='Reply')), 'Help', react.ChatDeps('1'), [])]
    answer = ''.join(event.get('content', '') for event in events)
    assert answer == 'Reply'


def test_chat_has_longer_attempts_but_stays_bounded(monkeypatch):
    seen = {}
    monkeypatch.setattr(reliability, 'GEMINI_API_KEY', 'test-key')
    monkeypatch.setattr(reliability.genai, 'Client', lambda **kwargs: seen.update(kwargs) or object())
    reliability.get_chat_client.cache_clear()
    try:
        reliability.get_chat_client()
        options = seen['http_options']
        assert options.timeout == 60_000
        assert options.retry_options.attempts == 2
        assert reliability.CHAT_TIMEOUT_SECONDS == 150
        assert reliability.http_options().timeout == 20_000
    finally:
        reliability.get_chat_client.cache_clear()
