# Dor API

Dor is a local development API for multilingual family voice interaction. It uses Sarvam 105B, Saaras v4 and Bulbul v4 Flash through the existing service layer.

## Local setup

1. Create a virtual environment and install `requirements.txt`.
2. Copy `.env.example` to `.env`, then set `SARVAM_API_KEY`. Keep `.env` private.
3. Set `AUTH_JWT_SECRET` to a random value of at least 32 bytes and `FRONTEND_ORIGIN` to the exact local frontend origin (defaults to `http://localhost:5173`). Generate a local secret with `python -c "import secrets; print(secrets.token_urlsafe(48))"`.
4. Start the API from the repository root:

```powershell
uvicorn backend.main:app --reload
```

Family, agent, intent and voice routes require bearer authentication. The public judge-session endpoint is explicitly toggleable and returns an isolated, expiring synthetic family. Keep `APP_ENV=production` and configure an HTTPS frontend origin before any hosted demo.

Install dependencies with `python -m pip install -r requirements.txt`. The `.env.example` file includes the PostgreSQL URL, local demo toggle, family timezone, and scheduler interval.

## Unspoken Moments agent

The agent is a bounded LangGraph StateGraph under `backend/agent/`. Each turn classifies with the existing `IntentService`, then routes a call request to deterministic member resolution and interval intersection, or a family information request to one allowlisted, read-only tool. It first tries Sarvam native function calling with `tool_choice="required"` using the installed SDK's `completions_v2` method. Only an HTTP 400, 404 or 422 rejection of that native request triggers a separately labeled structured JSON tool-selection request; transport and server errors are returned without an automatic retry. Both paths validate the selected name against the read-only registry, validate arguments with the selected tool's Pydantic schema and use actor/family scope from backend member context. Traces distinguish `native_function_call` from `structured_json_fallback`; the fallback is never reported as native calling. Sarvam documents the `sarvam-105b-conversations` model on Chat Completions V2 and exposes `tools`/`tool_choice` there. The call proposal workflow is deterministic and is never authorized by an LLM tool call.

For local troubleshooting only, set `APP_ENV=development` and `GHARCONNECT_TOOL_DIAGNOSTICS=1` on the API process. This logs sanitized provider exception type, message and HTTP status when available; it does not log request headers or credentials. The standalone native-call probe has its own paid-call opt-in and does not use LangGraph or PostgreSQL:

```powershell
$env:GHARCONNECT_RUN_PAID_TOOL_DIAGNOSTIC = "1"
python -m scripts.diagnose_sarvam_tools
```

The probe uses a harmless synthetic function and reports only its synthetic call arguments.

Call coordination returns a proposed time and optional conversation starter grounded only in approved family updates/events. It persists a short-lived `PendingAgentAction` checkpoint, then waits for a separate requester approval. That pending checkpoint is the only write before approval; no `CallProposal` or recipient `Notification` is created until approval succeeds. Approval is one-shot, bound to the requester and stored action hash, expires after 20 minutes, and rechecks both members' confirmed availability. Either participant can prepare a revised time after a reschedule request, but the revised proposal is only sent after that participant explicitly approves it. The original proposal remains linked in history as superseded. Participants can accept, decline, request another reschedule, or cancel an upcoming confirmed invitation. No call is placed. Private voice transcripts are only returned to the requesting member and are never persisted or forwarded.

Agent endpoints require a bearer-authenticated family member or an isolated judge demo-session token:

- `POST /api/v1/agent/interactions`, JSON `{"message":"I want to call Ravi"}`.
- `POST /api/v1/agent/interactions/voice`, multipart `file` and optional `language_code=hi-IN`; returns the transcript to the requester and private WAV audio as base64.
- `POST /api/v1/agent/actions/{action_id}/decision`, JSON `{"approved":true}` or `false`.
- `GET /api/v1/agent/call-proposals?direction=incoming|outgoing`.
- `POST /api/v1/agent/call-proposals/{proposal_id}/response`, JSON `{"response":"accept|decline|request_reschedule"}`; only the invited recipient can respond.
- `POST /api/v1/agent/call-proposals/{proposal_id}/reschedule`, JSON `{"message":"I would like to call Ravi on 2026-12-27 at 18:30"}`; an explicit pending approval is returned before a revised invitation is created.
- `POST /api/v1/agent/call-proposals/{proposal_id}/cancel`; either participant may cancel an upcoming confirmed invitation.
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

