# 🛡️ TrustGuard AI — Continuous Behavioral Authentication

[![CI](https://github.com/sandeepannamalai2007-creator/TrustGuardAI/actions/workflows/ci.yml/badge.svg)](https://github.com/sandeepannamalai2007-creator/TrustGuardAI/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-API-009688.svg)](https://fastapi.tiangolo.com/)
[![scikit-learn](https://img.shields.io/badge/scikit--learn-ML-orange.svg)](https://scikit-learn.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

Passwords only check identity once, at login. TrustGuard AI keeps checking **during** the session by comparing how you type right now with your own typing profile: how long you hold each key, and the gaps between keys. When the rhythm stops looking like you, the session escalates step by step and asks you to prove it's you by typing your signature phrase.

<p align="center"><img src="docs/media/demo.gif" alt="Demo: the owner types and stays trusted, another person types and triggers step-up, the owner types the signature phrase to recover, a script bot gets locked out" width="760"></p>

<p align="center"><a href="docs/DESIGN_DECISIONS.md">Design decisions</a> · <a href="docs/ML_EVALUATION.md">ML evaluation</a> · <a href="docs/API_DOCUMENTATION.md">API</a></p>

> **Security position:** TrustGuard is a research/demo continuous-verification layer. It is meant to sit on top of normal authentication and MFA, not replace them.

---

## 📊 Results

All numbers come from `python ml/benchmark.py`, using the standard protocol on the 51-user CMU keystroke dataset. Lower EER (equal error rate) is better.

| Approach | EER | AUC |
|---|---:|---:|
| Previous core: one Isolation Forest trained on all users | 47.5% | 0.545 |
| Previous per-user verifier (7D mean/SD windows) | 22.8% | 0.840 |
| **Per-user verifier on 13 free-text window features (mean/SD + quantiles)** | **17.6%** | **0.884** |
| **Per-user verifier on raw key-pair timings (typing-signature phrase)** | **9.5%** | **0.954** |

- **Why per-user models:** a global anomaly detector only learns what *normal human* typing looks like, and an impostor is also a normal human. Verification needs a model **per user**.
- **Sanity check:** 9.5% matches the published figure for this detector on this dataset (Killourhy & Maxion, 2009).
- **10-minute session impact (`benchmark.json`, symmetric genuine/impostor adaptation):** upgrading to 13D quantile windows, 15-window baseline enrollment with small-sample shrinkage, seeded EWMA trust smoothing, and 2-try × 2-repetition step-up cuts genuine false challenges from **50.0% → 7.7%**, reduces impostor step-up escapes from **22.3% → 3.8%**, and catches **50.5%** (vs **42.1%** locked under legacy rules) of impostors within 10 minutes. Locking accounts after failed phrase attempts would falsely lock **25.0%** (~1 in 4) of challenged genuine students, so repeated phrase failures **flag `HIGH_RISK` for a proctor** (**0.0%** phrase auto-locks), with personal PIN fallback.
- **Phrase adaptation:** threshold 52, held-out users, 15 enrollment attempts: single-attempt FAR drops from **28.6%** to **16.2% after 50 attempts** and **5.6% after ~185** (and interactive step-up requires 2 consecutive matching attempts).

<p align="center"><img src="ml/evaluation_results/det_curve.png" alt="Error trade-off curves: global model vs per-user models" width="520"></p>

---

## 📐 How it works

```mermaid
graph TD
    A[Browser: key down/up timings] -->|every 5 s, JWT| B[FastAPI backend]
    B --> C{Baseline enrolled?}
    C -->|no: first 15 windows| D[Build personal baseline + MAD shrinkage]
    C -->|yes| E[13D per-user window verifier + EWMA]
    E --> F[Bot checks: zero variance / low entropy]
    F --> G[Trust score 0-100]
    G --> H[State machine with hysteresis]
    H -->|3 low smoothed windows| I[SUSPICIOUS -> HIGH_RISK -> LOCKED]
    I --> J[Step-up: type signature phrase 2x or PIN]
    J -->|both match your phrase template| K[Back to NORMAL]
    J -->|phrase fails twice| L[Flag HIGH_RISK for proctor]
    G --> M[Hash-chained audit log + Prometheus metrics]
    B -.-> N[Global Isolation Forest: plausibility, monitoring only]
```

1. **Continuous window check (passive).** Every 5 seconds the browser sends the raw press and release times of the keys typed since the last check, with a one-time nonce. The server checks the timings are physically possible, then computes 13 features over your last ~20 keystrokes:
   - mean, standard deviation, and 10th/50th/90th percentiles of hold times and flight times
   - active typing speed, hold/flight ratio, and pause frequency

   These are scored against **your** baseline with a scaled-Manhattan verifier + small-sample prior shrinkage (`ml/verifier.py`) smoothed by a seeded EWMA (`alpha = 0.45`).
2. **Typing signature (active).** You type `trustguard` 15 times to enroll. The timing of every key and key pair becomes a personal template. At step-up, **2 consecutive attempts** are checked against it (and accepted attempts refine the template). If the typing signature fails `max_step_up_failures` times (`2`), the session is **flagged `HIGH_RISK` for proctor review** (rather than automatically locking out genuine typists), while your personal **step-up PIN** can still clear it right away.
3. **State machine.** One noisy window changes nothing. Three low smoothed windows in a row escalate `NORMAL → SUSPICIOUS → HIGH_RISK → LOCKED`, and two good smoothed windows de-escalate. Once flagged for proctor review on failed phrase checks, only a proctor (`Clear flag` / `Lock session`) or valid step-up PIN clears `HIGH_RISK`. Zero-variance timing (scripted input) locks immediately, and only an admin can unlock.
4. **Poisoning shield.** A window joins your baseline (up to 50 windows) only with high trust and similarity (`>= 60%`), in `NORMAL` state, after consecutive good windows. This stops an attacker from slowly teaching the profile their own rhythm.

Why each of these choices was made, and what it costs, is in [`docs/DESIGN_DECISIONS.md`](docs/DESIGN_DECISIONS.md).

| Typing signature | Step-up | Locked |
|---|---|---|
| ![Typing signature enrollment](docs/media/typing-signature.png) | ![Step-up dialog](docs/media/step-up.png) | ![Workstation locked](docs/media/locked.png) |

---

## ✨ Features

- 🧠 **Per-user keystroke verification:** explainable scores, with each response naming the features that differ most from your baseline.
- 🔏 **Typing-signature enrollment and behavioural step-up**, with an adaptive template, proctor flagging on phrase mismatch, and a personal PIN fallback.
- 🔑 **Accounts:**
  - password sign-in and a personal step-up PIN, both hashed with scrypt
  - no user enumeration
  - 15-minute per-account lock after 5 wrong passwords
- 🚨 **Security state machine** with seeded EWMA & hysteresis. Failed phrase checks flag `HIGH_RISK` for a proctor; 2 wrong PIN attempts lock the session.
- 🤖 **Bot detection** for zero-variance and low-entropy timing.
- 🔐 **Session-scoped JWTs.** Every request checks that the token's user and session match.
- 📋 **Tamper-evident audit log.** Events are linked with a SHA-256 hash chain, and there's a verification endpoint.
- 📊 **Prometheus metrics**, structured JSON logs, request IDs, rate limiting, and strict security headers.
- 🐳 **Docker:**
  - non-root runtime image
  - Postgres and Redis via Compose
  - migrations on startup
  - one-click Render demo (`render.yaml`)
- 🧪 **CI:**
  - 139 Python tests, 10 student-app Node tests and 33 console Vitest tests
  - Ruff, pip-audit, npm audit, Gitleaks and Trivy
  - a full Docker Compose smoke test

---

## 📂 Project structure

```text
TrustGuardAI/
├── backend/
│   ├── main.py               # app setup: middleware, security headers, router wiring
│   ├── routers/
│   │   ├── accounts.py       # register, sign-in (/session/start), admin login
│   │   ├── monitoring.py     # continuous verification (/session/features), sign-out
│   │   ├── dashboard.py      # read-only proctor dashboard API (/admin/overview, sessions, threats, audit, students)
│   │   ├── verification.py   # step-up and the typing signature
│   │   ├── admin.py          # history, force lock/unlock, CSV export, audit, retention
│   │   └── health.py         # /live, /ready, /metrics
│   ├── trust_engine.py       # trust score, bot checks, security state machine
│   ├── profile_matcher.py    # per-user window verification
│   ├── profile_service.py    # enrollment + poisoning-shielded adaptation
│   ├── passwords.py          # scrypt hashing
│   ├── deps.py, rate_limit.py, auth.py, config.py
│   ├── db_models.py, crud.py, database.py
│   └── audit_service.py, metrics.py, session_manager.py
├── ml/
│   ├── features.py           # single definition of all features (train = serve)
│   ├── verifier.py           # per-user scaled-Manhattan verifier
│   ├── benchmark.py          # reproducible CMU benchmark -> evaluation_results/
│   ├── predictor.py          # global plausibility model (monitoring only)
│   └── data/                 # CMU DSL-StrongPassword dataset
├── frontend/                 # student app: sign-in, typing, step-up (index.html, script.js, modules/)
├── web/                      # proctor console: React + TypeScript, Vite, Tailwind, Recharts (served at /console)
├── tests/                    # backend/ and ml/ test suites
├── alembic/                  # database migrations
├── docs/                     # design decisions, ML evaluation, API, privacy, media
├── Dockerfile, docker-compose.yml, render.yaml
└── requirements.txt, requirements-dev.txt
```

---

## 🚀 Getting started

```bash
git clone https://github.com/sandeepannamalai2007-creator/TrustGuardAI.git
cd TrustGuardAI

python -m venv venv
source venv/bin/activate          # Windows: .\venv\Scripts\activate
pip install -r requirements-dev.txt

alembic upgrade head              # creates the local SQLite database
python -m uvicorn main:app --app-dir backend --host 127.0.0.1 --port 8000
```

Open **http://127.0.0.1:8000/**: the API serves the dashboard itself. Then:

1. Click **Create account** (user ID, password, step-up PIN), then **Start Session**. Type normally in the workstation box for about 75 seconds; the first 15 windows build your baseline.
2. In **Typing Signature**, type `trustguard` 15 times to enroll your phrase template.
3. Let someone else type, or use the **Erratic Attacker** / **Script Bot** simulator, and watch the trust score and state react.
4. When the step-up dialog appears, type your phrase twice in a row (or enter your PIN) to restore the session.

**Proctor console** (React, in `web/`). Build it once and the API serves it at **http://127.0.0.1:8000/console/**. Sign in with the admin PIN (`1234` in development):

```bash
cd web
npm install
npm run build        # or `npm run dev` for live reload on :5173, proxying the API on :8000
```

![Proctor console overview with live data](docs/media/console-overview.png)

| Sessions | Threats |
|---|---|
| ![Sessions with live trust and a selected session](docs/media/console-sessions.png) | ![Threats with reasons, trust history and actions](docs/media/console-threats.png) |

| Behavior | Audit log |
|---|---|
| ![One student's typing against their enrolled baseline](docs/media/console-behavior.png) | ![Audit log with the hash-chain check](docs/media/console-audit.png) |

All six screens from the approved designs are live:
- **Overview:** live counts, trust trend, recent events
- **Sessions:** every student's trust, the reasons, lock and unlock
- **Threats:** flagged sessions, most severe first, with a next step
- **Behavior:** one student's hold time, gaps and speed against their own baseline, window by window
- **Audit log:** the hash-chain check, search, and a CSV export
- **Settings:** the editable security policy, users and account unlocks

Every action that changes something asks for the admin PIN and is written to the audit log. Features that aren't built (device records, authenticator-app codes) are marked *Planned*, not faked.

**Tests, lint and benchmark:**

```bash
python -m pytest --cov=backend --cov=ml     # Python tests + coverage
node --test frontend/test_modules.test.js   # student app tests
(cd web && npm test && npm run typecheck)   # console tests
ruff check backend/ ml/ alembic/ tests/ --ignore E501,E402
python ml/benchmark.py                      # regenerates the results above
```

**Docker (production-like):** `docker compose up --build` runs PostgreSQL, Redis and the API. Secrets must come from environment variables; see `.env.example`.

**Free live demo:** deploy `render.yaml` on Render. It runs one service in demo mode, using SQLite inside the container: data resets on redeploy, and the free plan sleeps when idle.

---

## 🔒 Security & privacy

TrustGuard stores timing statistics and per-user templates, never the text you type. The phrase template contains only the timing of the fixed phrase `trustguard`. A production deployment still needs consent, data minimisation, retention limits and encryption at rest. See [`docs/PRIVACY_AND_DATA_HANDLING.md`](docs/PRIVACY_AND_DATA_HANDLING.md) and [`SECURITY.md`](SECURITY.md).

**Known gaps:**
- Administrators share one admin PIN instead of having per-admin accounts.
- There is no password reset.

## ⚠️ Limitations

- Typing rhythm changes with keyboard, fatigue, stress and injury, so false rejects happen. The step-up path exists for exactly this.
- The benchmark uses a fixed password typed in a lab. Browser free-text typing is noisier, and no evaluation on real users of this app has been done yet.
- Impostors in the benchmark don't try to imitate the victim. Deliberate imitation would raise false accepts.

## 📄 License

MIT. See [`LICENSE`](LICENSE).
