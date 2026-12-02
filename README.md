# 🛡️ TrustGuard AI — Continuous Behavioral Authentication

[![CI](https://github.com/sandeepannamalai2007-creator/TrustGuardAI/actions/workflows/ci.yml/badge.svg)](https://github.com/sandeepannamalai2007-creator/TrustGuardAI/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-API-009688.svg)](https://fastapi.tiangolo.com/)
[![scikit-learn](https://img.shields.io/badge/scikit--learn-ML-orange.svg)](https://scikit-learn.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

Passwords only check identity once, at login. TrustGuard AI keeps checking **during** the session by comparing how you type right now with your own typing profile: how long you hold each key, and the gaps between keys. When the rhythm stops looking like you, the session escalates step by step and asks you to prove it's you by typing your signature phrase.

> **Security position:** TrustGuard is a research/demo continuous-verification layer. It is meant to sit on top of normal authentication and MFA, not replace them.

---

## 📊 Results

All numbers come from `python ml/benchmark.py`, using the standard protocol on the 51-user CMU keystroke dataset. Lower EER (equal error rate) is better. Method and caveats are in [`docs/ML_EVALUATION.md`](docs/ML_EVALUATION.md).

| Approach | EER | AUC |
|---|---:|---:|
| Previous core: one Isolation Forest trained on all users | 47.5% | 0.545 |
| Per-user verifier on 7 free-text window features (continuous check) | 22.8% | 0.840 |
| **Per-user verifier on raw key-pair timings (typing-signature phrase)** | **9.5%** | **0.954** |

- **Why the change:** a global anomaly detector only learns what *normal human* typing looks like, and an impostor is also a normal human. Verification needs a model **per user**.
- **Sanity check:** the 9.5% result matches the published figure for this detector on this dataset (Killourhy & Maxion, 2009).
- **Realistic operating point:** with one fixed threshold and the 15 enrollment attempts the UI collects, a single phrase attempt is wrongly accepted ~34% and wrongly rejected ~19% of the time on held-out users. See the evaluation doc for how this improves with more enrollment data.

---

## 📐 How it works

```mermaid
graph TD
    A[Browser: key down/up timings] -->|every 5 s, JWT| B[FastAPI backend]
    B --> C{Baseline enrolled?}
    C -->|no: first 5 windows| D[Build personal baseline]
    C -->|yes| E[Per-user window verifier]
    E --> F[Bot checks: zero variance / low entropy]
    F --> G[Trust score 0-100]
    G --> H[State machine with hysteresis]
    H -->|3 low windows| I[SUSPICIOUS -> HIGH_RISK -> LOCKED]
    I --> J[Step-up: type your signature phrase or PIN]
    J -->|matches your phrase template| K[Back to NORMAL]
    G --> L[Hash-chained audit log + Prometheus metrics]
    B -.-> M[Global Isolation Forest: plausibility, monitoring only]
```

TrustGuard uses two checks, one passive and one active.

1. **Continuous window check (passive).** Every 5 seconds the browser sends 7 summary features of your last ~20 keystrokes:
   - average and spread of hold times
   - average and spread of flight times (gaps between keys)
   - typing speed
   - hold/flight ratio
   - pause frequency

   These are compared with **your** baseline using a scaled-Manhattan verifier (`ml/verifier.py`). This check is deliberately lenient: it rarely interrupts you, but it reacts to big changes such as a different person or a script.
2. **Typing signature (active).** You type the phrase `trustguard` 15 times to enroll. The exact timing of every key and key pair becomes a personal template. At step-up, one attempt at the phrase is checked against it.
3. **State machine.** One noisy window doesn't change anything. Three low windows in a row escalate `NORMAL → SUSPICIOUS → HIGH_RISK → LOCKED`, and two good windows de-escalate. Zero-variance timing (scripted input) locks immediately.
4. **Adaptation with a poisoning shield.** A window is added to your baseline (up to 50 windows) only if all of these hold, so an attacker can't slowly teach the profile their own rhythm:
   - the trust score is high
   - the similarity to your baseline is high
   - the session is in NORMAL state
   - several good windows came in a row

The same feature definitions are used for training and live inference (`ml/features.py` ↔ `windowFeatures()` in `frontend/modules/capture.js`), and tests check that they match.

---

## ✨ Features

- 🧠 **Per-user keystroke verification**: explainable scores, with each response naming the features that differ most from your baseline.
- 🔏 **Typing-signature enrollment and behavioural step-up**, with a PIN fallback.
- 🚨 **Security state machine** with hysteresis and step-up re-authentication.
- 🤖 **Bot detection** for zero-variance and low-entropy timing.
- 🔑 **Accounts:** password sign-in and a personal step-up PIN, hashed with scrypt.
- 🔐 **Session-scoped JWTs.** Every request checks that the token's user and session match.
- 📋 **Tamper-evident audit log.** Events are linked with a SHA-256 hash chain, and there's a verification endpoint.
- 📊 **Prometheus metrics**, structured JSON logs, request correlation IDs, rate limiting.
- 🐳 **Docker setup:** non-root runtime user, Postgres and Redis via Compose, Alembic migrations on startup.
- 🧪 **CI:**
  - 72 Python tests and 6 frontend tests
  - Ruff linting, pip-audit, Gitleaks and Trivy
  - a Docker smoke test

---

## 📂 Project structure

```text
TrustGuardAI/
├── backend/                  # FastAPI service (tests live next to the code: test_*.py)
│   ├── main.py               # routes: sessions, features, step-up, typing signature, admin
│   ├── trust_engine.py       # trust score, bot checks, security state machine
│   ├── profile_matcher.py    # per-user window verification
│   ├── profile_service.py    # enrollment + poisoning-shielded adaptation
│   ├── auth.py, config.py    # JWT auth, settings
│   ├── db_models.py, crud.py # SQLAlchemy models and queries
│   ├── audit_service.py      # hash-chained audit log
│   └── metrics.py            # Prometheus metrics
├── ml/
│   ├── features.py           # single definition of all features (train = serve)
│   ├── verifier.py           # per-user scaled-Manhattan verifier
│   ├── benchmark.py          # reproducible CMU benchmark -> evaluation_results/
│   ├── predictor.py          # global plausibility model (monitoring only)
│   ├── train_model.py        # trains the plausibility model
│   └── data/                 # CMU DSL-StrongPassword dataset
├── frontend/                 # dashboard (index.html, script.js, modules/)
├── alembic/                  # database migrations
├── docs/                     # ML evaluation, API reference, privacy notes
├── Dockerfile, docker-compose.yml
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

Serve `frontend/` with any static server on port 5500 (for example VS Code Live Server, or `python -m http.server 5500` inside `frontend/`) and open `http://127.0.0.1:5500/index.html`. Then:

1. Click **Create account** (user ID, password, step-up PIN), then **Start Session**. Type normally in the workstation box for about 30 seconds; the first 5 windows build your baseline.
2. In **Typing Signature**, type `trustguard` 15 times to enroll your phrase template.
3. Let someone else type, or use the **Erratic Attacker** / **Script Bot** simulator, and watch the trust score and state react.
4. When the step-up dialog appears, type your phrase (or enter your PIN) to restore the session.

**Tests, lint and benchmark:**

```bash
python -m pytest --cov=backend --cov=ml     # Python tests + coverage
node --test frontend/test_modules.test.js   # frontend tests
ruff check backend/ ml/ alembic/ --ignore E501,E402
python ml/benchmark.py                      # regenerates the results above
```

**Docker:** `docker compose up --build`. Production secrets must come from environment variables; see `.env.example`.

---

## 🔒 Security & privacy

TrustGuard stores timing statistics and per-user templates, never the text you type. The phrase template contains only the timing of the fixed phrase `trustguard`. A production deployment still needs consent, data minimisation, retention limits and encryption at rest. See [`docs/PRIVACY_AND_DATA_HANDLING.md`](docs/PRIVACY_AND_DATA_HANDLING.md) and [`SECURITY.md`](SECURITY.md).

**Accounts:**
- Users sign in with a password, and each user has a personal step-up PIN. Both are stored only as salted scrypt hashes.
- A wrong password and an unknown user get the same error after the same delay, so attackers can't check which user IDs exist.
- Five wrong step-up answers lock the session until an administrator unlocks it.

**Known gaps:**
- Administrators still share one admin PIN.
- There is no password reset.
- Failed logins are rate-limited per IP address, not per account.

## ⚠️ Limitations

- Typing rhythm changes with keyboard, fatigue, stress and injury, so false rejects happen. The step-up path exists for exactly this.
- The benchmark uses a fixed password typed in a lab. Browser free-text typing is noisier, and no evaluation on real users of this app has been done yet.
- Impostors in the benchmark don't try to imitate the victim. Deliberate imitation would raise false accepts.

## 📄 License

MIT. See [`LICENSE`](LICENSE).