Frontend integration should use the configured API base URL and send `Authorization: Bearer <access_token>` on authenticated routes. Pass ISO 8601 timezone-aware datetimes and base64-decode `audio_base64` / `response_audio_base64` as WAV. In the judge demo, keep the opaque session token in memory and use the persona switch endpoint; never send `X-Demo-Member-ID` outside development. Suggestions are read-only prompts; call proposals still require the explicit requester decision and recipient response APIs.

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

Busy-time scheduling is the default for new family members. Apply migration `0009_busy_time_defaults` with `alembic upgrade head`; it backfills members that were unconfigured, preserves confirmed legacy free slots and leaves customized preferences unchanged. New members use 08:00–22:00 calling hours in their validated device timezone, falling back to `FAMILY_TIMEZONE`. Unblocked time is potential availability, and call proposals still require requester approval and recipient acceptance. Members can change these settings or pause potential availability from My Time with `PUT /api/v1/family/scheduling/preferences/confirm`, for example `{"timezone":"Asia/Kolkata","preferred_call_start":"08:00","preferred_call_end":"22:00","availability_enabled":true}`.

- `GET /api/v1/family/scheduling/preferences` reads the current member's mode and calling hours.
- `PUT /api/v1/family/scheduling/preferences/confirm` confirms the member's timezone and preferred hours.
- `GET /api/v1/family/scheduling/week` returns seven days of busy blocks and potential free intervals.
- `GET /api/v1/family/scheduling/busy` lists the current member's busy intervals.
- `POST /api/v1/family/scheduling/busy` creates a busy interval; `PUT /busy/{id}` edits it and `DELETE /busy/{id}` removes it. Payload timestamps are local wall times without offsets and include an IANA `timezone`. `recurrence_weekdays` uses Monday `0` through Sunday `6`; omit it for a one-time interval. `all_day` blocks the local calendar day.
- `POST /api/v1/family/scheduling/interpret` returns a structured draft only. Deterministic parsing covers common English, Hindi and Marathi phrases; otherwise Sarvam intent extraction may provide a draft. It never writes a schedule. A user must review and submit a separate busy interval request.

Potential availability is calculated deterministically over a 21-day horizon. Preferred calling windows are split around merged one-time and recurring busy periods, then confirmed 15-minute invitations are removed. Matching, requester approval, recipient acceptance and proactive shared-time suggestions use the same calculator.

The database tests use in-memory SQLite for fast model and API checks; they are not PostgreSQL integration tests. Run them with `pytest tests/test_api.py tests/test_family_api.py`.

## API

- `GET /health` returns `{"status":"ok"}`.
- `POST /api/v1/intent` requires bearer auth, accepts JSON `{"message":"..."}` and returns a validated intent proposal. It does not execute requests or save updates.
- `POST /api/v1/voice` requires bearer auth, accepts multipart `file`, plus optional `language_code` (`hi-IN`) and `speaker` (`simran_hi_conversation`). Returns transcript, extracted intent proposal, response text and private WAV audio as base64. Audio uploads must use WAV, MP3, M4A/MP4, AAC, OGG, WebM or FLAC and be at most 15 MiB.
- `GET /api/v1/languages` reports configured end-to-end language/speaker options separately from `tested_live` status.

## Accounts and judge demo sessions

Normal account flow:

