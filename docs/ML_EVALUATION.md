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
| **current** | **Per-user scaled Manhattan** | **7D window** | **22.8% ± 11.2** | **0.840** |
| rejected | Per-user scaled Manhattan × global "plausibility gate" | 7D window | 25.0% ± 11.1 | 0.820 |
| alternative | Per-user Mahalanobis | 31D phrase timings | 11.0% ± 6.4 | 0.946 |
| alternative | Per-user Isolation Forest | 31D phrase timings | 8.7% ± 6.6 | 0.963 |
| **current** | **Per-user scaled Manhattan** | **31D phrase timings** | **9.5% ± 7.0** | **0.954** |

![Detection error trade-off](../ml/evaluation_results/det_curve.png)

**Findings**

1. **A global model cannot verify identity.** An Isolation Forest trained on everyone's typing learns what *normal human typing* looks like. An impostor is also a normal human, so it performs close to chance (47.5% EER). This model previously supplied 70% of the trust score.
2. **Verification needs a model per user.** The same 7 window features scored with each user's own template cut the EER in half (22.8%).
3. **Mixing the global model back in only hurts.** Both the old 70/30 blend and a gentler "plausibility gate" were worse than the personal score alone. The global model is therefore shown on the dashboard for monitoring and has no effect on trust or security state.
4. **Raw key-pair timings are far more identifying than window averages** (9.5% vs 22.8%). Averaging throws away *how* you type each key pair, and that is the biometric. TrustGuard uses these timings for the typing-signature phrase (enrollment and step-up).
5. Scaled Manhattan reproduces the published result for this detector (Killourhy & Maxion report 9.6%), which is a useful check that the protocol is implemented correctly. A per-user Isolation Forest is slightly better (8.7%), but scaled Manhattan was chosen because it:
   - is deterministic,
   - is stable with few enrollment samples,
   - stores as a small JSON template instead of a pickle,
   - explains every score feature by feature.

## 2. Real operating point (one fixed threshold, few enrollment samples)

The per-subject EER above uses the best threshold *for each subject* and 200 enrollment samples. A deployed system has one threshold and asks for far fewer samples. The production verifier (`ml/verifier.py`) calibrates each template by its own leave-one-out distances and accepts at similarity ≥ 50. Its two margin parameters were tuned on subjects 1–25. The table reports **held-out subjects 26–51 only**.

| Check | Enrollment samples | False accept | False reject |
|---|---:|---:|---:|
| Typing-signature phrase (step-up) | 10 | 36.6% | 21.7% |
| | **15** (what the UI collects) | **33.8%** | **19.0%** |
| | 20 | 30.5% | 21.0% |
| | 50 | 23.8% | 19.2% |
| | 200 | 23.5% | 5.3% |
| Free-text window (continuous) | 10 | 67.3% | 38.8% |
| | 15 | 68.0% | 22.8% |
| | 20 | 67.8% | 18.8% |
| | 50 | 65.0% | 11.4% |
| | 200 | 64.3% | 0.5% |

**Per-student threshold shift (off by default).** On top of the policy threshold (default 50), `profile_matcher.compute_adaptive_threshold` can shift each student's threshold by up to ±15 points (stricter for steady typists, more lenient for variable typists). Evaluated on the 7D CMU window task across held-out subjects 26–51 (`n=200` enrollment windows), shifting thresholds this way raised false accepts from **64.3%** (fixed threshold 50) to **66.1%** while barely changing false rejects (**0.4%** vs **0.5%**), because most users' window variance shifts their threshold downward. `adaptive_threshold` therefore ships **off (`false`)** by default, and admins can still toggle it under Settings / `PUT /admin/policy`.

**Adaptive phrase template.** In the app, every accepted step-up attempt is added to the user's phrase template, which is then refitted (newest 60 kept). Simulated on held-out subjects: enroll on 15 attempts, then feed the next attempts from the same early sessions through the verifier, then test on later days.

| Attempts after enrollment | False accept | False reject |
|---:|---:|---:|
| 0 (static template) | 33.8% | 19.0% |
| 20 | 22.5% | 24.2% |
| 50 | 20.4% | 19.6% |
| ~185 | 7.6% | 15.8% |

The trade-off: an impostor attempt that happens to be accepted is learned too. That's why re-enrollment is only allowed from a `NORMAL` session.

**How to read this**

- **Single attempts are noisy, especially across days.** With 15 enrollment attempts, one typed phrase is wrongly accepted about a third of the time and wrongly rejected about a fifth of the time. More data helps a lot. That's why the phrase template adapts (table above), and why the free-text window baseline adds trusted windows that pass the poisoning shield (up to 50).
- **The continuous window check is deliberately lenient** (low false rejects, high false accepts). It is a cheap, passive signal whose job is to notice large changes, like a different person or a scripted bot, without interrupting the real user. When three windows in a row look wrong, the state machine asks for the stronger, active phrase check instead of locking the user out.
- **These numbers are why TrustGuard is a continuous-verification layer, not a replacement for passwords or MFA.**

## 3. Feature consistency (train vs. serve)

The 7D window features are defined once in `ml/features.py` and mirrored in the browser by `windowFeatures()` in `frontend/modules/capture.js`. `ml/test_features.py` and `frontend/test_modules.test.js` check that both produce identical values for the same key timings. Two earlier mismatches were fixed:

- **Pause feature:** the browser never sent it, so it was always 0 in production but 0–9 in training. It is now sent as `pause_frequency` (pauses per 10 key transitions).
- **Typing speed:** in production it was computed from hold times only, about 2× higher than in training. It is now keys / (holds + flights) in both places.

## 4. Limitations

- The CMU data is a fixed password typed by volunteers in a lab. Free-text typing in a browser is noisier, and these results are not a substitute for an evaluation on real users of this app.
- The impostors in the benchmark are not trying to imitate the victim. Skilled imitation would raise false accepts.
- Keyboard, posture, fatigue and injury all change typing rhythm. The template adaptation and the step-up path exist for this reason.

## Reference

K. S. Killourhy and R. A. Maxion, "Comparing Anomaly-Detection Algorithms for Keystroke Dynamics," *IEEE/IFIP DSN*, 2009.
