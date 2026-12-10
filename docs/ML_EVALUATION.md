# ML Evaluation — TrustGuard AI

Every number in this document is produced by one script and can be reproduced in about 20 seconds:

```bash
python ml/benchmark.py     # writes ml/evaluation_results/benchmark.json and det_curve.png
```

## Dataset and protocol

**Data:** the CMU Keystroke Dynamics benchmark (`ml/data/DSL-StrongPasswordData.csv`). 51 people each typed the password `.tie5Roanl` 400 times over 8 sessions on different days. Each repetition records the hold time of every key and the down→down / up→down latency of every key pair: 31 timings.

**Protocol** (Killourhy & Maxion, 2009 — the standard one for this dataset):

| Set | Data |
|---|---|
| Enrollment | the subject's first 200 repetitions (sessions 1–4) |
| Genuine test | the same subject's last 200 repetitions (sessions 5–8, later days) |
| Impostor test | the first 5 repetitions of each of the other 50 subjects (250 attempts) |

The Equal Error Rate (EER: the point where false accepts = false rejects) and ROC-AUC are computed per subject and then averaged. Lower EER is better.

## 1. Which model decides identity?

| Role | Detector | Features | EER (mean ± sd) | AUC |
|---|---|---|---:|---:|
| previous | Global Isolation Forest trained on all users | 7D window | 47.5% ± 16.9 | 0.545 |
| previous | 0.7 × global IF + 0.3 × personal profile | 7D window | 43.2% ± 15.8 | 0.609 |
| previous | Per-user scaled Manhattan | 7D window | 22.8% ± 11.2 | 0.840 |
| rejected | Per-user scaled Manhattan × global "plausibility gate" | 7D window | 25.0% ± 11.1 | 0.820 |
| **current** | **Per-user scaled Manhattan** | **13D window (quantiles)** | **17.6% ± 9.9** | **0.884** |
| alternative | Per-user Mahalanobis | 31D phrase timings | 11.0% ± 6.4 | 0.946 |
| alternative | Per-user Isolation Forest | 31D phrase timings | 8.7% ± 6.6 | 0.963 |
| **current** | **Per-user scaled Manhattan** | **31D phrase timings** | **9.5% ± 7.0** | **0.954** |

![Detection error trade-off](../ml/evaluation_results/det_curve.png)

**Findings**

1. **A global model cannot verify identity.** An Isolation Forest trained on everyone's typing learns what *normal human typing* looks like. An impostor is also a normal human, so it performs close to chance (47.5% EER). This model previously supplied 70% of the trust score.
2. **Verification needs a model per user — and quantiles beat mean/SD alone.** Adding 10th/50th/90th dwell and flight percentiles (13D) cuts passive window EER from **22.8%** (7D) to **17.6%** (`AUC 0.884`), still without capturing key identities.
3. **Mixing the global model back in only hurts.** Both the old 70/30 blend and a gentler "plausibility gate" were worse than the personal score alone. The global model is therefore shown on the dashboard for monitoring and has no effect on trust or security state.
4. **Raw key-pair timings are far more identifying than window statistics** (9.5% vs 17.6%). Averaging throws away *how* you type each key pair, and that is the biometric. TrustGuard uses these timings for the typing-signature phrase (enrollment and step-up).
5. Scaled Manhattan reproduces the published result for this detector (Killourhy & Maxion report 9.6%), which is a useful check that the protocol is implemented correctly. A per-user Isolation Forest is slightly better (8.7%), but scaled Manhattan was chosen because it:
   - is deterministic,
   - is stable with few enrollment samples,
   - stores as a small JSON template instead of a pickle,
   - explains every score feature by feature.

## 2. Real operating point and 10-minute session simulation

The per-subject EER above uses the best threshold *for each subject* and 200 enrollment samples. A deployed system has one threshold and asks for far fewer samples. The production verifier (`ml/verifier.py`) calibrates each template by leave-one-out distances (with Bayesian scale shrinkage toward a dev-split prior MAD for 13D windows) and accepts at similarity ≥ 50 (window) or ≥ 52 (phrase). Margins and priors were tuned on subjects 1–25; tables report **held-out subjects 26–51 only**.

| Check | Enrollment samples | False accept | False reject |
|---|---:|---:|---:|
| Typing-signature phrase (single attempt, thr 52) | 10 | 31.9% | 28.2% |
| | **15** (UI collects 15; step-up asks for 2x) | **28.6%** | **26.9%** |
| | 20 | 25.7% | 28.3% |
| | 50 | 19.9% | 24.1% |
| | 200 | 19.3% | 7.0% |
| Free-text window (13D + prior shrinkage, thr 50) | 10 | 62.0% | 27.1% |
| | **15** (initial window baseline) | **60.1%** | **16.3%** |
| | 20 | 57.4% | 13.5% |
| | 50 | 52.1% | 11.7% |
| | 200 | 53.0% | 0.7% |

