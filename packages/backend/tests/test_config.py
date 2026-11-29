"""Configuration checks that never read real credentials or connect to a DB."""
from pathlib import Path
import runpy

import dotenv
from sqlalchemy.engine import make_url


def load_config(monkeypatch, values):
    monkeypatch.setattr('os.environ', values.copy())
    monkeypatch.setattr(dotenv, 'load_dotenv', lambda *args, **kwargs: None)
    return runpy.run_path(str(Path(__file__).parents[1] / 'app' / 'config.py'))


def test_docker_credentials_override_local_url_and_escape_password(monkeypatch):
    password = 'test:p@ss/word%?#'
    config = load_config(monkeypatch, {
        'DATABASE_URL': 'sqlite:///local.db',
        'POSTGRES_HOST': 'postgres',
        'POSTGRES_PASSWORD': password,
        'POSTGRES_USER': 'demo',
        'POSTGRES_DB': 'stella',
    })
    url = make_url(config['DATABASE_URL'])
    assert (url.host, url.port, url.username, url.database) == ('postgres', 5432, 'demo', 'stella')
    assert url.password == password


def test_local_database_url_without_docker_host(monkeypatch):
    config = load_config(monkeypatch, {'DATABASE_URL': 'sqlite:///local.db'})
    assert config['DATABASE_URL'] == 'sqlite:///local.db'


def test_local_config_precedes_root_and_neither_overrides_process(monkeypatch):
    monkeypatch.setattr('os.environ', {})
    calls = []
    monkeypatch.setattr(dotenv, 'load_dotenv', lambda path, **kwargs: calls.append((path, kwargs)))
    config_path = Path(__file__).parents[1] / 'app' / 'config.py'
    runpy.run_path(str(config_path))
    assert [path for path, _ in calls] == [
        config_path.resolve().parents[1] / '.env',
        config_path.resolve().parents[3] / '.env',
    ]
    assert all(not kwargs.get('override', False) for _, kwargs in calls)
