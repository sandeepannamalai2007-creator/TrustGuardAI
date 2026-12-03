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
  "demo_mode": true,
  "admin_pin": "optional: issues an admin-scoped token"
}
```

**Response Schema:**
```json
{
  "session_id": "string (UUID)",
  "status": "active",
  "message": "Session started successfully",
  "access_token": "JWT",
  "token_type": "bearer"
}
```

**Error Codes:**
- `401 Unauthorized` — `"Invalid user ID or password"`. The message and response time are the same whether or not the user exists.
- `429 Too Many Requests` — Either the per-IP rate limit, or the account is locked for 15 minutes after 5 wrong passwords in a row (`"Too many failed sign-in attempts. Try again in N minutes."`).

## `POST /session/features`
Submits one window of behavioural telemetry (the browser's last ~20 keystrokes) for continuous verification.

**Headers:**
- `Authorization: Bearer <token>`: Required. The JWT token received from `POST /session/start`.

**Request Schema** (feature definitions are shared with training in `ml/features.py`):
```json
{
  "session_id": "string (UUID)",
  "avg_dwell_time_ms": 104.2,
  "std_dwell_time_ms": 23.8,
  "avg_flight_time_ms": 141.0,
  "std_flight_time_ms": 64.5,
  "typing_speed_cps": 4.6,
  "pause_frequency": 3.0,
  "avg_mouse_velocity_px_s": 0.0,
  "click_count": 0,
  "keystroke_count": 20,
  "session_duration_s": 30.0
}
```
- `typing_speed_cps` — keys / (sum of hold times + sum of flight times), i.e. speed while actively typing.
- `pause_frequency` — key-up → key-down gaps longer than 200 ms, per 10 key transitions (0–10).

The first 5 usable windows enroll the user's baseline. After that, each window is scored by the user's own verifier (`trust_score`, 50 = accept/reject boundary); 3 consecutive low windows escalate `NORMAL → SUSPICIOUS → HIGH_RISK → LOCKED`.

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
  "plausibility_score": 71.0
}
```
`plausibility_score` comes from a global model trained on all users. It is informational only and does not affect `trust_score` (see `docs/ML_EVALUATION.md`).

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
Step-up re-authentication. Send **either** one attempt at the user's typing-signature phrase (verified against their personal template) **or** the user's own step-up PIN (set at registration). Resets the session to `NORMAL` on success. After 5 failed attempts the session is `LOCKED`, and only an administrator can unlock it.

**Request Schema:**
```json
{
  "session_id": "string (UUID)",
  "phrase_attempt": [{"key": "t", "down": 1000.0, "up": 1092.4}, "... one entry per key ..."],
  "pin": "string (alternative to phrase_attempt)"
}
```

**Response Schema:**
```json
{
  "status": "success",
  "message": "Step-Up verification successful. Workstation status restored to NORMAL.",
  "security_state": "NORMAL",
  "method": "typing signature (similarity 78.3)"
}
```

**Error Codes:**
- `401 Unauthorized` — Typing signature did not match, or wrong PIN.
- `423 Locked` — The session is locked (5 failed attempts, or escalated by the state machine). An administrator must unlock it.
- `409 Conflict` — `phrase_attempt` sent but the user has no typing signature enrolled.
- `422 Unprocessable Entity` — Neither field sent, or the attempt does not spell the phrase / has implausible timings.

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
