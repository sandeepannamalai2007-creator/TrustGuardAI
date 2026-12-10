"""Reproducible biometric benchmark on the CMU Keystroke Dynamics dataset.

    python ml/benchmark.py

Protocol (Killourhy & Maxion, 2009 - the standard protocol for this dataset):
  * 51 subjects typed ".tie5Roanl" 400 times over 8 sessions.
  * Enrollment: each subject's first 200 repetitions (sessions 1-4).
  * Genuine test: the same subject's last 200 repetitions (sessions 5-8, later days).
  * Impostor test: the first 5 repetitions of each of the other 50 subjects (250 attempts).
  * Equal Error Rate (EER) and ROC-AUC are computed per subject, then averaged.

Outputs ml/evaluation_results/benchmark.json and ml/evaluation_results/det_curve.png.
Every number in README.md and docs/ML_EVALUATION.md comes from this script.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest
from sklearn.metrics import roc_auc_score, roc_curve
from sklearn.preprocessing import StandardScaler

BASE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE_DIR.parent))

from ml import verifier
from ml.features import (
    PLAUSIBILITY_FEATURES,
    WINDOW_FEATURES,
    cmu_phrase_features,
    cmu_window_features,
)

DATASET = BASE_DIR / "data" / "DSL-StrongPasswordData.csv"
OUT_DIR = BASE_DIR / "evaluation_results"
N_ENROLL, N_IMPOSTOR = 200, 5
SEED = 42


def plausibility_factor(global_score: float, floor: float = 20.0) -> float:
    """Candidate design that was evaluated and rejected: scale the personal score
    down (to at most half) when the global model finds the window very unusual."""
    return 1.0 if global_score >= floor else 0.5 + 0.5 * max(global_score, 0.0) / floor


def eer_auc(genuine: np.ndarray, impostor: np.ndarray) -> tuple[float, float]:
    """Higher score = more likely genuine."""
    y = np.r_[np.ones(len(genuine)), np.zeros(len(impostor))]
    s = np.r_[genuine, impostor]
    fpr, tpr, _ = roc_curve(y, s)
    fnr = 1 - tpr
    i = int(np.nanargmin(np.abs(fnr - fpr)))
    return float((fpr[i] + fnr[i]) / 2), float(roc_auc_score(y, s))


class Bench:
    def __init__(self, df: pd.DataFrame):
        self.subjects = list(df["subject"].unique())
        self.rows = {s: np.flatnonzero(df["subject"].to_numpy() == s) for s in self.subjects}
        win_df = cmu_window_features(df)
        self.window = win_df[PLAUSIBILITY_FEATURES].to_numpy()
        self.window13 = win_df[WINDOW_FEATURES].to_numpy()
        self.phrase = cmu_phrase_features(df)

    def split(self, X, s, n_enroll=N_ENROLL):
        r = self.rows[s]
        enroll, genuine = X[r[:n_enroll]], X[r[N_ENROLL:]]
        impostor = np.vstack([X[self.rows[o][:N_IMPOSTOR]] for o in self.subjects if o != s])
        return enroll, genuine, impostor

    def evaluate(self, X, make_scorer, pooled_roc=False):
        eers, aucs, gen_all, imp_all = [], [], [], []
        for s in self.subjects:
            enroll, genuine, impostor = self.split(X, s)
            score = make_scorer(enroll)
            g, i = score(genuine), score(impostor)
            e, a = eer_auc(g, i)
            eers.append(e)
            aucs.append(a)
            if pooled_roc:
                # z-normalise per user so the pooled ROC curve is meaningful
                mu, sd = g.mean(), g.std() + 1e-9
                gen_all.append((g - mu) / sd)
                imp_all.append((i - mu) / sd)
        res = {
            "eer_percent": round(100 * float(np.mean(eers)), 1),
            "eer_sd_percent": round(100 * float(np.std(eers)), 1),
            "auc": round(float(np.mean(aucs)), 3),
        }
        if pooled_roc:
            res["_roc"] = (np.concatenate(gen_all), np.concatenate(imp_all))
        return res

    def operating_point(self, X, n_enroll, margin, threshold=50.0, prior_scale=None, prior_weight=0.0):
        """FAR / FRR of the production verifier at its default threshold.

        The verifier's quantile/margins were tuned on subjects 1-25, so this is
        reported on the held-out subjects 26-51 only.
        """
        far, frr = [], []
        for s in self.subjects[25:]:
            enroll, genuine, impostor = self.split(X, s, n_enroll)
            t = verifier.fit(enroll, margin=margin, prior_scale=prior_scale, prior_weight=prior_weight)
            frr.append(np.mean(verifier.similarity_many(t, genuine) < threshold))
            far.append(np.mean(verifier.similarity_many(t, impostor) >= threshold))
        return {
            "enrollment_samples": n_enroll,
            "far_percent": round(100 * float(np.mean(far)), 1),
            "frr_percent": round(100 * float(np.mean(frr)), 1),
        }


def adaptive_phrase(b: Bench, extra: int, n_enroll: int = 15, cap: int = 60, threshold: float = 52.0):
    """Production phrase template that also learns from accepted attempts.

    Enroll on n_enroll attempts, then feed the subject's next `extra` attempts (same
    early sessions) through the verifier; accepted ones are added and the template
    is refitted (keeping the newest `cap`). Tested on later sessions, held-out subjects.
    """
    far, frr = [], []
    for s in b.subjects[25:]:
        r = b.rows[s]
        samples = list(b.phrase[r[:n_enroll]])
        t = verifier.fit(samples, margin=verifier.PHRASE_MARGIN)
        for x in b.phrase[r[n_enroll:n_enroll + extra]]:
            if verifier.similarity(t, x) >= threshold:
                samples = (samples + [x])[-cap:]
                t = verifier.fit(samples, margin=verifier.PHRASE_MARGIN)
        _, genuine, impostor = b.split(b.phrase, s)
        frr.append(np.mean(verifier.similarity_many(t, genuine) < threshold))
        far.append(np.mean(verifier.similarity_many(t, impostor) >= threshold))
    return {
        "enrollment_samples": n_enroll,
        "later_attempts": extra,
        "far_percent": round(100 * float(np.mean(far)), 1),
        "frr_percent": round(100 * float(np.mean(frr)), 1),
    }


def adaptive_window(b: Bench, n_enroll: int = 200) -> dict:
    """Evaluate profile_matcher.compute_adaptive_threshold on 13D CMU windows (held-out subjects 26-51)."""
    far_fixed, frr_fixed, far_ad, frr_ad = [], [], [], []
    for s in b.subjects[25:]:
        enroll, genuine, impostor = b.split(b.window13, s, n_enroll)
        t = verifier.fit(
            enroll,
            margin=verifier.WINDOW_MARGIN,
            prior_scale=verifier.WINDOW_PRIOR_SCALE,
            prior_weight=verifier.WINDOW_PRIOR_WEIGHT,
        )
        std_dwell = float(np.std(enroll[:, 0])) / 20.0
        std_flight = float(np.std(enroll[:, 2])) / 40.0
        std_speed = (float(np.std(enroll[:, 4])) / 1.5) if len(enroll) >= 3 else 0.5
        instability = (std_dwell + std_flight + std_speed + 0.5) / 4.0
        ad_t = round(max(35.0, min(65.0, 60.0 - 15.0 * min(instability, 1.5))), 1)
        g_scores = verifier.similarity_many(t, genuine)
        i_scores = verifier.similarity_many(t, impostor)
        frr_fixed.append(np.mean(g_scores < 50.0))
        far_fixed.append(np.mean(i_scores >= 50.0))
        frr_ad.append(np.mean(g_scores < ad_t))
        far_ad.append(np.mean(i_scores >= ad_t))
    return {
        "enrollment_samples": n_enroll,
        "fixed_50": {"far_percent": round(100 * float(np.mean(far_fixed)), 1), "frr_percent": round(100 * float(np.mean(frr_fixed)), 1)},
        "adaptive": {"far_percent": round(100 * float(np.mean(far_ad)), 1), "frr_percent": round(100 * float(np.mean(frr_ad)), 1)},
    }


def session_takeover_simulation(b: Bench, n_windows: int = 120) -> dict:
    """Simulate a 10-minute (120 x 5s) continuous session and impostor takeovers on held-out subjects 26-51.

    Both genuine users and impostors run under the exact same adaptation rule (no label leakage).
    """
    held_out = b.subjects[25:]

    def _simulate(
        X, *, n_enroll, margin, prior_scale, prior_weight, use_ewma, tries, step_reps, phrase_thr, lock_on_phrase_fail
    ):
        def _run_stream(w_en_pool, p_en, w_stream, p_stream):
            base = list(w_en_pool[:n_enroll])
            t_w = verifier.fit(base, margin=margin, prior_scale=prior_scale, prior_weight=prior_weight)
            t_p = verifier.fit(list(p_en), margin=verifier.PHRASE_MARGIN)
            state, low, high, ewma, done, fails = "NORMAL", 0, 0, None, False, 0
            flagged, challenged, ever_passed, pi = False, False, False, 0

            for w in w_stream[:n_windows]:
                if state == "LOCKED":
                    break
                sim = verifier.similarity(t_w, w)
                if use_ewma:
                    ewma = sim if ewma is None else (0.45 * sim + 0.55 * ewma)
                    metric = ewma
                else:
                    metric = sim
                if not flagged:
                    if metric < 50.0:
                        low += 1
                        high = 0
                        if low >= 3:
                            old = state
                            state = {"NORMAL": "SUSPICIOUS", "SUSPICIOUS": "HIGH_RISK", "HIGH_RISK": "LOCKED"}[state]
                            low = 0
                            if state != old:
                                done = False
                    else:
                        high += 1
                        low = 0
                        if high >= 2 and state != "NORMAL":
                            state = "SUSPICIOUS" if state == "HIGH_RISK" else "NORMAL"
                            if state == "NORMAL":
                                done = False
                            high = 0
                    min_h = 2 if use_ewma else 3
                    min_t = 60.0 if use_ewma else 70.0
                    if state == "NORMAL" and high >= min_h and sim >= min_t:
                        base = (base + [w])[-50:]
                        t_w = verifier.fit(base, margin=margin, prior_scale=prior_scale, prior_weight=prior_weight)
                if state == "LOCKED":
                    break
                if state in ("SUSPICIOUS", "HIGH_RISK") and not done and not flagged:
                    challenged = True
                    while fails < tries:
                        scores = []
                        for _ in range(step_reps):
                            scores.append(verifier.similarity(t_p, p_stream[pi % len(p_stream)]))
                            pi += 1
                        if min(scores) >= phrase_thr:
                            state, low, high, ewma, done, fails = "NORMAL", 0, 0, 100.0, True, 0
                            ever_passed = True
                            break
                        fails += 1
                        if fails >= tries:
                            if lock_on_phrase_fail:
                                state = "LOCKED"
                            else:
                                state = "HIGH_RISK"
                                flagged = True
                                low = 0
                                high = 0
                            break
            caught = (state == "LOCKED") or flagged
            return challenged, ever_passed, state == "LOCKED", flagged, caught

        rng = np.random.default_rng(SEED)
        g_chal, g_lock, g_flag, g_phrase_lock = [], [], [], []
        i_chal, i_pass, i_lock, i_flag, i_caught = [], [], [], [], []
        attempts_per_challenge = tries * step_reps
        for s in held_out:
            r = b.rows[s]
            w_en_pool, w_gen = X[r[:N_ENROLL]], X[r[N_ENROLL:]]
            p_en, p_gen = b.phrase[r[:15]], b.phrase[r[N_ENROLL:]]

            t_p = verifier.fit(list(p_en), margin=verifier.PHRASE_MARGIN)
            p_scores = verifier.similarity_many(t_p, p_gen)
            chunks = [p_scores[k : k + attempts_per_challenge] for k in range(0, len(p_scores) - attempts_per_challenge + 1, attempts_per_challenge)]
            if lock_on_phrase_fail and chunks:
                g_phrase_lock.append(np.mean([
                    all(min(c[t * step_reps : (t + 1) * step_reps]) < phrase_thr for t in range(tries))
                    for c in chunks
                ]))
            else:
                g_phrase_lock.append(0.0)

            gc, _, gl, gf, _ = _run_stream(w_en_pool, p_en, w_gen, p_gen)
            g_chal.append(gc)
            g_lock.append(gl)
            g_flag.append(gf)
            others = [o for o in held_out if o != s]
            for o in rng.choice(others, size=15, replace=False):
                ro = b.rows[o][:N_ENROLL]
                ic, ip, il, iflag, icaught = _run_stream(w_en_pool, p_en, X[ro], b.phrase[ro])
                i_chal.append(ic)
                i_pass.append(ip)
                i_lock.append(il)
                i_flag.append(iflag)
                i_caught.append(icaught)

        return {
            "impostor_challenged_percent": round(100 * float(np.mean(i_chal)), 1),
            "impostor_passed_stepup_percent": round(100 * float(np.mean(i_pass)), 1),
            "impostor_caught_percent": round(100 * float(np.mean(i_caught)), 1),
            "impostor_locked_percent": round(100 * float(np.mean(i_lock)), 1),
            "impostor_flagged_percent": round(100 * float(np.mean(i_flag)), 1),
            "genuine_challenged_percent": round(100 * float(np.mean(g_chal)), 1),
            "genuine_locked_percent": round(100 * float(np.mean(g_lock)), 1),
            "genuine_flagged_percent": round(100 * float(np.mean(g_flag)), 1),
            "genuine_phrase_lock_if_challenged_percent": round(100 * float(np.mean(g_phrase_lock)), 1),
        }

    return {
        "windows_simulated": n_windows,
        "legacy_7d_enroll5_tries5": _simulate(
            b.window, n_enroll=5, margin=3.5, prior_scale=None, prior_weight=0.0,
            use_ewma=False, tries=5, step_reps=1, phrase_thr=50.0, lock_on_phrase_fail=True,
        ),
        "hardened_13d_enroll15_phrase_locks": _simulate(
            b.window13, n_enroll=15, margin=verifier.WINDOW_MARGIN,
            prior_scale=verifier.WINDOW_PRIOR_SCALE, prior_weight=verifier.WINDOW_PRIOR_WEIGHT,
            use_ewma=True, tries=2, step_reps=2, phrase_thr=52.0, lock_on_phrase_fail=True,
        ),
        "hardened_13d_enroll15_proctor_flag": _simulate(
            b.window13, n_enroll=15, margin=verifier.WINDOW_MARGIN,
            prior_scale=verifier.WINDOW_PRIOR_SCALE, prior_weight=verifier.WINDOW_PRIOR_WEIGHT,
            use_ewma=True, tries=2, step_reps=2, phrase_thr=52.0, lock_on_phrase_fail=False,
        ),
    }


def scaled_manhattan(enroll):
    t = verifier.fit(enroll)
    return lambda X: verifier.similarity_many(t, X)


def mahalanobis(enroll):
    mu = enroll.mean(0)
    inv = np.linalg.pinv(np.cov(enroll, rowvar=False))
    return lambda X: -np.einsum("ij,jk,ik->i", X - mu, inv, X - mu)


def per_user_isolation_forest(enroll):
    sc = StandardScaler().fit(enroll)
    m = IsolationForest(n_estimators=200, random_state=SEED).fit(sc.transform(enroll))
    return lambda X: m.decision_function(sc.transform(X))


def main():
    df = pd.read_csv(DATASET)
    b = Bench(df)

    # Global model trained on every subject's enrollment data (the previous production design).
    pooled = np.vstack([b.split(b.window, s)[0] for s in b.subjects])
    g_scaler = StandardScaler().fit(pooled)
    g_model = IsolationForest(n_estimators=300, contamination=0.05, random_state=SEED).fit(
        g_scaler.transform(pooled)
    )
    g_raw = g_model.decision_function(g_scaler.transform(pooled))
    p_min, p_max = np.percentile(g_raw, [5, 95])

    def global_iso(_enroll):
        return lambda X: g_model.decision_function(g_scaler.transform(X))

    def global_trust(X):
        raw = g_model.decision_function(g_scaler.transform(X))
        return np.clip((raw - p_min) / (p_max - p_min) * 100, 0, 100)

    def old_blend(enroll):  # previous production formula: 0.7 * global + 0.3 * personal
        personal = scaled_manhattan(enroll)
        return lambda X: 0.7 * global_trust(X) + 0.3 * personal(X)

    def gated(enroll):  # rejected formula: personal score x plausibility gate
        personal = scaled_manhattan(enroll)
        return lambda X: personal(X) * np.array([plausibility_factor(v) for v in global_trust(X)])

    detectors = [
        ("previous", "Global Isolation Forest (all users)", "7D window", b.window, global_iso),
        ("previous", "0.7 x global IF + 0.3 x personal profile", "7D window", b.window, old_blend),
        ("previous", "Per-user scaled Manhattan", "7D window", b.window, scaled_manhattan),
        ("rejected", "Per-user scaled Manhattan + global plausibility gate", "7D window", b.window, gated),
        ("current", "Per-user scaled Manhattan", "13D window (quantiles)", b.window13, scaled_manhattan),
        ("alternative", "Per-user Mahalanobis", "31D phrase timings", b.phrase, mahalanobis),
        ("alternative", "Per-user Isolation Forest", "31D phrase timings", b.phrase, per_user_isolation_forest),
        ("current", "Per-user scaled Manhattan", "31D phrase timings", b.phrase, scaled_manhattan),
    ]

    results, rocs = [], {}
    for role, name, feats, X, maker in detectors:
        r = b.evaluate(X, maker, pooled_roc=role in ("previous", "current"))
        roc = r.pop("_roc", None)
        if roc is not None:
            rocs[f"{name} ({feats})"] = roc
        results.append({"role": role, "detector": name, "features": feats, **r})
        print(f"{role:<11} {name:<48} {feats:<24} EER {r['eer_percent']:>5.1f}% (sd {r['eer_sd_percent']:>4.1f})  AUC {r['auc']:.3f}")

    operating = {
        "phrase": [b.operating_point(b.phrase, n, verifier.PHRASE_MARGIN, threshold=52.0) for n in (10, 15, 20, 50, 200)],
        "window": [
            b.operating_point(
                b.window13, n, verifier.WINDOW_MARGIN,
                prior_scale=verifier.WINDOW_PRIOR_SCALE, prior_weight=verifier.WINDOW_PRIOR_WEIGHT,
            )
            for n in (10, 15, 20, 50, 200)
        ],
    }
    operating["phrase_adaptive"] = [adaptive_phrase(b, extra) for extra in (0, 20, 50, 185)]
    operating["window_adaptive_threshold"] = adaptive_window(b, 200)
    operating["session_takeover_10min"] = session_takeover_simulation(b)
    wat = operating["window_adaptive_threshold"]
    sim = operating["session_takeover_10min"]
    print(f"window adaptive threshold (n=200): fixed50 FAR {wat['fixed_50']['far_percent']}% FRR {wat['fixed_50']['frr_percent']}% | "
          f"adaptive FAR {wat['adaptive']['far_percent']}% FRR {wat['adaptive']['frr_percent']}%")
    print(
        f"10-min simulation (symmetric adapt; legacy vs phrase-lock vs proctor-flag): "
        f"imp_caught {sim['legacy_7d_enroll5_tries5']['impostor_caught_percent']}% -> "
        f"{sim['hardened_13d_enroll15_phrase_locks']['impostor_caught_percent']}% -> "
        f"{sim['hardened_13d_enroll15_proctor_flag']['impostor_caught_percent']}% | "
        f"imp_pass {sim['legacy_7d_enroll5_tries5']['impostor_passed_stepup_percent']}% -> "
        f"{sim['hardened_13d_enroll15_proctor_flag']['impostor_passed_stepup_percent']}% | "
        f"gen_chal {sim['legacy_7d_enroll5_tries5']['genuine_challenged_percent']}% -> "
        f"{sim['hardened_13d_enroll15_proctor_flag']['genuine_challenged_percent']}% | "
        f"gen_lock_if_chal {sim['hardened_13d_enroll15_phrase_locks']['genuine_phrase_lock_if_challenged_percent']}% -> "
        f"{sim['hardened_13d_enroll15_proctor_flag']['genuine_phrase_lock_if_challenged_percent']}%"
    )
    for r in operating["phrase_adaptive"]:
        print(f"adaptive phrase, 15 enroll + {r['later_attempts']:>3} attempts: FAR {r['far_percent']:>5.1f}%  FRR {r['frr_percent']:>5.1f}%")
    for kind, rows in list(operating.items())[:2]:
        for r in rows:
            print(f"threshold {52 if kind == 'phrase' else 50}, {kind:<6} n={r['enrollment_samples']:>3}: FAR {r['far_percent']:>5.1f}%  FRR {r['frr_percent']:>5.1f}%")

    OUT_DIR.mkdir(exist_ok=True)
    report = {
        "dataset": "CMU DSL-StrongPasswordData (51 subjects x 400 repetitions)",
        "protocol": {
            "enrollment": "first 200 repetitions of the subject",
            "genuine_test": "last 200 repetitions of the subject (later sessions)",
            "impostor_test": "first 5 repetitions of each of the other 50 subjects",
            "aggregation": "EER and AUC per subject, averaged over subjects",
        },
        "detectors": results,
        "operating_point_threshold_50": {
            "note": "verifier margins & prior scales tuned on subjects 1-25; reported on held-out subjects 26-51",
            "phrase_margin": verifier.PHRASE_MARGIN,
            "window_margin": verifier.WINDOW_MARGIN,
            **operating,
        },
    }
    (OUT_DIR / "benchmark.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    plot_roc(rocs, OUT_DIR / "det_curve.png")
    print(f"Wrote {OUT_DIR / 'benchmark.json'} and {OUT_DIR / 'det_curve.png'}")


def plot_roc(rocs: dict, path: Path):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(6.4, 5.2), dpi=150)
    for label, (g, i) in rocs.items():
        y = np.r_[np.ones(len(g)), np.zeros(len(i))]
        fpr, tpr, _ = roc_curve(y, np.r_[g, i])
        ax.plot(fpr * 100, (1 - tpr) * 100, lw=1.8, label=label)
    ax.plot([0, 100], [0, 100], color="#94a3b8", lw=0.8, ls=":")
    ax.set_xlabel("False accept rate (%)")
    ax.set_ylabel("False reject rate (%)")
    ax.set_xlim(0, 60)
    ax.set_ylim(0, 60)
    ax.set_title("Detection error trade-off, CMU benchmark (pooled, per-user normalised)", fontsize=9)
    ax.grid(alpha=0.25)
    ax.legend(fontsize=7, loc="upper right")
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


if __name__ == "__main__":
    main()
