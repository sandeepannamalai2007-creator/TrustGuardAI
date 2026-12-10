# 📚 API Documentation

This document describes the REST API endpoints provided by the TrustGuard AI backend.

Interactive OpenAPI/Swagger documentation is available at: [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)

## `POST /auth/register`
Creates an account. Passwords and PINs are stored only as salted scrypt hashes.

**Request Schema:**
```json
{
  "user_id": "sandeep_01",
  "password": "at least 8 characters",
  "step_up_pin": "4-8 digits"
}
```
`user_id` must be 2–50 letters, digits, `.`, `_` or `-`, and the password must differ from it.

**Response (201):** `{"status": "created", "user_id": "sandeep_01"}`

**Error Codes:**
- `409 Conflict` — User ID already taken. A user ID created before sign-in existed, with no password yet, can be claimed once.
- `422 Unprocessable Entity` — Invalid user ID, password or PIN format.
- `429 Too Many Requests` — Rate limit (`RATE_LIMIT_AUTH`).

## `POST /session/start`
Signs in and starts a continuous authentication session.

**Request Schema:**
```json
{
  "user_id": "sandeep_01",
  "password": "...",
  "demo_mode": true
}
```
Student `/session/start` always issues `role="user"`. Admin authentication uses `POST /admin/login`.

**Response Schema:**
```json
{
  "session_id": "string (UUID)",
  "status": "started",
  "message": "Session started successfully",
  "access_token": "JWT",
  "token_type": "bearer",
  "window_nonce": "one-time nonce for the first /session/features call",
  "security_state": "NORMAL | SUSPICIOUS | HIGH_RISK",
  "step_up_required": false
}
```
If the student's previous active or recently ended session remained in `SUSPICIOUS` or `HIGH_RISK` within `session_timeout_minutes`, that risk state and `step_up_required=true` carry forward into the new session until cleared by step-up or admin unlock.

**Error Codes:**
- `401 Unauthorized` — `"Invalid user ID or password"`. The message and response time are the same whether or not the user exists.
- `423 Locked` — The account is locked for review because one of its sessions was LOCKED (scripted typing, trust low through every risk level, failed step-ups reaching `max_step_up_failures`, or an admin lock). Returned only after the password is verified, so it doesn't reveal that an account exists. Only an admin can clear it (`POST /admin/accounts/unlock` or `POST /session/override/unlock`).
- `429 Too Many Requests` — Either the per-IP rate limit, or the account is locked for 15 minutes after 5 wrong passwords in a row (`"Too many failed sign-in attempts. Try again in N minutes."`).

## `POST /session/features`
Submits the raw key timings typed since the previous window (sent every 5 seconds; rate-limited by `RATE_LIMIT_FEATURES`, default `60/minute`). **The server computes the features**; the browser never sends averages it could fake.

**Headers:**
- `Authorization: Bearer <token>`: Required. The JWT token received from `POST /session/start`.

**Request Schema** (unknown fields are rejected):
```json
{
  "session_id": "string (UUID)",
  "nonce": "next_nonce from the previous response (window_nonce for the first call)",
  "keys": [
    {"down": 15231.4, "up": 15329.9},
    {"down": 15471.0, "up": 15560.2}
  ],
  "avg_mouse_velocity_px_s": 0.0,
  "click_count": 0
}
```
- `keys` — one entry per completed key press, `performance.now()` milliseconds, oldest first, at most 200. No key identity is sent.
- Mouse fields are context only and are never used in scoring.

