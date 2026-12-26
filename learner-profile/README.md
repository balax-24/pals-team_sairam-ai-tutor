# Student Learning Profile and Course Knowledge Base

Team 1 work by **Team Sairam**, Sri Sairam Engineering College: Balaharish S (Lead) and Pavithra M. Mentor: Mr. Gopal.

It keeps a map of each course (concepts and what must be learned first) and a learning profile for each student (mastery, weak areas and preferences). Other teams read the profile through an API and send results back to it.

## For partner teams

You can use these files without running anything:

| You need | File |
|---|---|
| Web App Development: 15 concepts and their prerequisites | [cs301_web_app_dev.json](datasets/courses/cs301_web_app_dev.json) |
| React and mobile: 10 concepts and their prerequisites | [cs302_react_mobile_dev.json](datasets/courses/cs302_react_mobile_dev.json) |
| 25 made-up students with learning history | [synthetic_25_students.json](datasets/cohorts/synthetic_25_students.json) |
| Format for sending results to us | [learning_event.schema.json](contracts/schemas/learning_event.schema.json) |
| Format of a course map | [course_concept_dag.schema.json](contracts/schemas/course_concept_dag.schema.json) |

With the API running, the two main calls are:

| Call | Purpose |
|---|---|
| `GET /api/v1/students/{id}/context-bundle?course_id=CS301_WAD&view=tutor` | A student's preferences, mastery for each concept, weak areas and recent history |
| `POST /api/v1/events` | Send a quiz, tutor or diagnostic result. Use `TEAM_2_SVCE` or `TEAM_3_KCG` as `source_team` |

Send your team's key with every call, in the `X-API-Key` header. Ask Team Sairam for it. See [Access keys](#access-keys).

When a student had help, add `"evidence": {"assisted": true}` to the event. The result is kept in the history but does not change mastery. The response says `"counted": false`.

The AI tutor in this repo is a working example of both calls: see [learner_profile.py](../backend/app/ai_tutor/learner_profile.py).

If a student is not enrolled in the course you ask for, the first call returns the course they are enrolled in. Check `student.course_id` in the reply.

## Access keys

Each team has its own key, so a key can be replaced or removed without affecting the others.

| Key in `.env` | For | Can do |
|---|---|---|
| `INSTRUCTOR_API_KEY` | Team Sairam and instructors | Everything. Also opens the portal |
| `PARTNER_KCG_API_KEY` | KCG | Read courses and learner profiles, add students, and send results as `TEAM_3_KCG` |
| `PARTNER_SVCE_API_KEY` | SVCE | The same, sending results as `TEAM_2_SVCE` |
| `TUTOR_API_KEY` | The AI tutor in this repo | The same as SVCE, because Tandem marks the results |

To switch keys on:

1. Copy `.env.example` to `.env`.
2. Make a different key for each team with `python -c "import secrets; print(secrets.token_urlsafe(32))"`, and put it in `.env`.
3. Put the tutor's key in `backend/.env` too, as `LEARNER_PROFILE_KEY`.
4. Restart the API. To let other computers connect, add `--host 0.0.0.0` to the start command.

**With no keys set, only your own computer can use the API.** Requests from anywhere else are refused.

Send each key privately, and only to the team it belongs to. Over the internet, use HTTPS, because a key sent over plain HTTP can be read on the way.

## How results change mastery

- **One failed try is weak evidence.** A student at 60% who fails one coding exercise goes to about 45%. Three failures in a row bring them to about 24%, and passing afterwards brings them back up.
- **Tests and projects count more** than practice checks.
- **Forgetting is included.** Mastery fades while a concept is not practised, and the profile shows this at the next result. After a long break, one failure can look like a bigger drop.

The strength of a failure is `FAILURE_WEIGHT`, set to the same value in the [Python](services/profile-api-py/app/services/rust_client.py) and [Rust](services/knowledge-engine-rs/src/pabkt.rs) versions. After changing it, delete `services/profile-api-py/data` to rebuild the sample students. This also deletes any results saved there.

## Run it

You need **Python 3.12+**, and **Node.js** for the portal. The commands are for Windows PowerShell. Start each step in this folder (`learner-profile`).

### 1. Profile API

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install fastapi "uvicorn[standard]" pydantic-settings "sqlalchemy[asyncio]" aiosqlite httpx redis python-multipart pypdf
cd services\profile-api-py
..\..\.venv\Scripts\python -m uvicorn app.main:app --port 8010
```

The first start creates a local database with both courses and the 25 students. Try it at http://localhost:8010/docs.

Only your own computer can use it until you set up [access keys](#access-keys).

### 2. Portal

In a second window:

```powershell
cd services\learning-portal-ts
npm install
npm run dev
```

Open http://localhost:3000. If the API uses keys, the portal asks for the instructor key and keeps it until you close the tab or sign out.

### 3. AI agents (optional)

This service supports the study coach and study plan features:

```powershell
cd services\ai-agents-py
..\..\.venv\Scripts\python -m uvicorn app.main:app --port 8012
```

### 4. Rust engine (optional)

The API has a built-in Python version of the calculations and uses it when the engine is off. To run the engine, install [Rust](https://rustup.rs) and `protoc`, then:

```powershell
cd services\knowledge-engine-rs
cargo run --release
```

### Docker

Copy `.env.example` to `.env`, fill in the instructor key and the three Docker values, then run one of these from this folder:

```powershell
docker compose --env-file .env -f deploy/docker-compose.core.yml up --build
```

- `docker-compose.core.yml`: database, cache, file storage, Rust engine and API
- `docker-compose.agentic.yml`: adds the gateway, approvals, AI agents and portal
- `docker-compose.unified.yml`: adds event streaming and analytics

The gateway is on port 8020, so it does not clash with the AI tutor on port 8000.

## Tests

```powershell
.\.venv\Scripts\python -m pip install pytest pytest-asyncio
$env:PYTHONPATH = "services/profile-api-py"
.\.venv\Scripts\python -m pytest tests/test_api_integration.py tests/test_engine_link.py tests/test_mastery_formula.py tests/test_access.py
$env:PYTHONPATH = "services/ai-agents-py"
.\.venv\Scripts\python -m pytest tests/test_ai_agents_mcp.py
```

For the Rust engine, run `cargo test --release -- --test-threads=1` in `services/knowledge-engine-rs`.

## Where things are

```text
contracts/       Shared data formats
datasets/        Courses, sample students and diagnostic questions
services/
  profile-api-py/       Profile API (FastAPI)
  learning-portal-ts/   Portal (Next.js)
  ai-agents-py/         Study coach and study plan
  knowledge-engine-rs/  Mastery and course-map calculations (Rust)
deploy/, infra/  Docker setup
tests/           API and agent tests
```
