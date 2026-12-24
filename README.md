# Stella

> **Turn a raw idea into a structured, living project plan — with an agent that remembers your progress.**


[Watch the demo on YouTube](https://youtu.be/D0sNLcu132E)

## Why

Most AI assistants can answer questions, but they struggle to guide users through long-term projects.

Planning a campus event, producing a portfolio, or building a prototype often starts with a rough idea. As the project develops, it gets harder to keep track of what was decided, what changed, and what to do next.

We built Stella to explore whether an AI agent could act as a long-term project planning partner—clarifying ideas, generating structured plans, and remembering project context across multiple conversations.

## What Stella Does

Stella guides users from idea to execution in four stages.

1. Clarifies vague ideas through an adaptive interview.
2. Suggests goals with different scopes and time estimates.
3. Turns the selected goal into a roadmap with dated steps and task lists.
4. Answers questions using the current step, saved tasks, and project decisions.

Unlike a traditional chatbot, Stella stores project state so conversations remain grounded in previous decisions instead of starting over every session.

## Core Features

### Roadmap and progress

- Step ranges start at Day 1 and include both endpoints. A seven-day goal
  allows work through Day 7, and a plan can finish early. Older projects show
  the scheduled span calculated from their step dates.
- Open any step from its card or timeline marker. Dependencies guide planning
  without blocking work. The dashboard remembers the expanded step for each
  project across refreshes in the same browser tab.
- Check off tasks without changing their order. Marking a step complete opens
  the next one when available. Milestones are tracked internally for the agent.

### Streaming chat and tool activity

Opening a step chat waits for your first question. The backend supplies the
step and its saved tasks with each message. Pydantic AI streams the answer through the agent and backend to
the browser using Server-Sent Events (SSE). Live tool activity shows running,
completed, failed, or interrupted calls separately from the answer.

| Tool | Purpose |
|------|---------|
| `web_search` | Search external sources using SerpAPI; requires `SERP_API_KEY` |
| `retrieve_step` | Read step details within the current project |
| `query_decisions` | Search existing project decisions; this does not save new decisions |
| `retrieve_milestones` | Read project milestone progress |

Expected tool outages return a failure result to the model so it can explain
the limitation and continue. Unexpected errors still fail the run. The live
status indicators disappear when you leave the chat. Completed turns retain
the underlying tool calls and results on the server.

The backend filters `DECISION:` lines incrementally, including markers split
across text chunks. It retains the original output for decision extraction and
saves the visible answer after successful agent completion. Failed or interrupted
turns do not save a partial assistant answer; the user message may already be saved.
An unanswered chat offers an explicit retry action. Task updates do not restart
an active chat stream.

### Planning and project context

- **Idea Clarification** — Agent detects vagueness and asks targeted questions to hone your vision
- **Goal Suggestion** — Proposes 3–5 goals scaled by ambition with clear scope definitions
- **Plan Generation** — Creates ordered steps with timelines, milestones, and concrete tasks
- **Focused Chat** — Chat with the agent grounded in your specific project context and plan
- **Agent Tools** — During chat the agent can look up its own milestones, step details, past decisions, and the web instead of guessing
- **Project Memory** — Agent retains your project's plan and decisions for consistent, contextual help
- **Accounts** — Start using Stella immediately with no sign-up; register later and the work you already did comes with you

## How It Works

Stella is a full-stack application built as three independently deployable services:

| Service | Port | Tech stack |
|---------|------|---------|
| **Frontend** | 5173 | React + TypeScript UI |
| **Backend API** | 8000 | FastAPI server, Pydantic, SQLAlchemy |
| **Agent Service** | 8001 | Pydantic AI, Gemini, FastAPI |

**Data Store:** SQLite by default, PostgreSQL in Docker — the same Alembic migrations run on both
**Styling:** CSS with responsive design
**Real-time Chat:** Server-Sent Events (SSE) for streaming agent responses

### Decoupled Services

We separated the frontend, backend, and AI agent into independent services.

This keeps business logic isolated from prompting logic, allows the agent to evolve independently, and makes replacing the underlying LLM straightforward.

### Persistent Project Memory

Stella stores project decisions separately from chat messages. The agent can
search decisions within the current project and use summaries from earlier
steps. For follow-up questions in the same chat, it can also reuse prior tool
results without repeating the original calls.

### Accounts and Access

Every visitor gets an anonymous account on their first request, so nothing is gated behind a sign-up form. Registering attaches an email and password to that same account, which is why the projects made before signing up are still there afterwards.

Once an account has a password it can only be reached with a signed token — the anonymous identifier stops working for it, so signing up never leaves a way in that skips the password. Every project route is scoped to its owner, and routes addressed by an id check ownership through the project they belong to.

## What I Learned

Building Stella taught me that most of the complexity wasn't prompting the LLM—it was managing application state around it.

The original hackathon project was built as a team. Subsequent polish focuses on
a reliable local demo and learning agent workflows: project-scoped tools,
decision retrieval, cross-step context, graceful tool failures, streaming,
usage monitoring, and application-state consistency. Future learning work includes
a fixed evaluation dataset for plan quality and tool selection. This repository
is a hackathon demo, not a production deployment template.

### Chat reliability and history

- **Chat retry protection:** an optional, session-scoped `request_id` and durable
  receipt prevent repeat execution of the same request. Completed responses are
  replayed; running or uncertain requests, and IDs reused with different content,
  return 409. Ownership is checked before replay. The browser reuses pending IDs
  within the mounted chat panel, but does not retain them across reloads. This
  does not cover project creation, clients without IDs, or exactly-once billing.
- **Native conversation storage:** serialization helpers preserve Pydantic AI
  messages, including tool calls, results, and their matching IDs. A new
  `native_chat_turns` table stores each completed run separately from visible
  chat messages. The agent sends an internal `native_turn` SSE event; the backend
  consumes it without forwarding it to the browser. The visible answer,
  extracted decisions, and native turn are saved in one transaction. The user
  message and request receipt are handled separately. Mock chat bypasses native
  history storage.
- **Conversation replay** — The backend fetches up to 20 completed turns from
  the current chat in one query. The agent selects the most recent complete
  turns that fit an estimated 4,000-token history budget. It keeps tool calls
  paired with their results and replaces old instructions with current project
  context. Chats without saved native turns use text history. The budget
  applies only to replayed history and uses a local estimate of token count.
- **Agent tests** live under
  `packages/agent/tests/`, with live API scripts isolated in `tests/manual/` and
  excluded from pytest collection. Automated tests use fake credentials and
  block Pydantic AI model requests.

## Prerequisites

- **Python** 3.12 (matches Docker; the pinned PostgreSQL driver does not provide a Windows Python 3.14 wheel)
- **Node.js** 22.12 or newer (Docker uses Node 22)
- **Gemini API key** — required for the agent
- **Docker** — optional, only for the Docker route below

## Running with Docker (recommended)

```bash
cp .env.example .env
# edit .env: set POSTGRES_PASSWORD and add your GEMINI_API_KEY
# optionally add SERP_API_KEY for web search
# set USE_MOCK_AGENT=false for real AI
docker compose --profile ai up -d --build
```

- Frontend: http://localhost:5173
- Backend: http://localhost:8000
- Agent: internal only at `http://agent:8001` (not published to the host)

Start Docker Desktop before running Compose. In PowerShell, use
`Copy-Item .env.example .env` for the initial copy; do not overwrite an existing
configured `.env`. Choose a `GEMINI_MODEL` available to your API key; the example
value is a configuration default, not a guarantee of account access.

To start an already-built demo without rebuilding images:

```bash
docker compose --profile ai up -d --no-build
```

This requires existing images and does not copy local source edits into them.
Compose can still apply changed environment settings when recreating containers.

After code changes, rebuild the affected services (a restart alone does not copy
new source into these images):

```bash
docker compose --profile ai up -d --build agent backend frontend
```

Rebuild the agent and backend together so they agree on chat history and
planning dates. The backend runs database migrations on startup.

Refresh the browser after rebuilding. For a local smoke test:

1. Choose a goal and check the roadmap against its duration. Open a later
   step before finishing the first, then refresh and verify it stays open.
2. Open a step chat. It waits for your question and includes saved tasks
   automatically when you send it. Check that the answer arrives incrementally.
3. Ask for a web search and watch the tool status, then the answer.
4. Confirm a project decision; when saved, its marker should be hidden from chat.
5. Check off a task and reload. Verify the task stays checked, reopen the chat,
   and ask a follow-up about the decision without repeating it.

These live AI checks consume quota; mock mode does not exercise real tool selection.

For mock mode, leave `USE_MOCK_AGENT=true` and run `docker compose up -d --build`
without the AI profile. No Gemini key is needed. The optional database admin UI
uses `--profile admin`, `PGADMIN_EMAIL`, and `PGADMIN_PASSWORD`; it opens at
http://localhost:5050. In pgAdmin, connect to host `postgres`, port `5432`.

Compose owns service addresses and passes only the settings each service needs.
`POSTGRES_PASSWORD` is the single password used by the backend and database.
Host database clients use `localhost:5433`; containers use `postgres:5432`.
Changing this variable does not change a password already stored in `pgdata`:
update that database account deliberately rather than deleting the volume.
Published ports bind to localhost for this local demo setup.

This route gives you PostgreSQL, which the manual route does not — decision search needs pgvector and returns nothing on SQLite.

Stop with:

```bash
docker compose --profile ai down
```

## Running manually

Use Python 3.12 for both virtual environments (`python --version` to check;
on Windows, use `py -3.12 -m venv .venv` if multiple versions are installed).

### 1. Install dependencies

```bash
# from the repo root
cp .env.example .env
# edit .env and add your GEMINI_API_KEY
```

The example already uses these manual-run addresses (Compose overrides them):

```dotenv
DATABASE_URL=sqlite:///./app.db
AGENT_URL=http://localhost:8001
BACKEND_URL=http://localhost:8000
```

To run Python locally against the Docker database instead of SQLite, set
`POSTGRES_HOST=localhost` and `POSTGRES_PORT=5433` in the root `.env`.
The backend then uses `POSTGRES_USER`, `POSTGRES_PASSWORD`, and `POSTGRES_DB`
and ignores `DATABASE_URL`. Start the database with `docker compose up -d postgres`.
Unset `POSTGRES_HOST` to return to SQLite. Compose always sets its own host/port.

Set `USE_MOCK_AGENT=false` to use Gemini, or leave it `true` for mock responses.

**Backend**

```bash
# from the repo root
python -m venv .venv

# macOS / Linux
source .venv/bin/activate
# Windows
.venv\Scripts\activate

pip install -r packages/backend/requirements-dev.txt
```

**Agent** (separate environment)

```bash
cd packages/agent
python -m venv .venv

# macOS / Linux
source .venv/bin/activate
# Windows
.venv\Scripts\activate

pip install -r requirements.txt
```

**Frontend**

```bash
cd packages/frontend
npm install
```

### 2. Run the three services

Activate the root `.venv` for the backend and `packages/agent/.venv` for the
agent in their respective terminals before starting each service.

One terminal each, started in this order — the backend calls the agent, and the frontend calls the backend.

**Terminal 1 — Agent** (`packages/agent`)
```bash
uvicorn app.main:app --reload --port 8001
```

**Terminal 2 — Backend** (`packages/backend`)
```bash
uvicorn app.main:app --reload --port 8000
```

Database migrations run automatically on startup; there is no separate migration step.

**Terminal 3 — Frontend** (`packages/frontend`)
```bash
npm run dev
```

Then open **http://localhost:5173**.

Set `USE_MOCK_AGENT=true` to run the backend and frontend without the agent at all — every LLM call returns a canned response, which is enough to work on the UI without spending quota.

### 3. Environment variables

For a hosted frontend, set `VITE_API_BASE_URL=https://api.example.com/api/v1`
in the root `.env` or your build environment. This public URL is used for both
normal requests and chat streaming. Add the frontend's origin (for example,
`https://stella.example.com`) to the backend's `ALLOWED_ORIGINS`.

