# 🔒 TrustGuard AI: Security Architecture & Vulnerability Policy

This document outlines the security architecture, authentication mechanisms, policy controls, and known security boundaries of the **TrustGuard AI v2.0** continuous authentication console.

---

## 🔑 1. Multi-Tier Authentication Architecture

TrustGuard AI enforces a strict separation between end-user biometric re-authentication and administrative override controls:

| Role / Feature | Credential | Environment Variable | Default (Dev) | Description |
|---|---|---|---|---|
| **Sign-in** | User ID + password (scrypt hash per user) | — | — | `/auth/register` creates the account; `/session/start` checks the password with a generic error and equal timing for unknown users, and always issues `role="user"` |
| **Session Ingestion** | JWT Bearer Token | `TRUSTGUARD_JWT_SECRET` | `super-secret-...` | Issued on `/session/start` (lifetime `policy.session_timeout_minutes`), required in `Authorization` header for `/session/features` |
| **Step-Up Challenge** | Typing-signature phrase (2 consecutive attempts), or the user's personal PIN (scrypt hash) | — | — | Restores `SUSPICIOUS`/`HIGH_RISK` to `NORMAL`; repeated failed phrase attempts (`max_step_up_failures`, default 2) **flag `HIGH_RISK` for proctor review** (rather than locking out genuine typists), while `max_step_up_failures` wrong PIN guesses lock the session and account |
| **Admin Controls & Audit** | Admin Security PIN + Admin JWT (`POST /admin/login`) | `TRUSTGUARD_ADMIN_PIN` | `1234` | `POST /admin/login` exchanges the PIN for an admin JWT (locked for `login_lockout_minutes` after `max_failed_logins` wrong guesses); sensitive endpoints also verify the PIN and audit-log failures |

### Startup Security Warnings
On application startup, FastAPI evaluates environment variables and outputs a `CRITICAL` security audit log if development deployments rely on defaults (production refuses to start without valid secrets and Postgres/Redis configuration):
```
[SECURITY WARNING] TRUSTGUARD_ADMIN_PIN is using default '1234'. Set this env var before production deployment.
[SECURITY WARNING] TRUSTGUARD_JWT_SECRET is using default key. Set this env var before production deployment.
```

---

## 🛡️ 2. Security State Machine & Hysteresis

To prevent security state flapping on temporary noise or typing pauses while stopping intermittent impostor passes, TrustGuard AI evaluates a **seeded EWMA (`alpha = 0.45`)** of per-window trust across a 4-tier state machine with hysteresis (configurable via `PUT /admin/policy`):

$$\text{NORMAL} \xrightarrow{\text{3 consecutive smoothed scores } < 50} \text{SUSPICIOUS} \xrightarrow{\text{3 consecutive smoothed scores } < 50} \text{HIGH\_RISK} \xrightarrow{\text{3 consecutive smoothed scores } < 50} \text{LOCKED}$$

- **De-escalation**: Requires **2 consecutive smoothed scores $\ge 50$** to step down one risk level (unless `step_up_flagged` is active after failing phrase verification, in which case `HIGH_RISK` remains flagged until a proctor clears/locks it or the user provides their valid step-up PIN).
- **Immediate Lockout**: Synthetic bot signatures (standard deviation $< 2.0\text{ ms}$), `max_step_up_failures` wrong step-up PIN attempts, or manual admin override trigger immediate transition to **`LOCKED`**. The bot check also runs during enrollment, so a script can never become a user's baseline.
- **Risk carryover across re-login**: Signing out or refreshing while in `SUSPICIOUS` or `HIGH_RISK` carries the unresolved state, proctor-flag status, and low-window streak into the next `/session/start` within `session_timeout_minutes` until cleared by step-up or admin unlock.
- **Locks stick to the account**: reaching `LOCKED` by any route also sets `students.review_locked_at`. Signing in again returns `423` instead of a fresh `NORMAL` session, until an admin clears it with `POST /admin/accounts/unlock` or `POST /session/override/unlock`. The `423` is returned only after the password is verified, so it doesn't reveal which accounts exist.
- **Step-Up Invalidation & Buffer Reset**: Whenever the security state escalates to a higher risk level, `step_up_completed` is reset to `False`. Passing step-up (or an admin unlock) clears buffered `dwell_buffer` / `flight_buffer` samples, `step_up_flagged`, and resets `trust_ewma` so prior impostor timings cannot taint the next window.

---

## 🔐 3. Profile Poisoning Safeguards

Keystroke baseline profiles in the database are defended by two complementary security rules:

1. **Trust-Gated Profile Updates**: Baseline profiles are updated **only** when `trust_score >= 60%`, `similarity >= 60%`, `security_state == 'NORMAL'`, and sustained good windows accumulate (`MIN_TRUSTED_OBSERVATIONS = 2`). Pre-13D `7D` baselines preserve their `7D` width across adaptation without shape errors. Anomalous or intruder typing sequences are rejected from entering baseline calculations.
2. **Step-Clipped Parameter Drift**: Adjustments to baseline feature means (dwell time, flight time, typing speed, mouse velocity) are capped to a maximum change delta of **$\pm 10\%$ per update** via `cap_change()` in `backend/crud.py`.

---

## 🧾 3a. Trusting the Browser as Little as Possible