**Per-student threshold shift (off by default).** On top of the policy threshold (default 50), `profile_matcher.compute_adaptive_threshold` can shift each student's threshold by up to ±15 points. Evaluated on 13D CMU windows across held-out subjects 26–51 (`n=200` enrollment windows), shifting thresholds raised false accepts from **53.0%** (fixed threshold 50) to **55.9%** while barely shifting false rejects (**0.5%** vs **0.7%**). `adaptive_threshold` therefore ships **off (`false`)** by default, and admins can still toggle it under Settings / `PUT /admin/policy`.

**Adaptive phrase template.** Every accepted step-up attempt is added to the user's phrase template (newest 60 kept). Simulated at threshold 52 from 15 initial samples:

| Attempts after enrollment | Single-attempt FAR | Single-attempt FRR |
|---:|---:|---:|
| 0 (static template) | 28.6% | 26.9% |
| 20 | 18.1% | 30.5% |
| 50 | 16.2% | 25.7% |
| ~185 | 5.6% | 22.5% |

The trade-off: an impostor attempt that happens to be accepted is learned too. That's why re-enrollment is only allowed from a `NORMAL` session and step-up requires 2 consecutive passing attempts (`max_step_up_failures = 2`).

### End-to-end 10-minute takeover simulation (`session_takeover_10min`)

Single-window FAR/FRR misses how enrollment size, state hysteresis, adaptation, and step-up rules interact over time. Simulating **120 windows (10 minutes at 5 s/window)** per genuine user and across **15 random impostor takeovers per held-out subject** — with the **exact same baseline adaptation rule** applied to both genuine users and impostors (`benchmark.json`) — yields honest end-to-end numbers:

| Configuration (symmetric adaptation) | Impostors challenged | Impostor passed step-up | Impostors caught (locked or flagged) | Genuine challenged | Genuine locked per challenge |
|---|---:|---:|---:|---:|---:|
| **Legacy defaults** (`7D`, 5 enroll windows, `WINDOW_MARGIN=3.5`, consecutive streak, 5 single step-up tries @ 50 lock) | 55.9% | 22.3% | 42.1% | 50.0% | 4.0% |
| **Hardened, instant-lock phrase** (`13D`, 15 enroll + shrinkage, `WINDOW_MARGIN=2.9`, seeded EWMA, 2 tries × 2 phrase @ 52 lock) | 51.8% | 3.8% | 50.5% | 7.7% | **25.0%** |
| **Shipped default (proctor flag)** (`13D`, 15 enroll + shrinkage, seeded EWMA, 2 tries × 2 phrase @ 52 **flag `HIGH_RISK`**) | **51.8%** | **3.8%** | **50.5%** | **7.7%** | **0.0%** |

**How to read this:**
- Increasing baseline windows (`5 → 15`) and shrinking small-sample variance toward the dev prior cut genuine false challenges from **50.0% → 7.7%**.
- Evaluating genuine users and impostors with the **same** baseline adaptation rule avoids overstating enforcement: **50.5%** (~50%) of impostors are caught within 10 minutes (up from **42.1%**) while cutting impostor phrase escapes from **22.3% → 3.8%**.
- Requiring 2 consecutive phrase passes @ `52` with 2 retries would still wrongly lock **25.0%** (~1 in 4) of challenged genuine students if failed phrases auto-locked accounts. Instead, failed phrase checks now **flag the session `HIGH_RISK` for a proctor** (**0.0%** phrase auto-locks; PIN fallback remains available), matching TrustGuard's principle: *the model flags, a person decides*.
- **~49.5% of simulated impostors** finish 10 minutes unchallenged when their coarse cadence closely overlaps the victim's, confirming why passive keystrokes sit alongside human proctoring or MFA rather than acting alone.

## 3. Feature consistency (train vs. serve)

The 13D window features are defined once in `ml/features.py` (with the first 7 matching `PLAUSIBILITY_FEATURES` for the monitoring Isolation Forest and `frontend/modules/capture.js` mirrored live display). `ml/test_features.py` checks that `cmu_window_features()` and `window_features_from_timings()` match identically across all 13 dimensions for the same key timings.

## 4. Limitations

- The CMU data is a fixed password typed by volunteers in a lab. Free-text typing in a browser is noisier, and these results are not a substitute for an evaluation on real users of this app.
- The impostors in the benchmark are not trying to imitate the victim. Skilled imitation would raise false accepts.
- Keyboard, posture, fatigue and injury all change typing rhythm. The template adaptation and the step-up path exist for this reason.

## Reference

K. S. Killourhy and R. A. Maxion, "Comparing Anomaly-Detection Algorithms for Keystroke Dynamics," *IEEE/IFIP DSN*, 2009.