Vite reads the root `.env` and exposes only `VITE_*` settings to browser code;
never give secrets that prefix. The API URL is baked in at build time, so rebuild
after changing it (`docker compose build frontend` for Docker, then recreate the
frontend container). Direct Docker builds accept `--build-arg VITE_API_BASE_URL=...`.
Without a value, Vite development uses `http://localhost:8000/api/v1` and
production builds use `/api/v1` on the frontend origin. That same-origin setup
requires a reverse proxy routing `/api/v1` to the backend; Vite preview does not
provide that proxy. Compose explicitly supplies localhost for the local demo.

Shared settings and credentials belong in the root `.env`; start from
`.env.example`. Both Python services load settings in this order:
**process environment > service-local `.env` > root `.env` > code defaults**.
Keep service-local files only for intentional local overrides, not copied keys.
Docker injects explicit settings and excludes `.env` files from image builds.

Use `GEMINI_API_KEY` for both structured generation and chat. `GOOGLE_API_KEY`
does not override it. Keep `JWT_SECRET`, `INTERNAL_API_TOKEN`, the database
password, and the optional pgAdmin password separate. No secrets belong in the
frontend. Blank application secrets are supported only for local development;
set them before exposing the API beyond this machine.

| Variable | Default | Purpose |
|----------|---------|---------|
| `GEMINI_API_KEY` | *required* | API key for Gemini |
| `GEMINI_MODEL` | `gemini-3.6-flash` | Model used for every text call |
| `EMBEDDING_MODEL` | `gemini-embedding-001` | Model used for decision embeddings |
| `DATABASE_URL` | `sqlite:///./app.db` | Local-process database URL; Docker builds its URL from `POSTGRES_*` |
| `AGENT_URL` | `http://localhost:8001` | Where the backend reaches the agent |
| `BACKEND_URL` | `http://localhost:8000` | Where the agent reaches the backend, for its tools |
| `USE_MOCK_AGENT` | `false` | Return canned responses instead of calling Gemini |
| `JWT_SECRET` | *dev key* | Signs login tokens. **Set this before deploying** — the fallback is public |
| `JWT_EXPIRE_MINUTES` | `10080` (7 days) | How long a login lasts |
| `INTERNAL_API_TOKEN` | *empty* | Shared secret for `/internal/*`. Empty leaves those routes open; **set before deploying** |
| `ALLOWED_ORIGINS` | localhost dev ports | Comma-separated browser origins allowed to call the backend |
| `SERP_API_KEY` | *empty* | Optional; only the agent's `web_search` tool needs it |
| `CLARITY_THRESHOLD` | `0.7` | Score above which an idea is considered clear enough to plan |
| `CHAT_SUMMARY_TRIGGER` | `6` | Messages before chat summarization starts |
| `CHAT_SUMMARY_KEEP` | `3` | Recent messages left out of the summary |
| `CHAT_SUMMARY_RE_EVERY` | `2` | Re-summarize every N messages after that |
| `DECISION_SEARCH_MIN_SCORE` | `0.5` | Similarity cutoff for decision search |