The browser captures the keystrokes, so it is the weakest link. Until this change it computed the summary features itself and posted the averages; anyone who knew a user's averages could script requests that always matched the profile without typing.

Now (`backend/timing_window.py`):
- The browser posts only raw press/release timestamps. **The server computes all 13 window features**, with the same code the benchmark uses (`ml/features.py`). Payloads carrying precomputed features are rejected (`422`).
- **Replay protection:** each window must carry the one-time nonce the server issued with its previous answer (`409` otherwise). Keys older than the last accepted key are ignored, so old keys can't be re-sent under a new nonce.
- **Physical plausibility:** a window is rejected (`422`, logged as `implausible_timings` in the audit chain) if a key is released before it is pressed, if its keys span more time than has passed since the previous window (+1.5 s), or if they arrive faster than 25 keys per second.
- **Privacy:** no key identity is sent, only timings.

**What this does not solve:** a determined attacker who reverse-engineers the client can still generate realistic raw timings in real time. Software running on the candidate's machine can't prove that a human pressed the keys. Closing that gap needs a trusted client, such as a lockdown exam browser or OS-level attestation. TrustGuard should be one signal among several (webcam proctoring, invigilators), and it flags sessions for review rather than deciding on its own.

---

## ⚡ 4. Rate Limiting, Proxy Trust & HTTPS Enforcement

- **Rate Limiting (`slowapi`, `backend/config.py`)**:
  - `POST /session/features`: **60 requests / minute** (`RATE_LIMIT_FEATURES`)
  - `POST /session/start`, `POST /session/end`: **15 requests / minute** (`RATE_LIMIT_START`)
  - `POST /auth/register`, `POST /admin/login`, `POST /session/step-up/verify`, `POST /biometrics/phrase/enroll`: **5 requests / minute** (`RATE_LIMIT_AUTH`, plus DB-backed failed-attempt lockouts)
  - `GET /session/history`: **10 requests / minute** (`RATE_LIMIT_HISTORY`)
  - `POST /session/override/*`, `POST /admin/accounts/unlock`, `PUT /admin/policy`, `POST /admin/retention/clean` (also requires `X-Admin-PIN` + writes `retention_cleanup` audit event): **10 requests / minute** (`RATE_LIMIT_ADMIN_OVERRIDE`)
  - `GET /session/export/csv`, `GET /admin/audit/export`: **5 requests / minute** (`RATE_LIMIT_EXPORT`, both formula-neutralized with `_csv_cell`)
- **Proxy Header Filtering (`backend/rate_limit.py`)**: `X-Forwarded-For` / `X-Real-IP` are honored only when the socket peer matches `TRUSTED_PROXIES` (supporting exact IPs, CIDR subnets, or `*`).
- **HTTPS Enforcement**: `HTTPSRedirectMiddleware` is wired into `backend/main.py` and activated by setting `ENABLE_HTTPS_REDIRECT=True` in `.env` (or `ALLOW_INSECURE_HTTP=true` behind a TLS-terminating reverse proxy in Docker).

---

## 💾 5. Session Store Eviction & Fallback

Session state is managed via `backend/session_manager.py`:
- **Primary Store**: Redis (`REDIS_HOST:REDIS_PORT`, TLS/auth via `config.py`) with per-session TTL eviction honoring `policy.session_timeout_minutes` (default 3600s).
- **Production Fail-Closed**: When `TRUSTGUARD_ENV=production` and Redis errors mid-request, errors propagate to `main.py`'s `redis_exception_handler` and return HTTP `503`.
- **Non-Production Fallback**: When Redis is unavailable in development/test, `session_manager` lazily initializes `sessions.db` (SQLite) with timestamp-based expiry filtering and retention pruning.

---

## 📊 6. Biometric Benchmarks (`ml/benchmark.py`)

All current metrics are reproduced directly from the 51-subject CMU `DSL-StrongPasswordData` benchmark in [`ml/benchmark.py`](ml/benchmark.py) and [`docs/ML_EVALUATION.md`](docs/ML_EVALUATION.md):

| Evaluator | Feature Set | Result | Notes |
|---|---|---:|---|
| **Per-user scaled Manhattan (step-up phrase)** | 31D raw key-pair timings | **9.5% EER**, **0.954 AUC** | Matches Killourhy & Maxion (2009); step-up asks for 2 consecutive passing attempts (`>= 52`), flagging `HIGH_RISK` on repeated phrase mismatch; adaptive template reaches **16.2% FAR / 25.7% FRR** after 50 attempts |
| **Per-user scaled Manhattan (continuous check)** | 13D window features (mean/SD + q10/q50/q90) | **17.6% EER**, **0.884 AUC** | Down from **22.8% EER / 0.840 AUC** (7D); symmetric `10-min` simulation cuts genuine false challenges **50.0% → 7.7%** and catches **50.5%** (vs **42.1%** legacy) of impostors with **0.0%** phrase auto-locks |
| **Previous global Isolation Forest** | 7D window features | **47.5% EER**, **0.545 AUC** | Retained on dashboard as plausibility telemetry only |

---

## 📄 License & Intellectual Property

TrustGuard AI is licensed under the [MIT License](LICENSE) (Copyright © 2026 Sandeep Annamalai).