1. `POST /api/v1/auth/register` with `{"email":"...","password":"at least 12 characters"}` or `POST /api/v1/auth/login` with email and password. The response contains a 60-minute bearer token.
2. Send `Authorization: Bearer <access_token>` on family, intent, voice and agent requests.
3. Create a family with `POST /api/v1/auth/families`, JSON `{"family_name":"...","display_name":"..."}`. The first member is admin.
4. The admin creates an invitation with `POST /api/v1/auth/invitations`, optionally `{"expires_in_hours":168,"max_uses":1}`. Show the returned high-entropy code once to the invitee.
5. A registered account without a family joins with `POST /api/v1/auth/invitations/redeem`, JSON `{"code":"...","display_name":"..."}`. Invitation codes are stored only as SHA-256 hashes and expire/use-limit on the server.

Judge demo flow is enabled separately with `DEMO_SESSIONS_ENABLED=true`. Call `POST /api/v1/demo/sessions` without an account to create a private synthetic family with Asha, Ravi and Meera, sample shared memory, an upcoming event and overlapping confirmed availability. The response returns a random bearer session token that expires after `DEMO_SESSION_TTL_HOURS` (default four hours). Use it as the Authorization bearer on all family and agent calls. `POST /api/v1/demo/sessions/switch` with `{"member_id":"..."}` switches only within that session, so the judge can request a call as Asha and switch to Ravi to accept. `DELETE /api/v1/demo/sessions/current` deletes that session and family data immediately. Expired sessions are rejected and purged when a new demo session is created; run `python -m scripts.cleanup_demo_sessions` periodically for idle-session cleanup.

The raw `X-Demo-Member-ID` selector and `POST /api/v1/family/demo` are accepted only when `APP_ENV=development` and `DEMO_IDENTITY_ENABLED=true`. They are ignored in production. For a hosted judge demo, set `APP_ENV=production`, `DEMO_IDENTITY_ENABLED=false`, `DEMO_SESSIONS_ENABLED=true`, a strong `AUTH_JWT_SECRET`, and one exact HTTPS `FRONTEND_ORIGIN`. Never use a wildcard CORS origin.

Per-IP ceilings per 60 seconds are: intent 20, text agent 20, revised-time agent requests 20, voice 4, agent voice 4, briefing 8, audio briefing 3, proactive evaluation 3, login 10, registration 6 and demo-session creation 8. Family/invitation operations also have request ceilings. The voice upload ceiling remains 15 MiB; input text is bounded by request schemas. The limiter is intentionally in-process and bounded: run one API worker behind a trusted proxy for the hackathon deployment. Multi-worker/distributed quota enforcement, email verification, password reset, refresh/revocation and account recovery are not included.

Run mocked tests with `pytest tests -p no:cacheprovider --basetemp=.pytest_work\basetemp`.

## Little Promises

`FamilyCommitment` stores a family-scoped follow-up with its authenticated owner, optional family member target, approved update or family event source, optional due time, and pending/fulfilled/dismissed status. `POST /api/v1/agent/interactions` can return a `commitment_draft`; it is only a proposal. The user must explicitly confirm it through `POST /api/v1/commitments/confirm`. Agent extraction and optional Prism classification never write commitment records. `GET /api/v1/commitments` lists confirmed promises for the family circle; only the authenticated owner can fulfill, dismiss, or move a reminder.

Commitment endpoints:

- `GET /api/v1/commitments` lists confirmed family commitments.
- `POST /api/v1/commitments/confirm` accepts `description` and optional `target_name`, `source_event_title`, `source_update_id`, timezone-aware `due_at`, or `event_offset_minutes`. A target is resolved from the authenticated member's family. Event-relative triggers require one uniquely verified family event.
- `POST /api/v1/commitments/{id}/fulfilled` marks the owner's pending commitment fulfilled.
- `POST /api/v1/commitments/{id}/dismiss` dismisses the owner's pending commitment.
- `POST /api/v1/commitments/{id}/remind-later` accepts a future timezone-aware `due_at`.