The backend logs a warning at startup for each of `JWT_SECRET` and `INTERNAL_API_TOKEN` that is unset. Generate either with:

```bash
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

## Tests

Dashboard progress is saved before it is shown as complete. Checking the last
task achieves the step's milestone; explicitly completing the step saves its
status and milestone together. Unchecking a task reopens a completed step and
clears its milestone. Milestone markers are no longer shown on the timeline. The dashboard
reloads saved progress on entry and after edits, and offers a refresh if a save
or reload fails.

Frontend interaction tests: `cd packages/frontend` then `npm test`.

```bash
cd packages/backend
pip install -r requirements-dev.txt
python -m pytest                  # projects, tasks, chat, auth, ownership, streaming filters
```

They run against a throwaway SQLite database with `USE_MOCK_AGENT`, so they need no Gemini key and cost nothing. Alembic migrations are applied to that database on startup, which means the migrations are covered too.

```bash
cd packages/agent
python -m pytest                 # automated agent tests in tests/
```

Live checks are separated into `packages/agent/tests/manual/` and are not collected
by pytest. They consume API quota. See [agent test instructions](packages/agent/tests/README.md)
for commands and service requirements. Automated tests use fake credentials and mocks.

## API Documentation

### Backend API
- **Route:** `http://localhost:8000/docs`
- **File:** [contracts/openapi.yaml](contracts/openapi.yaml)

