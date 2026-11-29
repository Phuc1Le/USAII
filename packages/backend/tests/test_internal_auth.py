"""The /internal/* routes are agent-only and must not be open to the internet."""

import pytest

from app import main


@pytest.fixture
def project(client, project_payload):
    project = client.post("/api/v1/projects", json=project_payload).json()
    return project


@pytest.fixture
def step_id(project):
    return f"{project['steps'][0]['id']}?project_id={project['id']}"


def test_internal_routes_are_open_when_no_token_is_configured(client, step_id):
    """Local dev keeps working without extra setup — startup logs a warning instead."""
    assert main.INTERNAL_API_TOKEN == ""
    assert client.get(f"/internal/steps/{step_id}").status_code == 200


def test_internal_routes_reject_a_missing_token(client, step_id, monkeypatch):
    monkeypatch.setattr(main, "INTERNAL_API_TOKEN", "s3cret")
    res = client.get(f"/internal/steps/{step_id}")
    assert res.status_code == 403


def test_internal_routes_reject_a_wrong_token(client, step_id, monkeypatch):
    monkeypatch.setattr(main, "INTERNAL_API_TOKEN", "s3cret")
    res = client.get(f"/internal/steps/{step_id}", headers={"X-Internal-Token": "guess"})
    assert res.status_code == 403


def test_internal_routes_accept_the_right_token(client, step_id, monkeypatch):
    monkeypatch.setattr(main, "INTERNAL_API_TOKEN", "s3cret")
    res = client.get(f"/internal/steps/{step_id}", headers={"X-Internal-Token": "s3cret"})
    assert res.status_code == 200


def test_public_routes_are_unaffected_by_the_token(client, monkeypatch):
    monkeypatch.setattr(main, "INTERNAL_API_TOKEN", "s3cret")
    assert client.get("/api/v1/projects").status_code == 200


def test_internal_step_requires_matching_project_even_with_token(client, project, project_payload, monkeypatch):
    other = client.post('/api/v1/projects', json=project_payload, headers={'X-User-Id': 'other-step-owner'}).json()
    monkeypatch.setattr(main, 'INTERNAL_API_TOKEN', 's3cret')
    headers = {'X-Internal-Token': 's3cret'}
    step = project['steps'][0]['id']
    url = f'/internal/steps/{step}'
    assert client.get(url, params={'project_id': project['id']}, headers=headers).status_code == 200
    rejected = client.get(url, params={'project_id': other['id']}, headers=headers)
    missing = client.get('/internal/steps/999999', params={'project_id': other['id']}, headers=headers)
    assert rejected.status_code == missing.status_code == 404
    assert rejected.json() == missing.json()
    assert client.get(url, headers=headers).status_code == 422
