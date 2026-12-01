# AMAL API

Python 3.11–3.13, FastAPI, Pydantic, Uvicorn, SQLite, and in-memory request limiting. Accounts are required for assessments. Submitted assessment text and answers are stored in the owning user's history so they can be revisited or deleted. Passwords are stored as scrypt hashes; request logs do not contain assessment text or credentials.

## Local setup

```powershell
cd api
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m pip install -e ".[test]"
Copy-Item .env.example .env
uvicorn app.main:app --reload
```

`requirements.txt` and `pyproject.toml` declare the same runtime dependencies for both `app` and `salam_nlp`. Run the React app in another terminal with `npm run dev`. Vite proxies `/api`, `/health`, and `/ready` to `http://127.0.0.1:8000`; override `AMAL_API_URL` for another backend URL.

## Endpoints

| Method | Route | Purpose | Authentication |
| --- | --- | --- | --- |
| GET | `/health` | Process liveness | None |
| GET | `/ready` | Model readiness; returns 503 until reviewed assessment model assets are installed | None |
| POST | `/api/v1/auth/send-otp` | Sends a 6-digit registration OTP via SMTP (`debug_code` returned only in `test` env) | None |
| POST | `/api/v1/auth/verify-otp` | Validates a pending registration OTP code | None |
| POST | `/api/v1/auth/register` | Creates an account (requires valid OTP outside `test` env) and starts a session | None |
| POST | `/api/v1/auth/login` | Starts an account session | None |
| GET | `/api/v1/auth/providers` | Lists configured social sign-in providers | None |
| GET | `/api/v1/auth/google/start` | Starts Google OpenID Connect sign-in | None |
| GET | `/api/v1/auth/google/callback` | Validates Google's callback and creates a session | OAuth state/nonce verification |
| GET | `/api/v1/auth/me` | Returns the signed-in account and CSRF token | Session cookie |
| PATCH | `/api/v1/auth/profile` | Updates the current account's display name and optional avatar | Session + CSRF |
| POST | `/api/v1/auth/password` | Changes password and revokes other sessions | Session + CSRF |
| POST | `/api/v1/auth/logout` | Ends the current session | Session + CSRF |
| GET | `/api/v1/assessments` | Lists the current user's saved history | Session cookie |
| DELETE | `/api/v1/assessments` | Deletes the current user's saved assessment history | Session + CSRF |
| POST | `/api/v1/analysis/text` | Saves assessment; abstains on insufficient input, otherwise returns 503 until an approved model adapter exists | Session + CSRF |
| POST | `/api/v1/analysis/claims` | Evidence verification via `salam_nlp.radar`; returns `insufficient_input` under 10 chars or 503 if unavailable | Optional session + CSRF (if signed in) |
| POST | `/api/v1/analysis/multimodal` | Multimodal inference boundary; returns 503 until model assets exist | Session + CSRF |
| POST | `/api/v1/assistant/messages` | Server-side proxy to SovereignEG chat completions; returns 503 if `AMAL_SOVEREIGN_API_KEY` is unset | Optional session + CSRF (if signed in) |
| POST | `/api/v1/tips/generate` | Generates structured mindful tips via SovereignEG; returns 503 if `AMAL_SOVEREIGN_API_KEY` is unset | Optional session + CSRF (if signed in) |
| POST | `/api/v1/awareness/articles/generate` | Generates a non-diagnostic mental-health awareness article via SovereignEG; returns 503 if `AMAL_SOVEREIGN_API_KEY` is unset | Optional session + CSRF (if signed in) |
| POST | `/api/v1/awareness/myths/generate` | Generates two awareness myths and corrections via SovereignEG; returns 503 if `AMAL_SOVEREIGN_API_KEY` is unset | Optional session + CSRF (if signed in) |

Errors use `{ "error": { "code", "message", "request_id" } }`. Request bodies are rejected without echoing submitted values. Successful responses include `X-Request-ID` and `Cache-Control: no-store`.

## Environment

See `.env.example` for local development. `AMAL_ENV` is required and accepts `development`, `test`, or `production`. Production configuration is rejected unless `AMAL_FRONTEND_URL`, every `AMAL_ALLOWED_ORIGINS` entry, and any configured `AMAL_GOOGLE_REDIRECT_URI` use HTTPS. Keep `AMAL_GOOGLE_CLIENT_SECRET`, `AMAL_SMTP_USER`, `AMAL_SMTP_PASSWORD`, and `AMAL_SOVEREIGN_API_KEY` on the API server only; never expose them in frontend bundles or `VITE_*` variables. Configure `AMAL_SOVEREIGN_API_KEY` (with optional `AMAL_SOVEREIGN_BASE_URL` and `AMAL_SOVEREIGN_MODEL`) for AI assistant and generation routes, and `AMAL_SMTP_HOST`, `AMAL_SMTP_PORT`, `AMAL_SMTP_USER`, `AMAL_SMTP_PASSWORD`, and `AMAL_SMTP_FROM_NAME` for OTP email delivery.

The Google OAuth flow uses short-lived, HTTP-only state and nonce cookies, verifies the Google ID token signature on the server (unverified fallback decoding is disabled in `production`), and requires a verified email. Set `AMAL_DATABASE_PATH` to a dedicated, durable directory in deployments. On POSIX systems the API restricts the database directory to owner-only access and the database file to owner read/write. This is filesystem access control, not encryption at rest; use encrypted persistent storage and encrypted backups for real user data. Session cookies are `HttpOnly`, `SameSite=Lax`, and `Secure` in production, paired with the `amal_csrf` cookie and `X-CSRF-Token` header for state-changing requests. Rate limits use process-local memory; place a shared rate limit at the gateway when running multiple workers or replicas.

The Docker image starts in production mode. Supply `AMAL_ALLOWED_ORIGINS` and `AMAL_FRONTEND_URL` as HTTPS values for the deployed frontend; the service intentionally exits on startup if these are left at their insecure local defaults.

## Tests

```powershell
python -m pytest
```

## Model integration gate

No trained psychological-assessment weights, calibration artifacts, or model manifests are shipped in this repository. The API deliberately refuses to manufacture clinical predictions (`/api/v1/analysis/text` and `/api/v1/analysis/multimodal` return `503` when model artifacts are absent). Rumor Radar verification (`/api/v1/analysis/claims`) initializes the local `salam_nlp.radar` service at startup, and AI assistant/content endpoints require explicit server-side SovereignEG credentials via `AMAL_SOVEREIGN_API_KEY`. Before enabling psychological inference, add the reviewed adapter and verified manifest described in `docs/backend-architecture.md`, implement readiness from successful artifact verification, and add model evaluation and safety approval artifacts.
