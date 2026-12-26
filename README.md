# GharConnect API

GharConnect is a local development API for multilingual family voice interaction. It uses Sarvam 105B, Saaras v4 and Bulbul v4 Flash through the existing service layer.

## Local setup

1. Create a virtual environment and install `requirements.txt`.
2. Copy `.env.example` to `.env`, then set `SARVAM_API_KEY`. Keep `.env` private.
3. Set `FRONTEND_ORIGIN` to the exact local frontend origin (defaults to `http://localhost:5173`).
4. Start the API from the repository root:

```powershell
uvicorn backend.main:app --reload
```

The unauthenticated API is for local development only and must not be deployed publicly.

Install dependencies with `python -m pip install -r requirements.txt`. The `.env.example` file includes the PostgreSQL URL, local demo toggle, family timezone, and scheduler interval.

## Unspoken Moments agent

The agent is a bounded LangGraph StateGraph under `backend/agent/`. Each turn classifies with the existing `IntentService`, then routes a call request to deterministic member resolution and interval intersection, or a family information request to one allowlisted, read-only tool. It first tries Sarvam native function calling with `tool_choice="required"` using the installed SDK's `completions_v2` method. Only an HTTP 400, 404 or 422 rejection of that native request triggers a separately labeled structured JSON tool-selection request; transport and server errors are returned without an automatic retry. Both paths validate the selected name against the read-only registry, validate arguments with the selected tool's Pydantic schema and use actor/family scope from backend member context. Traces distinguish `native_function_call` from `structured_json_fallback`; the fallback is never reported as native calling. Sarvam documents the `sarvam-105b-conversations` model on Chat Completions V2 and exposes `tools`/`tool_choice` there. The call proposal workflow is deterministic and is never authorized by an LLM tool call.

For local troubleshooting only, set `APP_ENV=development` and `GHARCONNECT_TOOL_DIAGNOSTICS=1` on the API process. This logs sanitized provider exception type, message and HTTP status when available; it does not log request headers or credentials. The standalone native-call probe has its own paid-call opt-in and does not use LangGraph or PostgreSQL:

```powershell
$env:GHARCONNECT_RUN_PAID_TOOL_DIAGNOSTIC = "1"
python -m scripts.diagnose_sarvam_tools
```

The probe uses a harmless synthetic function and reports only its synthetic call arguments.

Call coordination returns a proposed time and optional conversation starter grounded only in approved family updates/events. It persists a short-lived `PendingAgentAction` checkpoint, then waits for a separate requester approval. That pending checkpoint is the only write before approval; no `CallProposal` or recipient `Notification` is created until approval succeeds. Approval is one-shot, bound to the requester and stored action hash, expires after 20 minutes, and rechecks both members' confirmed availability. The recipient can accept, decline, or request rescheduling. No call is placed. Private voice transcripts are only returned to the requesting member and are never persisted or forwarded.

Agent endpoints (all require the local demo member header while demo mode is enabled):

- `POST /api/v1/agent/interactions`, JSON `{"message":"I want to call Ravi"}`.
- `POST /api/v1/agent/interactions/voice`, multipart `file` and optional `language_code=hi-IN`; returns the transcript to the requester and private WAV audio as base64.
- `POST /api/v1/agent/actions/{action_id}/decision`, JSON `{"approved":true}` or `false`.
- `GET /api/v1/agent/call-proposals?direction=incoming|outgoing`.
- `POST /api/v1/agent/call-proposals/{proposal_id}/response`, JSON `{"response":"accept|decline|request_reschedule"}`; only the invited recipient can respond.
- `GET /api/v1/agent/notifications` returns notifications for the current member.

## Briefings and proactive suggestions

- `GET /api/v1/briefings?language_code=hi-IN` returns source-cited briefing lines and conversation starters. The response includes source IDs and labels for approved updates and nearby events.
- `POST /api/v1/briefings/audio` accepts `{"language_code":"hi-IN"}` and returns the same briefing plus private WAV audio as base64. Temporary generated audio is deleted.
- `GET /api/v1/proactive/suggestions` lists pending suggestions for the current member.
- `POST /api/v1/proactive/suggestions/{suggestion_id}/dismiss` dismisses that member's suggestion. Dismissal remains in the dedupe record.
- `GET /api/v1/notifications/preferences` returns per-member proactive opt-in, quiet hours, cooldown and timezone.
- `PUT /api/v1/notifications/preferences` accepts `{"proactive_enabled":true,"quiet_start":"21:00:00","quiet_end":"08:00:00","cooldown_hours":24,"timezone":"Asia/Kolkata"}`.
- `POST /api/v1/agent/proactive/evaluate` runs an immediate family-scoped evaluation. It requires the local demo identity and an admin member.

Proactive eligibility is deterministic and checked before Sarvam is called. Evaluations consider events, recent approved updates, pending call proposals and confirmed shared availability. A persisted family/member/dedupe key prevents repeat suggestions, while quiet hours, member opt-out and cooldowns suppress generation. Suggestions never create call proposals. The optional scheduler runs as one separate process, protected by a PostgreSQL advisory lock; do not launch multiple copies.

Scheduling phrases resolve in `FAMILY_TIMEZONE`. Defaults are morning `06:00–12:00`, evening `17:00–21:00`, and night `20:00–24:00`; override them with the `SCHEDULING_*_START/END` settings in `.env`. The supported phrase set includes English, Hinglish, Hindi and Marathi examples, and unclear expressions return a clarification instead of a guessed time.

