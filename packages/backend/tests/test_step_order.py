from types import SimpleNamespace
from app.serializers import serialize_project


def test_completed_step_keeps_planned_position_in_project_response():
    def step(index, status):
        return SimpleNamespace(id=index, title=f'Step {index}', description='', order_index=index,
                               status=status, intended_start=None, intended_end=None, dependencies=[], tasks=[])
    project = SimpleNamespace(id=1, title='Test', category='Technology', description='', idea='Demo',
                              goal='', plan_start=None, complete_in=None, status='active',
                              steps=[step(2, 'todo'), step(3, 'todo'), step(1, 'done')], milestones=[])
    result = serialize_project(project)
    assert [s.order_index for s in result.steps] == [1, 2, 3]
    assert result.steps[0].status == 'done'
    assert [s.order_index for s in project.steps] == [2, 3, 1]