Migration `0008_little_promises` adds commitment history, the proactive suggestion source link, and persistent budget counters without touching existing family rows. Apply with `python -m alembic upgrade head`; do not use `create_all` against a deployed database. `SARVAM_PRISM_ENABLED` defaults to `false`. Setting it to `true` opts into a Sarvam Prism Decisions API request for eligible family-message classification; its probabilities are advisory and do not authorize writes. When disabled or unavailable, a clearly labeled deterministic validated fallback is returned. Proactive evaluation limits each member to two reserved suggestions per UTC day and reserves from a persistent global daily AI-request budget (default 25). Reservations are conservative: a failed generation still consumes a reserved slot/request for that UTC day. Deterministic suggestions do not spend the Sarvam AI request budget. The scheduler responds to SIGINT/SIGTERM between families and opportunities; an already-running synchronous provider request cannot be interrupted.

## Production deployment: Vercel, Render, Neon

Deployment files are `render.yaml`, `.python-version`, and `frontend/vercel.json`. Render is configured for Python 3.12.5, one Uvicorn worker, `0.0.0.0:$PORT`, `/health`, and manual deploys. No FFmpeg system package is required: this repository does not convert uploaded audio; it validates supported containers and sends them to Saaras. Private voice output remains in temporary files and is returned in authenticated responses; do not mount `outputs/` as static content.

### 1. Create a Neon database

Create a new Neon project/database for production in a region near the Render service. Do not import the local database, seed script output, test users, recordings, or family data. Copy a **pooled** connection URI for Render's runtime `DATABASE_URL` and an **unpooled/direct** URI for `MIGRATION_DATABASE_URL`. Both must use TLS, for example `sslmode=require`; the application rejects a production runtime URL without a PostgreSQL scheme and TLS. Preserve Neon-provided URL parameters such as `channel_binding=require`. Use a separate Neon project/branch for staging if desired.

### 2. Configure and deploy the Render backend

Create a Render Blueprint from this repository and select `render.yaml`, or create a Python Web Service with these exact values:

| Setting | Value |
| --- | --- |
| Root directory | repository root |
| Runtime | Python |
| Python version | `3.12.5` (`.python-version`) |
| Build command | `pip install -r requirements.txt` |
| Start command | `uvicorn backend.main:app --host 0.0.0.0 --port $PORT --workers 1 --proxy-headers --forwarded-allow-ips='*'` |
| Health check path | `/health` |
| Instances/workers | one instance and one Uvicorn worker |

Set the variables below in Render's Environment dashboard. Use the placeholder shapes in `deploy/render.env.example`; never commit actual values. Render generates `AUTH_JWT_SECRET` from the Blueprint, and startup refuses production secrets under 32 bytes. The two database variables are secret values. `FRONTEND_ORIGIN` must be one exact HTTPS origin without a path or trailing slash. Keep `DEMO_IDENTITY_ENABLED=false` and `PUBLIC_REGISTRATION_ENABLED=false`. Do not add a Render worker or scheduler service.

`DATABASE_URL` is normalized from Neon/Render `postgres://` or `postgresql://` to SQLAlchemy's `postgresql+psycopg://`. Runtime uses psycopg 3 and SQLAlchemy 2. The separate direct migration URI avoids running Alembic through Neon transaction pooling.

### 3. Apply production migrations explicitly

Review the new revisions and take a Neon backup/branch before schema changes. From Render's Shell at the repository root, run:

```sh
python -m alembic current
python -m alembic upgrade head
python -m alembic current
```

Set `MIGRATION_DATABASE_URL` to Neon’s direct endpoint before running the commands. The expected head is `0010_public_ai_budget`. These migrations are additive to the existing schema; do not run `create_all`, `downgrade`, or any database reset command against production. Migrations are deliberately not run automatically at web process start.

### 4. Deploy the Vercel frontend

Create a Vercel project with `frontend/` as its Root Directory. Select Vite (or Other) and set:

| Setting | Value |
| --- | --- |
| Install command | `npm ci` |
| Build command | `npm run build` |
| Output directory | `dist` |
| `VITE_API_BASE_URL` | `https://<your-render-service>.onrender.com` |
| `VITE_DEMO_ENABLED` | `true` for the judge demo |

