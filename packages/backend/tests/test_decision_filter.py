import pytest
from app.chat_stream import DecisionLineFilter


@pytest.mark.parametrize('text,expected', [
    ('Hello world', 'Hello world'),
    ('Hello\nDECISION: Use Postgres\nNext', 'Hello\nNext'),
    ('  > **dEcIsIoN : private\r\nNext', 'Next'),
    ('DECISION: hidden without newline', ''),
    ('Decision making is useful.\n', 'Decision making is useful.\n'),
    ('DEC', 'DEC'),
    ('decision   ', 'decision   '),
    ('\n  \n- List item\n', '\n  \n- List item\n'),
    ('An inline DECISION: stays visible.', 'An inline DECISION: stays visible.'),
    ('DECISION: one\nDECISION: two\nDone', 'Done'),
])
def test_all_chunk_boundaries(text, expected):
    for split in range(len(text) + 1):
        stream = DecisionLineFilter()
        assert stream.feed(text[:split]) + stream.feed(text[split:]) + stream.finish() == expected
    stream = DecisionLineFilter()
    assert ''.join(stream.feed(char) for char in text) + stream.finish() == expected


def test_ordinary_text_does_not_wait_for_newline():
    stream = DecisionLineFilter()
    assert stream.feed('Hello') == 'Hello'
    assert stream.feed(' world') == ' world'


def test_ambiguous_prefix_is_held_until_resolved():
    stream = DecisionLineFilter()
    assert stream.feed('DEC') == ''
    assert stream.feed('ISION') == ''
    assert stream.feed(': private') == ''
    assert stream.feed('\nNext') == 'Next'
    assert stream.finish() == ''
