"""Lazy task generation, including the concurrency guard."""

import pytest
from sqlalchemy.exc import IntegrityError

from app import crud, schemas
from app.database import session_scope


def test_step_response_preserves_task_order_when_database_rows_are_reordered():
    from types import SimpleNamespace
    from app.serializers import serialize_step

    tasks = [SimpleNamespace(id=i + 1, title=f'Task {i + 1}', detail='',
                            status='done' if i < 2 else 'todo', order_index=i)
             for i in range(5)]
    step = SimpleNamespace(id=1, title='Step', description='', order_index=1, status='todo',
                           intended_start=None, intended_end=None, dependencies=[],
                           tasks=tasks[2:] + tasks[:2])
    result = serialize_step(step)
    assert [t.id for t in result.tasks] == ['1', '2', '3', '4', '5']
    assert [t.status for t in result.tasks] == ['done', 'done', 'todo', 'todo', 'todo']


@pytest.fixture
def step_id(client, project_payload):
    project = client.post("/api/v1/projects", json=project_payload).json()
    return project["steps"][0]["id"]


def test_tasks_are_generated_once_then_reused(client, step_id, monkeypatch):
    calls = {"n": 0}
    from app import agent_client

    real_generate_tasks = agent_client.generate_tasks

    def counting(step, project_idea, **context):
        calls["n"] += 1
        return real_generate_tasks(step, project_idea, **context)

    monkeypatch.setattr(agent_client, "generate_tasks", counting)

    first = client.get(f"/api/v1/steps/{step_id}/tasks").json()
    second = client.get(f"/api/v1/steps/{step_id}/tasks").json()

    assert calls["n"] == 1, "the agent must only be called when a step has no tasks yet"
    assert [t["id"] for t in first] == [t["id"] for t in second]


def test_duplicate_task_order_is_rejected(client, step_id):
    """Regression: two concurrent readers both inserted a full set of tasks.

    The check-then-write in GET /steps/{id}/tasks cannot prevent that on its own,
    so uq_tasks_step_order makes the losing insert fail at the database level.
    """
    client.get(f"/api/v1/steps/{step_id}/tasks")  # first set lands

    subtasks = [schemas.SubTask(title="Duplicate", detail="same order_index as an existing task")]
    with session_scope() as db:
        with pytest.raises(IntegrityError):
            crud.create_tasks_for_step(db, step_id, subtasks)


def test_tasks_for_missing_step_is_404(client):
    assert client.get("/api/v1/steps/999999/tasks").status_code == 404


def test_task_status_can_be_updated(client, step_id):
    task = client.get(f"/api/v1/steps/{step_id}/tasks").json()[0]
    res = client.patch(f"/api/v1/tasks/{task['id']}", json={"status": "done"})
    assert res.status_code == 200
    assert res.json()["status"] == "done"


def test_task_generation_receives_goal_dates_and_only_own_decisions(client, project_payload, monkeypatch):
    import httpx
    from app import agent_client
    project = client.post('/api/v1/projects', json=project_payload).json()
    other = client.post('/api/v1/projects', json=project_payload).json()
    with session_scope() as db:
        crud.save_decision(db, int(project['id']), 'Use SQLite for the demo')
        crud.save_decision(db, int(other['id']), 'Unrelated private choice')
    sent = {}
    def post(path, *, json):
        assert path == '/agent/tasks'
        sent.update(json)
        return httpx.Response(200, json={'tasks': [{'title': 'Build', 'detail': 'Implement the feature'}]})
    monkeypatch.setattr(agent_client, 'USE_MOCK_AGENT', False)
    monkeypatch.setattr(agent_client, '_post', post)
    step = project['steps'][0]
    response = client.get(f"/api/v1/steps/{step['id']}/tasks")
    assert response.status_code == 200, response.text
    assert sent['project_goal'] == project['goal']
    assert sent['intended_start'] == step['intended_start']
    assert sent['intended_end'] == step['intended_end']
    assert 'Use SQLite for the demo' in sent['decisions']
    assert 'Unrelated private choice' not in sent['decisions']