`frontend/vercel.json` falls back to `index.html` for client-side routes and refreshes. Vercel serves the UI over HTTPS, which is required for microphone access outside localhost. Only `VITE_` settings are bundled; never put Sarvam, JWT, or database credentials in Vercel environment variables. Redeploy after changing Vite variables because they are build-time values.

### 5. Lock CORS and enable judge sessions

Set Render `FRONTEND_ORIGIN` to the exact Vercel production origin (for example `https://dor.example.com`), not a wildcard and not a preview URL. Update the Render environment and restart/redeploy, then verify a browser preflight from the production site. Preview deployments are intentionally not allowed unless you explicitly add a separate preview backend/origin policy.

After migrations and CORS are confirmed, set `DEMO_SESSIONS_ENABLED=true`, keep `DEMO_IDENTITY_ENABLED=false`, keep `PUBLIC_REGISTRATION_ENABLED=false`, and redeploy. Public judges receive isolated, expiring synthetic families and can switch personas within each session. `MAX_ACTIVE_DEMO_SESSIONS` bounds concurrent live sessions. Demo-session creation does not reset the shared AI allowance.

### 6. Run a production smoke check

Use the deployed API URL and production Vercel origin:

```sh
curl -i https://<your-render-service>.onrender.com/health
curl -i -X OPTIONS https://<your-render-service>.onrender.com/api/v1/demo/sessions \
  -H 'Origin: https://<your-vercel-domain>' \
  -H 'Access-Control-Request-Method: POST' \
  -H 'Access-Control-Request-Headers: content-type'
```

Then create one demo session and retain its bearer token only in your local shell:

```sh
curl -sS -X POST https://<your-render-service>.onrender.com/api/v1/demo/sessions \
  -H 'Content-Type: application/json' -d '{"timezone":"Asia/Kolkata"}'
# Copy access_token from this synthetic response into DEMO_TOKEN in your shell.
curl -sS https://<your-render-service>.onrender.com/api/v1/family/me \
  -H "Authorization: Bearer $DEMO_TOKEN"
curl -i -X DELETE https://<your-render-service>.onrender.com/api/v1/demo/sessions/current \
  -H "Authorization: Bearer $DEMO_TOKEN"
```

Do not paste or log the bearer token. Persona switching uses `POST /api/v1/demo/sessions/switch` with a `member_id` from that session's synthetic `members` list. Do not call `/intent`, `/voice`, agent, or briefing routes in a smoke test unless you explicitly accept Sarvam usage: they reserve from the global daily request allowance and can incur charges. The UI/backend return HTTP 429 when the shared UTC-day budget is exhausted.

### Production safeguards and remaining exposure

- `PUBLIC_DAILY_AI_REQUEST_BUDGET` defaults to 250 reserved provider-request units per UTC day across all authenticated accounts and isolated demo sessions. Text/voice/briefing routes reserve conservative worst-case units before provider calls; proactive generation uses both its existing scheduler cap and this shared budget. Failed or interrupted requests remain charged so retries cannot bypass the ceiling. This budget is database-backed and survives demo-session creation, process restarts, and deployment.
- Per-IP short-window throttles are still process-local, so keep one Render instance and one worker unless the limiter is moved to a shared store. The persistent AI cap remains global even if a process restarts.
- Public registration is disabled in the Render Blueprint. Enabling it without email verification and bot protection exposes account/database resources to abuse. Judge sessions also have a bounded active-session count and expiring tokens, but there is no CAPTCHA/edge challenge yet; a determined bot can consume the shared demo AI allowance and temporarily deny service to judges. For a high-profile public launch, add a managed edge challenge or upstream per-IP/WAF policy before opening the link broadly.
- The shared daily AI cap controls request volume, not exact Sarvam monetary cost, token count, or provider-side retries. Set a conservative limit and provider account spending limits. Alerting and distributed rate limiting are not included.
- The proactive scheduler is not started by FastAPI. Leave it off for this deployment; only deploy/run the separate scheduler after an explicit operational decision.
- Health check `/health` confirms the web process is responding; it does not probe Neon or Sarvam. Validate database readiness separately with Alembic and the synthetic smoke checks above.
