# Agent checks

Run automated tests from `packages/agent`, with its virtual environment active:

```powershell
python -m pytest
```

These tests use mocks and fake credentials. Pydantic AI live model requests are
disabled. `pytest.ini` sets the import path and excludes `manual/`.
Fixtures remain in `packages/agent/fixtures/`.

- `test_prompts.py`, `test_plan_validation.py`: prompt context and plan validation.
- `test_credentials.py`, `test_step_scoping.py`: credentials and project boundaries.
- `test_web.py`, `test_tool_contracts.py`: mocked tool behavior and response shapes.
- `test_reliability.py`: bounded requests, streaming, cancellation, usage failures.
- `test_usage.py`: usage logs and monitor parsing.

- `test_history.py`: native message round trips, including tool-call/result IDs.

## Manual checks (consume API quota)

These are exploratory scripts, not automated acceptance tests. Run explicitly
from `packages/agent` with real service configuration:

```powershell
python -m tests.manual.check_tools
python -m tests.manual.check_react
python -m tests.manual.check_react_step4
```

`check_tools` calls an agent at localhost:8001. This requires a manually running
agent or an explicitly published port; Compose normally keeps that port internal.
The React checks call Gemini directly and may use SerpAPI and the backend.
They assume project/step ID 1 exists; adjust their sample context for your database.
SQLite decision search returns no semantic matches. Printed tool expectations
are observations to verify, not guarantees about model behavior.
