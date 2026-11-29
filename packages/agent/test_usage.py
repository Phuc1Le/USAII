import json
import logging
from types import SimpleNamespace

import pytest

from app.usage import PREFIX, track_usage
from monitor_usage import parse_record


def records(caplog):
    return [json.loads(r.message.split(PREFIX, 1)[1]) for r in caplog.records if PREFIX in r.message]


def test_usage_records_metadata_without_content(caplog):
    caplog.set_level(logging.INFO)
    with track_usage("structured", "test-model") as usage:
        usage.response(SimpleNamespace(text="PRIVATE ANSWER", usage_metadata=SimpleNamespace(
            prompt_token_count=10, candidates_token_count=5, thoughts_token_count=3,
            cached_content_token_count=2, total_token_count=18)))
    record = records(caplog)[0]
    assert record['total_tokens'] == 18
    assert record['cached_tokens'] == 2
    assert record['status'] == 'ok'
    assert 'PRIVATE' not in caplog.text


def test_failed_calls_keep_unknown_tokens_and_do_not_leak_errors(caplog):
    caplog.set_level(logging.INFO)
    with pytest.raises(ValueError):
        with track_usage("embedding", "test-model"):
            raise ValueError("PRIVATE KEY")
    record = records(caplog)[0]
    assert record['status'] == 'error'
    assert record['total_tokens'] is None
    assert record['error_type'] == 'ValueError'
    assert 'PRIVATE' not in caplog.text


def test_chat_aggregates_model_rounds(caplog):
    from pydantic_ai.usage import RunUsage
    caplog.set_level(logging.INFO)
    with track_usage("chat", "test-model") as usage:
        usage.chat(RunUsage(input_tokens=30, output_tokens=12, requests=3))
    record = records(caplog)[0]
    assert record['model_requests'] == 3
    assert record['total_tokens'] == 42


def test_monitor_ignores_unrelated_and_malformed_logs():
    assert parse_record('private provider log') is None
    assert parse_record(PREFIX + '{broken') is None
    assert parse_record(PREFIX + '[]') is None
    assert parse_record('agent | INFO ' + PREFIX + '{"status":"ok"}') == {'status': 'ok'}
