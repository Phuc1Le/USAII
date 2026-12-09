"""Offline contracts for all four registered tools; no provider calls."""
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from app import react, tools


@pytest.fixture
def mock_http(monkeypatch):
    original = httpx.AsyncClient
    monkeypatch.setattr(tools, 'BACKEND_URL', 'http://backend.test')
    monkeypatch.setattr(tools, 'INTERNAL_API_TOKEN', 'test-internal')
    monkeypatch.setattr(tools, 'SERP_API_KEY', 'test-serp')

    def install(handler):
        monkeypatch.setattr(tools.httpx, 'AsyncClient', lambda **kwargs: original(
            **kwargs, transport=httpx.MockTransport(handler)))
    return install


@pytest.mark.asyncio
@pytest.mark.parametrize('name', ['web_search', 'retrieve_step', 'retrieve_milestones', 'query_decisions'])
async def test_successful_tool_http_contract(mock_http, name):
    def handler(request):
        if name == 'web_search':
            assert request.url.host == 'serpapi.com'
            assert request.url.params['q'] == 'FastAPI docs'
            assert request.url.params['api_key'] == 'test-serp'
            assert request.url.params['num'] == '1'
            assert 'X-Internal-Token' not in request.headers
            return httpx.Response(200, json={'organic_results': [
                {'title': 'FastAPI', 'link': 'https://fastapi.tiangolo.com', 'snippet': 'Docs'},
                {'title': 'Extra', 'link': 'https://example.com'}]})
        assert request.headers['X-Internal-Token'] == 'test-internal'
        assert request.url.params['project_id'] == '7'
        if name == 'retrieve_step':
            assert request.url.path == '/internal/steps/9'
            return httpx.Response(200, json=dict(title='Build', description='API', status='todo',
                intended_start=None, intended_end=None, tasks=[dict(title='Implement', detail='Routes', status='todo')]))
        if name == 'retrieve_milestones':
            assert request.url.path == '/internal/milestones'
            return httpx.Response(200, json=[dict(title='Ready', achieved_at=None)])
        assert request.url.path == '/internal/decisions/search'
        assert request.url.params['query'] == 'database'
        assert request.url.params['limit'] == '2'
        return httpx.Response(200, json=[dict(id='4', content='Use PostgreSQL', created_at='2026-11-05', score=0.9)])

    mock_http(handler)
    if name == 'web_search':
        result = await tools.web_search('FastAPI docs', 1)
        assert len(result.results) == 1 and result.results[0].title == 'FastAPI'
    elif name == 'retrieve_step':
        result = await tools.retrieve_step('9', project_id='7')
        assert result.tasks[0].title == 'Implement'
    elif name == 'retrieve_milestones':
        result = await tools.retrieve_milestones('7')
        assert result[0].title == 'Ready'
    else:
        result = await tools.query_decisions('7', 'database', 2)
        assert result.hits[0].score == 0.9


@pytest.mark.asyncio
@pytest.mark.parametrize('name,args,kwargs', [
    ('web_search', ['docs'], {}), ('retrieve_step', ['9'], {'project_id': '7'}),
    ('retrieve_milestones', ['7'], {}), ('query_decisions', ['7', 'database'], {}),
])
@pytest.mark.parametrize('status', [401, 429, 500])
async def test_http_errors_are_not_silently_empty(mock_http, name, args, kwargs, status):
    mock_http(lambda request: httpx.Response(status, json={'detail': 'failed'}))
    with pytest.raises(httpx.HTTPStatusError):
        await getattr(tools, name)(*args, **kwargs)


@pytest.mark.asyncio
async def test_web_search_requires_its_own_key(monkeypatch):
    monkeypatch.setattr(tools, 'SERP_API_KEY', '')
    with pytest.raises(tools.ToolUnavailableError, match='not configured'):
        await tools.web_search('docs')


@pytest.mark.asyncio
async def test_all_four_registered_wrappers_forward_context(monkeypatch):
    registered = {}
    class FakeAgent:
        def __init__(self, *args, **kwargs): pass
        def tool(self, function):
            registered[function.__name__] = function
            return function
        tool_plain = tool

    monkeypatch.setattr(react, 'GEMINI_API_KEY', 'fake-key')
    monkeypatch.setattr(react, 'get_chat_client', lambda: object())
    monkeypatch.setattr(react, 'GoogleProvider', lambda **kwargs: object())
    monkeypatch.setattr(react, 'GoogleModel', lambda *args, **kwargs: object())
    monkeypatch.setattr(react, 'Agent', FakeAgent)
    mocks = {name: AsyncMock() for name in ['web_search', 'retrieve_step', 'retrieve_milestones', 'query_decisions']}
    for name, mock in mocks.items(): monkeypatch.setattr(tools, name, mock)
    react.build_agent('test')
    assert set(registered) == set(mocks)
    ctx = SimpleNamespace(deps=react.ChatDeps(project_id='7'))
    await registered['web_search']('docs', 2)
    await registered['retrieve_step'](ctx, '9')
    await registered['retrieve_milestones'](ctx)
    await registered['query_decisions'](ctx, 'database')
    mocks['web_search'].assert_awaited_once_with('docs', 2)
    mocks['retrieve_step'].assert_awaited_once_with('9', project_id='7')
    mocks['retrieve_milestones'].assert_awaited_once_with('7')
    mocks['query_decisions'].assert_awaited_once_with('7', 'database')
