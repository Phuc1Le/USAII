from datetime import date
import pytest
from pydantic import ValidationError
from app.schemas import PlanResponse


def valid_plan():
    return dict(steps=[dict(title="Build", description="Demo", order_index=1,
        intended_start="2026-11-03", intended_end="2026-11-05", depends_on=[])],
        milestones=[dict(title="Ready", after_step_index=1)])


@pytest.mark.parametrize("problem", ["empty", "date", "reversed", "duplicate", "self", "missing", "repeated", "milestone", "blank"])
def test_invalid_plans_are_rejected(problem):
    data = valid_plan()
    step = data['steps'][0]
    if problem == 'empty': data['steps'] = []
    elif problem == 'date': step['intended_start'] = '2026-02-30'
    elif problem == 'reversed': step['intended_end'] = '2026-11-01'
    elif problem == 'duplicate': data['steps'].append(step.copy())
    elif problem == 'self': step['depends_on'] = [1]
    elif problem == 'missing': step['depends_on'] = [99]
    elif problem == 'repeated': step['depends_on'] = [1, 1]
    elif problem == 'milestone': data['milestones'][0]['after_step_index'] = 99
    elif problem == 'blank': step['title'] = ' '
    with pytest.raises(ValidationError): PlanResponse(**data)


def test_valid_plan_and_requested_window():
    plan = PlanResponse(**valid_plan())
    plan.validate_window(3, date(2026, 11, 3))
    with pytest.raises(ValueError): plan.validate_window(2, date(2026, 11, 3))
    with pytest.raises(ValueError): plan.validate_window(1, date(2026, 11, 3))