The server (`backend/timing_window.py`):
1. Rejects the request with `409` unless `nonce` is the one it issued last time, so a captured request can't be replayed.
2. Ignores keys pressed before the last accepted key, so old keys can't be re-sent under a fresh nonce.
3. Rejects the window with `422` (and an `implausible_timings` audit entry) if a key is released before it is pressed, if the keys cover more time than has passed since the last window (plus 1.5 s), or if they arrive faster than 25 keys per second. The nonce is burned, so the client must sign in again.
4. Keeps a rolling buffer of the last 20 keys from the last 30 s and computes 13 window features with `ml/features.py` (mean, SD, 10th/50th/90th percentiles for hold and flight times, active typing speed, hold/flight ratio, and pause frequency):
   - `typing_speed_cps` — keys / (sum of hold times + sum of gaps), i.e. speed while actively typing.
   - `pause_frequency` — gaps longer than 200 ms, per 10 key transitions (0–10).
   - Gaps over 2 s and holds over 2 s are left out as breaks.

A window with no new keys returns `insufficient_data` and leaves the security state unchanged.

The first 15 usable windows enroll the user's baseline. After that, each window is scored by the user's own verifier (with small-sample Bayesian MAD shrinkage toward the dev prior); a seeded EWMA of window `trust_score` drives escalation across `NORMAL → SUSPICIOUS → HIGH_RISK → LOCKED` after `escalation_windows` (default 3) low readings.

**Response Schema:**
```json
{
  "status": "success",
  "message": "Features received successfully",
  "trust_score": 84.7,
  "security_state": "NORMAL",
  "step_up_required": false,
  "adaptive_threshold": 50.0,
  "explanations": ["Most different from your baseline -> typing_speed_cps: 4.1 vs baseline 4.6 (1.3x typical variation)"],
  "plausibility_score": 71.0,
  "next_nonce": "send this with the next window"
}
```
**Error Codes:**
- `409 Conflict` — stale or replayed nonce. Sign in again.
- `422 Unprocessable Entity` — malformed payload, or key timings that can't come from a person typing.

`plausibility_score` comes from a global model trained on the first 7 window features across all users. It is informational only and does not affect `trust_score` (see `docs/ML_EVALUATION.md`).

## `POST /session/end`
Signs out of a monitored session (`{"session_id": "..."}`, user bearer token; rate-limited by `RATE_LIMIT_START`). The session stops counting as active on the dashboard.

## Proctor dashboard (read-only)
All need an admin bearer token from `POST /admin/login`; a student token gets `403`. Live session state comes from the `exam_sessions` table, which monitoring updates on every window. A session counts as **active** until it signs out or sends nothing for 2 minutes.