### Agent API

Generation and embeddings allow at most three attempts with a 20-second
per-attempt timeout. Chat uses a separate client with at most two attempts and
a 60-second per-attempt timeout. Both retry HTTP 408, 429, 500, 502, 503, and 504
with short exponential backoff. Invalid credentials and malformed requests
are not retried. Rate/quota limits may persist after retries; the app does not
assume a particular quota-reset time.

Backend JSON calls allow 90 seconds, decision-search tools allow 100 seconds,
and a complete chat agent run has a 150-second deadline (the backend chat relay
allows 180 seconds). The backend does not retry entire agent requests. Provider
authentication errors become 502 responses rather than user-session 401s;
quota, timeout, and temporary-availability errors remain distinguishable.

The agent's step-retrieval tool takes the project ID from its chat context,
not model arguments. Its backend request is
`GET /internal/steps/{step_id}?project_id={project_id}` with `X-Internal-Token`.
A step outside that project returns the same 404 as a missing step.

Project creation saves the project, clarification decisions, steps, dependencies,
and milestones in one transaction. Persistence failures roll back the entire
plan; decision embeddings are scheduled only after commit. This does not provide
request idempotency if a successful response is lost and the client resubmits.
- **Route:** `http://localhost:8001/docs`
- **File:** [contracts/agent_api.yaml](contracts/agent_api.yaml)


