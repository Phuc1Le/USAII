from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from app import react, tools


@pytest.mark.asyncio
async def test_step_tool_uses_project_from_context(monkeypatch):
    registered = {}

    class FakeAgent:
        def __init__(self, *args, **kwargs):
            pass

        def tool(self, function):
            registered[function.__name__] = function
            return function

        tool_plain = tool

    monkeypatch.setattr(react, 'GEMINI_API_KEY', 'test-key')
    monkeypatch.setattr(react, 'get_chat_client', lambda: object())
    monkeypatch.setattr(react, 'Agent', FakeAgent)
    monkeypatch.setattr(react, 'GoogleProvider', lambda **kwargs: object())
    monkeypatch.setattr(react, 'GoogleModel', lambda *args, **kwargs: object())
    retrieve = AsyncMock()
    monkeypatch.setattr(tools, 'retrieve_step', retrieve)
    react.build_agent('test')
    await registered['retrieve_step'](SimpleNamespace(deps=react.ChatDeps(project_id='7')), '99')
    retrieve.assert_awaited_once_with('99', project_id='7')


@pytest.mark.asyncio
async def test_step_http_request_carries_scope_and_rejects_foreign_step(monkeypatch):
    def handler(request):
        assert request.url.path == '/internal/steps/99'
        assert request.url.params['project_id'] == '7'
        assert request.headers['X-Internal-Token'] == 'test-token'
        return httpx.Response(404, json={'detail': 'Step not found'})

    original = httpx.AsyncClient
    monkeypatch.setattr(tools, 'INTERNAL_API_TOKEN', 'test-token')
    monkeypatch.setattr(tools.httpx, 'AsyncClient', lambda **kwargs: original(
        **kwargs, transport=httpx.MockTransport(handler),
    ))
    with pytest.raises(httpx.HTTPStatusError) as error:
        await tools.retrieve_step('99', project_id='7')
    assert error.value.response.status_code == 404