| Endpoint | Returns |
|---|---|
| `GET /admin/overview?window_minutes=60` | Active sessions, count per state, sessions needing review, locked accounts, average trust, step-ups passed/failed, a 12-bucket trust trend (average and lowest), the 8 newest audit events. `window_minutes` is 60, 1440 or 10080. |
| `GET /admin/sessions?state=&q=&active_only=true&limit=100` | One row per session: user, device (from the browser's user agent), duration, last trust score, state, whether still enrolling, low-trust windows in a row, latest explanations. |
| `GET /admin/sessions/{session_id}` | The same, plus up to 500 trust-history points, the session's audit events, and the account lock status and reason. |
| `GET /admin/sessions/{session_id}/behavior` | Per scored window: trust, average hold time, average gap, typing speed and mouse speed, plus the student's baseline mean and spread for the three typing features (from the enrolled windows). Raw key timings are never stored, so only these per-window features are available. |
| `GET /admin/threats?hours=24` | Sessions not in `NORMAL`, most severe first (`LOCKED` critical, `HIGH_RISK` high, `SUSPICIOUS` medium), with the verifier's reasons. |
| `GET /admin/audit?action=&q=&before_id=&limit=50` | Audit entries newest first; page with `next_before_id`. |
| `GET /admin/audit/export?action=&q=` | CSV of up to 10,000 audit entries with each entry's hash. Needs the `X-Admin-PIN` header; cells starting with `= + - @` are prefixed with `'` so spreadsheets don't run them as formulas. The export is itself audit-logged. |
| `GET /admin/students?q=` | Accounts with enrollment status (`NOT_STARTED`, `ENROLLING`, `COMPLETE`), baseline windows, signature samples, account lock and last session time. |

## `POST /admin/retention/clean`
Deletes expired enrollment buffers and trust logs according to `enrollment_retention_days` / `trust_log_retention_days`. Requires an admin bearer token and `X-Admin-PIN` header; writes a `retention_cleanup` event to the audit chain.

## Security policy
`GET /admin/policy` (admin token) returns the rules in force, who changed them last and when, and the allowed range for each. `PUT /admin/policy` changes them. It needs the admin token **and** `admin_pin` in the body, takes only the settings to change, rejects unknown settings, and writes one `policy_update` audit entry listing each `old -> new` value. Changes apply to the next window, step-up or sign-in.

| Setting | Default | Range | Effect |
|---|---|---|---|
| `accept_threshold` | 50 | 20–90 | A smoothed window score below this counts as low trust |
| `adaptive_threshold` | false | – | Shift the threshold ±15 per student by how steady their typing is (off by default; see `docs/ML_EVALUATION.md`) |
| `escalation_windows` | 3 | 1–10 | Low smoothed windows in a row to move up one state |
| `deescalation_windows` | 2 | 1–10 | Good smoothed windows in a row to move down one state |
| `max_step_up_failures` | 2 | 1–10 | Failed step-up PIN attempts before locking (or failed phrase attempts before flagging `HIGH_RISK` for a proctor) |
| `max_failed_logins` | 5 | 3–20 | Wrong passwords before sign-in pauses |
| `login_lockout_minutes` | 15 | 1–1440 | Length of that pause |
| `session_timeout_minutes` | 60 | 10–720 | Lifetime of tokens issued at sign-in |
| `enrollment_retention_days` | 30 | 1–365 | Raw enrollment windows older than this are deleted by retention cleanup |
| `trust_log_retention_days` | 90 | 7–730 | Same, for per-window trust logs |

```json
PUT /admin/policy
{ "admin_pin": "...", "accept_threshold": 55, "escalation_windows": 2 }
```

## `POST /admin/accounts/unlock`
Clears an account's review lock, for example after an invigilator has checked the student's ID. Needs an admin bearer token and the admin PIN.

```json
{ "user_id": "21CS087", "admin_pin": "..." }
```
- `200` — unlocked; the student can sign in again.
- `403` — wrong admin PIN (audit-logged). `404` — no locked account with that user ID.

`POST /session/override/unlock` also clears the account lock (or proctor flag) of that session's user.

## `GET /session/history`
Retrieves the audit log of all session evaluation histories.

**Headers:**
- `X-Admin-PIN`: Required string header containing the admin PIN for authorization.

**Rate Limits:** 10 requests per minute.

**Response Schema:**
```json
[
  {
    "id": 1,
    "session_id": "string",
    "timestamp": "2026-08-17T11:30:12",
    "trust_score": 85.5,
    "is_human": true
  }
]
```

## `GET /health`
Returns the health status of the API.

**Response Schema:**
```json
{
  "status": "healthy"
}
```

---

## `POST /session/step-up/verify`
Step-up re-authentication. Send **either** two consecutive attempts at the user's typing-signature phrase (`phrase_attempts`, each scored ≥ 52 against their personal template) **or** the user's own step-up PIN (set at registration). Restores the session, `trust_ewma`, and rolling buffers back to `NORMAL` on success.

After `max_step_up_failures` failed phrase attempts (default 2), the endpoint returns `200` with `"status": "flagged"`, `"security_state": "HIGH_RISK"`, and `"flagged_for_proctor": true` instead of locking out genuine typists—handing review to a proctor (while still accepting a valid step-up PIN). Wrong **PIN** attempts reaching `max_step_up_failures` lock the session (`423 Locked`), requiring an administrator to unlock.

**Request Schema:**
```json
{
  "session_id": "string (UUID)",
  "phrase_attempts": [
    [{"key": "t", "down": 1000.0, "up": 1092.4}, "... one entry per key ..."],
    [{"key": "t", "down": 3100.0, "up": 3190.1}, "... second consecutive attempt ..."]
  ],
  "pin": "string (alternative to phrase_attempts)"
}
```

**Response Schema (`success` or `flagged`):**
```json
{
  "status": "success",
  "message": "Step-Up verification successful. Workstation status restored to NORMAL.",
  "security_state": "NORMAL",
  "method": "typing signature (2x avg 78.3)"
}
```

**Error Codes:**
- `401 Unauthorized` — Typing signature did not match (before reaching flag threshold), or wrong PIN.
- `423 Locked` — The session is locked (too many wrong PIN guesses, scripted bot, or admin lock). An administrator must unlock it.
- `409 Conflict` — `phrase_attempts` sent without an enrolled template, or after phrase checks already flagged the session for proctor review.
- `422 Unprocessable Entity` — Missing credential, legacy single `phrase_attempt` sent instead of 2 `phrase_attempts`, or malformed/implausible timings.

## `GET /biometrics/phrase/status`
Whether the session's user has a typing signature enrolled.

**Query:** `session_id`. **Headers:** `Authorization: Bearer <token>`.

```json
{"enrolled": false, "phrase": "trustguard", "n_samples": 0, "min_attempts": 10}
```

## `POST /biometrics/phrase/enroll`
Builds the user's typing-signature template from repeated attempts at the phrase (the web UI collects 15).

**Request Schema:**
```json
{
  "session_id": "string (UUID)",
  "attempts": [[{"key": "t", "down": 1000.0, "up": 1092.4}, "..."], "..."],
  "replace": false
}
```
Timestamps are `performance.now()` milliseconds. Attempts that do not spell the phrase exactly are skipped; at least 10 valid attempts are required.

**Response:** `{"status": "enrolled", "phrase": "trustguard", "n_samples": 15, "rejected_attempts": 0}`

**Error Codes:**
- `409 Conflict` — Already enrolled and `replace` is false.
- `403 Forbidden` — Re-enrollment attempted while the session is not in `NORMAL` state, or the token does not own the session.
- `422 Unprocessable Entity` — Fewer than 10 valid attempts.

## `POST /session/override/lock`
Admin force-lock — immediately sets session security state to LOCKED regardless of trust score.

**Request Schema:**
```json
{
  "session_id": "string",
  "admin_pin": "string"
}
```

**Response Schema:**
```json
{
  "status": "locked",
  "message": "Session forcibly locked."
}
```

**Error Codes:**
- `403 Forbidden` — Invalid PIN.
- `404 Not Found` — Invalid Session.

**Example:**
```bash
curl -X POST http://127.0.0.1:8000/session/override/lock \
  -H "Content-Type: application/json" \
  -d '{"session_id": "<uuid>", "admin_pin": "<admin-pin>"}'
```

## `POST /session/override/unlock`
Admin emergency unlock — resets session security state to NORMAL.

**Request Schema:**
```json
{
  "session_id": "string",
  "admin_pin": "string"
}
```

**Response Schema:**
```json
{
  "status": "unlocked",
  "message": "Session unlocked by admin."
}
```

**Error Codes:**
- `403 Forbidden` — Invalid PIN.
- `404 Not Found` — Invalid Session.

**Example:**
```bash
curl -X POST http://127.0.0.1:8000/session/override/unlock \
  -H "Content-Type: application/json" \
  -d '{"session_id": "<uuid>", "admin_pin": "<admin-pin>"}'
```

## `GET /session/export/csv`
Exports all TrustLog audit records as a downloadable CSV compliance report.

**Headers:**
- `X-Admin-PIN`: Required. The admin PIN for authorization.

**Response:** CSV file download (`Content-Type: text/csv`).

**Error Codes:**
- `403 Forbidden` — Invalid PIN.

**Example:**
```bash
curl -X GET http://127.0.0.1:8000/session/export/csv \
  -H "X-Admin-PIN: <admin-pin>" \
  --output trustlog_export.csv
```
