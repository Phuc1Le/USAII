import pytest
from fastapi import HTTPException
from app import crud


@pytest.fixture
def progress(client, project_payload):
    project = client.post('/api/v1/projects', json=project_payload).json()
    milestone = project['milestones'][0]
    tasks = client.get(f"/api/v1/steps/{milestone['step_id']}/tasks").json()
    return project['id'], milestone, tasks


def test_last_task_and_reopening_persist_progress(client, progress):
    project_id, milestone, tasks = progress
    for task in tasks:
        assert client.patch(f"/api/v1/tasks/{task['id']}", json={'status': 'done'}).status_code == 200
    saved = client.get(f'/api/v1/projects/{project_id}').json()
    assert saved['milestones'][0]['achieved_at'] is not None
    step_id = milestone['step_id']
    assert client.patch(f'/api/v1/steps/{step_id}', json={'status': 'done'}).status_code == 200
    assert client.patch(f"/api/v1/tasks/{tasks[-1]['id']}", json={'status': 'todo'}).status_code == 200
    saved = client.get(f'/api/v1/projects/{project_id}').json()
    assert saved['milestones'][0]['achieved_at'] is None
    assert next(s for s in saved['steps'] if s['id'] == step_id)['status'] == 'in_progress'


def test_manual_milestone_toggle_is_preserved_on_completed_step(client, progress):
    project_id, milestone, _ = progress
    client.patch(f"/api/v1/steps/{milestone['step_id']}", json={'status': 'done'})
    client.patch(f"/api/v1/milestones/{milestone['id']}", json={'achieved': False})
    saved = client.get(f'/api/v1/projects/{project_id}').json()
    assert saved['milestones'][0]['achieved_at'] is None
    assert next(s for s in saved['steps'] if s['id'] == milestone['step_id'])['status'] == 'done'


@pytest.mark.parametrize('resource', ['step', 'task'])
def test_related_progress_rolls_back_on_failure(client, progress, monkeypatch, resource):
    project_id, milestone, tasks = progress
    before = client.get(f'/api/v1/projects/{project_id}').json()
    original = crud._set_step_milestones

    def fail(*args):
        original(*args)
        raise HTTPException(503, 'Injected milestone save failure')

    monkeypatch.setattr(crud, '_set_step_milestones', fail)
    path = f"/api/v1/steps/{milestone['step_id']}" if resource == 'step' else f"/api/v1/tasks/{tasks[0]['id']}"
    assert client.patch(path, json={'status': 'done'}).status_code == 503
    assert client.get(f'/api/v1/projects/{project_id}').json() == before
