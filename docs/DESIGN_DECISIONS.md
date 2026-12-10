# Design Decisions

The main choices behind TrustGuard AI, what was considered instead, and what each choice costs. All numbers come from `python ml/benchmark.py` (see [ML_EVALUATION.md](ML_EVALUATION.md)).

---

## 1. One model per user, not one global anomaly detector

**Decision:** each user gets their own verifier, built only from their own typing.

**Why:**
- Keystroke dynamics is a *verification* problem: "is this the enrolled user?"
- The first version used one Isolation Forest trained on everyone's typing. It learns what *normal human typing* looks like, but an impostor is also a normal human.
- On the CMU benchmark that design scores **47.5% EER**, close to a coin flip. A per-user model on 7 summary features scores **22.8%**, and expanding to 13 features with dwell/flight quantiles improves that to **17.6%**.

**Alternatives tried:**
- Blending the global model back in at 70/30: worse.
- Using it as a gentler "plausibility gate": also worse, 25.0% EER versus 22.8% without it.

The global model is kept only as a monitoring number on the dashboard. It has no effect on decisions.

## 2. Scaled Manhattan distance as the verifier

**Decision:** score = mean of `|x − mean| / mean-absolute-deviation` over features, calibrated per user.

**Why this over the alternatives:**

| Detector (31 raw phrase timings) | EER |
|---|---:|
| Per-user Mahalanobis | 11.0% |
| Scaled Manhattan | 9.5% |
| Per-user Isolation Forest | 8.7% |

The Isolation Forest is slightly more accurate, but scaled Manhattan:
- **Stays stable with few samples.** It needs no covariance matrix, which becomes unstable with only 10–15 enrollment samples.
- **Is deterministic** and has no training loop.
- **Stores as a small JSON template.** No pickles, so a stored template can't run code.
- **Explains every score feature by feature.** The API says which feature differed most from your baseline.
- **Reproduces the published result** for this dataset (9.6%), which validates the benchmark itself.

## 3. Two checks: a passive one and an active one

- **Passive, continuous:** 13 summary features (mean, SD, and 10th/50th/90th percentiles plus speed, hold/flight ratio, and pauses) of the last ~20 keystrokes every 5 seconds. It's cheap and invisible, though weak compared to raw key pairs (**17.6% EER**), because averaging still discards key identities. Small-sample MAD shrinkage (`n=15` enrollment windows) prevents early baselines from collapsing.
- **Active, on demand:** typing the phrase `trustguard` (2 consecutive passing attempts at step-up), scored on all 28 hold and key-pair timings. It's much stronger (**9.5% EER** with enough enrollment data), though **~25%** of challenged genuine typists fail a strict 2×2 phrase check—so failing the phrase check **flags the session `HIGH_RISK` for a proctor** instead of automatically locking out real students.

The passive check is deliberately **lenient**, meaning few false alarms. Its job is to notice a big change and ask for the active check, not to lock people out on a noisy reading.

## 4. A state machine with hysteresis and seeded EWMA

`NORMAL → SUSPICIOUS → HIGH_RISK → LOCKED`:
- Smooths trust via seeded EWMA (`alpha = 0.45`) so single lucky windows cannot wipe an impostor's downward trend, while isolated genuine pauses do not immediately trigger warnings.
- It takes **3 low smoothed windows in a row** to move one step up, and 2 good smoothed windows to move one step down.
- Failing the typing-signature step-up twice flags the session **`HIGH_RISK` for a proctor** (`step_up_flagged=True`)—holding the session out of `NORMAL` without automatically locking out genuine students (`Clear flag` / `Lock session` in the console, or valid PIN to clear).
- Zero-variance timing (scripted input) locks immediately.
- `LOCKED` can only be cleared by an administrator.

## 5. Calibrated 0–100 scores

Each template stores `d_ref`: the median distance of its own enrollment samples from the rest (leave-one-out), times a margin. Similarity is `100 · 0.5^(d / d_ref)`, so **50 is always the accept/reject line**, whatever the user's natural variability.

The margins and dev prior scale were tuned on CMU subjects 1–25 and reported on subjects 26–51. Tuning and testing on the same people would have overstated the results.

## 6. Templates that adapt, and how they're protected from poisoning

Typing drifts over weeks, so templates must adapt. An attacker could exploit that by slowly teaching the profile their own rhythm.

- **Window baseline:** a window is added only if trust ≥ 60, similarity ≥ 60, the session is `NORMAL`, and there were ≥ 2 good windows in a row. Pre-13D `7D` baselines preserve their `7D` width cleanly across adaptation. The newest 50 windows are kept.
- **Phrase template:** every accepted step-up attempt (`>= 52`) is added (newest 60 kept). At threshold 52, false accepts fall from **28.6% → 16.2%** after 50 attempts and **→ 5.6%** after ~185.
- **The cost:** an impostor attempt that gets accepted is also learned. That's why step-up asks for 2 consecutive passing attempts and re-enrollment is only allowed from a `NORMAL` session.

## 7. Accounts and secrets

- **Hashing:** passwords and per-user PINs use **scrypt** with a random salt per secret. It's in Python's standard library, memory-hard, and the parameters are stored with each hash so they can be raised later.
- **No user enumeration:** a wrong password and an unknown user get the same message, and the server does the same hashing work in both cases.
- **Brute-force protection** at two levels:
  - a per-IP/identity rate limit (slowapi; backed by Redis in production)
  - a **per-account lock** for 15 minutes after 5 wrong passwords
- **Step-up:** 2 wrong phrase checks flag `HIGH_RISK` for a proctor (without locking out genuine students); 2 wrong PIN answers lock the session and account.

## 8. Training and serving use one feature definition

Two bugs came from the browser and the training code computing "the same" feature differently:
- The pause feature was never sent, so it was always 0 in production.
- Typing speed came out about 2× too high.

Every feature is now defined once in `ml/features.py`, mirrored by `windowFeatures()` in the browser. Tests in both languages check the two produce identical values.

## 9. Operations

- **One deployable service:** the API also serves the dashboard at `/app/`, so the demo runs on a single free service (`render.yaml`).
- **Fails closed in production:** startup refuses unsafe settings (default secrets, missing Postgres or Redis, wildcard CORS). Redis outages return `503` rather than silently disabling rate limits.
- **Tamper-evident audit log:** every event stores the SHA-256 hash of the previous one. `/admin/audit/verify` detects edits or deletions.

## Known limitations

- **Lab data:** the benchmark is a fixed password typed in a lab. Free-text browser typing is noisier, and there is no evaluation on real users of this app yet.
- **No imitation attacks:** benchmark impostors don't try to imitate the victim, so deliberate imitation would raise false accepts.
- **Shared admin PIN:** admins still use one PIN instead of per-admin accounts.
- **No password reset.**
