from app import react


def test_chat_explicitly_uses_stella_key(monkeypatch):
    seen = {}
    monkeypatch.setenv('GOOGLE_API_KEY', 'unrelated-key')
    monkeypatch.setattr(react, 'GEMINI_API_KEY', 'stella-test-key')
    client = object()
    monkeypatch.setattr(react, 'get_chat_client', lambda: client)

    def provider(**kwargs):
        seen.update(kwargs)
        return object()

    class FakeAgent:
        def __init__(self, *args, **kwargs):
            pass

        def tool(self, function):
            return function

        tool_plain = tool

    monkeypatch.setattr(react, 'GoogleProvider', provider)
    monkeypatch.setattr(react, 'GoogleModel', lambda *args, **kwargs: object())
    monkeypatch.setattr(react, 'Agent', FakeAgent)
    react.build_agent('test instructions')
    assert seen == {'client': client}