The language endpoint lists end-to-end configured languages and per-component live verification status. Hindi and Marathi are prioritized. Provider documentation lists Saaras v4 for 23 languages and Bulbul v4 Flash for 11; the current local configuration covers the 11 languages shared by the STT/TTS pipeline. A known `simran_hi_conversation` v4 persona is reused with each `language_code`; provider docs allow a persona with any supported language, but voice quality outside Hindi has not been auditioned here. `tested_live` becomes true only after LLM, STT and TTS timestamps have all been recorded by the explicit live smoke script.

Frontend integration should use the configured local API base URL, send `X-Demo-Member-ID` only in local demo mode, pass ISO 8601 timezone-aware datetimes, and base64-decode `audio_base64` / `response_audio_base64` as WAV. Do not use the demo header outside local development. Suggestions are read-only prompts; call proposals still require the explicit requester decision and recipient response APIs.

## Explicit live verification

Live smoke checks use PostgreSQL and real Sarvam APIs and can consume credits. They are not part of pytest. After starting the API with demo identity enabled and applying migrations, run only when you intend to make paid requests:

```powershell
$env:GHARCONNECT_RUN_LIVE_SMOKE = "1"
python -m scripts.live_smoke
```

To include a local audio sample without copying it into the repository:

```powershell
$env:GHARCONNECT_SAMPLE_AUDIO = "C:\path\to\your\private-sample.wav"
$env:GHARCONNECT_LIVE_LANGUAGE_CODE = "hi-IN"
python -m scripts.live_smoke
```

The script creates an isolated synthetic family and deletes its rows afterward. Live language flags in the API remain `false` until verified and manually reviewed; running the core smoke workflow does not claim every configured language has been tested.

Run the mocked test suite with a workspace-local temp directory on Windows:

```powershell
New-Item -ItemType Directory -Force .pytest_work\basetemp | Out-Null
python -m pytest tests -p no:cacheprovider --basetemp=.pytest_work\basetemp
```

Run one proactive scheduler process after migrations:

```powershell
python -m scripts.run_proactive_scheduler
```

Example local flow after migrations and demo seeding:

```powershell
$env:DEMO_IDENTITY_ENABLED = "true"
python -m scripts.seed_demo
# Copy a printed member UUID into the header below.
curl.exe -X POST http://127.0.0.1:8000/api/v1/agent/interactions `
  -H "Content-Type: application/json" -H "X-Demo-Member-ID: MEMBER_UUID" `
  -d '{"message":"I want to call Ravi"}'
```

Run the agent and existing API tests with `pytest tests/test_api.py tests/test_family_api.py tests/test_agent.py`.

## PostgreSQL family memory

Start PostgreSQL with `docker compose up -d db`. The compose service uses a named persistent volume and a `pg_isready` health check. The checked-in password is a local development default only; override the compose environment and `DATABASE_URL` for any shared environment. Never expose this database publicly.

Apply migrations from the repository root with `python -m alembic upgrade head`. Create a new migration with `python -m alembic revision --autogenerate -m "description"`, then inspect it before applying. Roll back one revision with `python -m alembic downgrade -1`.

Set `DEMO_IDENTITY_ENABLED=true` only for local demos, apply migrations, then seed fictional data with `python -m scripts.seed_demo`. The seed command is idempotent and prints synthetic member UUIDs. Send one as `X-Demo-Member-ID` to use the family endpoints. This is a local demo selector, not authentication; it is disabled by default and must never be used as production identity.

Family endpoints derive the family scope from the demo member record, never from a client-supplied family ID:

- `POST /api/v1/family/demo` (only when demo identity is enabled) creates a local demo circle and its admin member, JSON `{"family_name":"...","member_name":"..."}`. The response includes synthetic IDs for local use.
- `GET /api/v1/family/me` returns the current member's family.
- `GET /api/v1/family/members` lists active members in that family.
- `POST /api/v1/family/members` adds a member (admin only), JSON `{"display_name":"..."}`.
- `GET /api/v1/family/updates` lists approved updates.
- `POST /api/v1/family/updates/confirm` explicitly stores an approved update, JSON `{"content":"..."}`. This endpoint does not accept or execute raw LLM output implicitly.
- `GET /api/v1/family/events` lists events in that family.
- `GET /api/v1/family/availability` lists confirmed slots.
- `POST /api/v1/family/availability/confirm` explicitly stores the signed, timezone-aware `starts_at` and `ends_at` for the current member.

The database tests use in-memory SQLite for fast model and API checks; they are not PostgreSQL integration tests. Run them with `pytest tests/test_api.py tests/test_family_api.py`.

## API

- `GET /health` returns `{"status":"ok"}`.
- `POST /api/v1/intent` accepts JSON `{"message":"..."}` and returns a validated intent proposal. It does not execute requests or save updates.
- `POST /api/v1/voice` accepts multipart `file`, plus optional `language_code` (`hi-IN`) and `speaker` (`simran_hi_conversation`). Returns transcript, extracted intent proposal, response text and private WAV audio as base64. Audio uploads must use WAV, MP3, M4A/MP4, AAC, OGG, WebM or FLAC and be at most 15 MiB.
- `GET /api/v1/languages` reports configured end-to-end language/speaker options separately from `tested_live` status.

Run mocked tests with `pytest tests -p no:cacheprovider --basetemp=.pytest_work\basetemp`.