## Watching Gemini usage during a demo run

Put `GEMINI_API_KEY` in the existing root `.env` and set `USE_MOCK_AGENT=false`.
Do not prefix the key with `VITE_`. Rebuild the agent to include usage logging:

```powershell
cd D:\USAII
docker compose --profile ai up -d --build
```

In a second PowerShell terminal, start the standard-library-only monitor:

```powershell
.\.venv\Scripts\python.exe packages/agent/monitor_usage.py --output logs/gemini-usage.jsonl
```

Then use http://localhost:5173. The monitor prints operation/model, elapsed time,
reported tokens, error type/status code, and running totals after each completed
operation. It does not call Gemini or consume quota. Ctrl+C stops only the monitor.
If your root virtual environment is unavailable, use `py` instead of its Python path.

- Default: watch new records only. `--since 1h` includes the last hour of retained Docker logs.
- The output file is optional and appends metadata only; `logs/` is gitignored.
- Totals reset each monitor launch. Replaying a lookback into the same file creates duplicate records.
- Restart the monitor after recreating the agent container. It needs Docker Desktop running.
- Planning, clarity, goals, tasks, summaries, embeddings, and chat use the instrumented client paths.
- Counts are application operations, not HTTP attempts; SDK retries are not counted separately.
  Successful chat records include the number of model rounds in `model_requests`.
- Tokens are reported metadata, not estimated usage. Missing metadata is shown as unknown;
  a failed chat can have consumed tokens before failing. Embeddings may not report token counts.
- Cached tokens are included in input tokens; do not add them again. Gemini's direct total
  includes reported thinking tokens; chat totals use Pydantic AI's aggregate input/output accounting.
- Only this running app is monitored, not other apps using the key. This is not an exact bill,
  remaining-quota display, or spending limit. Check Google AI Studio for account usage and billing.
- The monitor saves no keys, prompts, generated content, or raw provider error messages.

Suggested live check: create a project, generate tasks, update completion, reload,
and ask a chat question. Check the monitor for failures as you go.
