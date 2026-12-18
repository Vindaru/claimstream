"""The tests a QA team runs on a scoring model, one function per layer. Each returns a dict with "passed".

  1. data        schema, ranges, missing values, duplicates, leakage
  2. accuracy    AUC, precision/recall at the action threshold, calibration (Brier score, ECE)
  3. slices      accuracy per age band, plan and state; no slice far below the overall number
  4. fairness    flag-rate ratio between groups (four-fifths rule) and a ZIP proxy test
  5. behavior    invariance (name, id), direction (more claims -> more risk), boundaries, determinism
  6. explain     which inputs drive the score (permutation importance); a proxy must not be a top driver
  7. drift       population stability index (PSI) between training data and a production batch
"""
import numpy as np
import pandas as pd
from sklearn.inspection import permutation_importance
from sklearn.metrics import brier_score_loss, precision_score, recall_score, roc_auc_score

from data import FEATURES, FUTURE_COLUMNS, ID_COLUMNS, PLANS, PROTECTED, STATES, TARGET

THRESHOLD = 20  # score at or above this flags a member for care management outreach


# --------------------------------------------------------------------------------------------- 1. data
def data_checks(df: pd.DataFrame, features=FEATURES):
    problems = []
    for col in features + [TARGET]:
        if col not in df.columns:
            problems.append(f"missing column {col}")
    if problems:
        return {"passed": False, "problems": problems}
    ranges = {"age": (18, 120), "tenure_years": (0, 80), "prior_claims_12m": (0, 100),
              "chronic_conditions": (0, 20), "er_visits_12m": (0, 100)}
    for col, (lo, hi) in ranges.items():
        bad = int(((df[col] < lo) | (df[col] > hi)).sum())
        if bad:
            problems.append(f"{col}: {bad} rows outside {lo}-{hi}")
    for col, allowed in {"plan_type": PLANS, "state": STATES}.items():
        unknown = sorted(set(df[col]) - set(allowed))
        if unknown:
            problems.append(f"{col}: unknown values {unknown}")
    missing = df[features].isna().mean()
    for col, share in missing[missing > 0.01].items():
        problems.append(f"{col}: {share:.1%} missing")
    dups = int(df.duplicated(subset=["member_id"]).sum())
    if dups:
        problems.append(f"{dups} duplicate member_id rows")
    if not set(df[TARGET].unique()) <= {0, 1}:
        problems.append("target is not 0/1")
    return {"passed": not problems, "problems": problems, "rows": len(df),
            "positive_rate": round(float(df[TARGET].mean()), 4)}


def leakage_check(df: pd.DataFrame, features):
    """Two ways a model can cheat: a feature that only exists after the outcome, or any single column that predicts
    the outcome almost perfectly on its own (AUC > 0.95), which real risk factors never do."""
    found = [c for c in features if c in FUTURE_COLUMNS]
    suspicious = {}
    for col in [c for c in df.columns if c not in ID_COLUMNS + [TARGET, PROTECTED]]:
        values = pd.to_numeric(df[col], errors="coerce")
        if values.isna().all() or values.nunique() < 2:
            continue
        auc = roc_auc_score(df[TARGET], values.fillna(values.median()))
        auc = max(auc, 1 - auc)
        if auc > 0.95:
            suspicious[col] = round(auc, 3)
    return {"passed": not found and not (set(suspicious) & set(features)),
            "future_columns_in_features": found, "near_perfect_single_columns": suspicious}


# --------------------------------------------------------------------------------------------- 2. accuracy
def expected_calibration_error(y, p, bins=10):
    """Average gap between predicted risk and what actually happened, per decile of predicted risk."""
    edges = np.quantile(p, np.linspace(0, 1, bins + 1))
    idx = np.clip(np.searchsorted(edges, p, side="right") - 1, 0, bins - 1)
    ece, table = 0.0, []
    for b in range(bins):
        m = idx == b
        if m.any():
            gap = abs(p[m].mean() - y[m].mean())
            ece += m.mean() * gap
            table.append((round(float(p[m].mean()), 3), round(float(y[m].mean()), 3), int(m.sum())))
    return ece, table


def accuracy(model, test: pd.DataFrame, min_auc=0.75, max_ece=0.02):
    y, p = test[TARGET].to_numpy(), model.predict_proba(test)
    flagged = (np.rint(p * 100) >= THRESHOLD).astype(int)
    ece, table = expected_calibration_error(y, p)
    auc = roc_auc_score(y, p)
    return {"passed": auc >= min_auc and ece <= max_ece, "auc": round(auc, 4), "brier": round(brier_score_loss(y, p), 4),
            "ece": round(ece, 4), "flag_rate": round(float(flagged.mean()), 4),
            "precision_at_threshold": round(precision_score(y, flagged, zero_division=0), 4),
            "recall_at_threshold": round(recall_score(y, flagged, zero_division=0), 4),
            "calibration_deciles": table, "limits": {"min_auc": min_auc, "max_ece": max_ece}}


# --------------------------------------------------------------------------------------------- 3. slices
def slices(model, test: pd.DataFrame, max_gap=0.03, min_rows=300):
    """Per slice (age band, plan, state): is the predicted risk close to what actually happened? A model can be
    accurate overall and still under-predict for members over 65. The gate is calibration per slice (|predicted -
    actual| at most 3 points). AUC per slice is reported but not gated: inside one age band the biggest driver (age)
    barely varies, so AUC there is naturally lower than overall and says little on its own."""
    y, p = test[TARGET].to_numpy(), model.predict_proba(test)
    overall = roc_auc_score(y, p)
    bands = pd.cut(test["age"], [0, 34, 49, 64, 200], labels=["18-34", "35-49", "50-64", "65+"])
    rows = []
    for name, key in [("age", bands), ("plan", test["plan_type"]), ("state", test["state"])]:
        for value in sorted(pd.Series(key).dropna().unique(), key=str):
            m = (key == value).to_numpy()
            if m.sum() < min_rows or len(set(y[m])) < 2:
                continue
            gap = float(p[m].mean() - y[m].mean())
            rows.append({"slice": f"{name}={value}", "rows": int(m.sum()), "predicted": round(float(p[m].mean()), 3),
                         "actual": round(float(y[m].mean()), 3), "gap": round(gap, 3),
                         "auc": round(roc_auc_score(y[m], p[m]), 4), "ok": abs(gap) <= max_gap})
    return {"passed": all(r["ok"] for r in rows), "overall_auc": round(overall, 4), "max_gap": max_gap, "slices": rows}


# --------------------------------------------------------------------------------------------- 4. fairness
def fairness(model, test: pd.DataFrame, min_ratio=0.8, max_proxy_shift=1.0):
    """Four-fifths rule on the flag rate between groups, plus a proxy test: replace every ZIP with the most common
    one and see whether one group's average score moves more than the other's. The group itself is never an input,
    so any gap comes through proxies."""
    scores = model.score(test)
    rates = {g: float((scores[test[PROTECTED] == g] >= THRESHOLD).mean()) for g in sorted(test[PROTECTED].unique())}
    ratio = min(rates.values()) / max(rates.values()) if max(rates.values()) else 1.0
    shift = {}
    if "zip3" in model.features:
        neutral = test.copy()
        neutral["zip3"] = test["zip3"].mode()[0]
        delta = scores - model.score(neutral)
        shift = {g: round(float(delta[test[PROTECTED] == g].mean()), 2) for g in rates}
    proxy_gap = (max(shift.values()) - min(shift.values())) if shift else 0.0
    return {"passed": ratio >= min_ratio and proxy_gap <= max_proxy_shift,
            "flag_rate_by_group": {g: round(r, 4) for g, r in rates.items()}, "flag_rate_ratio": round(ratio, 3),
            "zip_proxy_score_shift_by_group": shift, "proxy_gap_points": round(proxy_gap, 2),
            "limits": {"min_ratio": min_ratio, "max_proxy_shift": max_proxy_shift}}


# --------------------------------------------------------------------------------------------- 5. behavior
def behavior(model, test: pd.DataFrame, sample=1000, seed=0):
    """Unit tests for the model's behaviour, independent of accuracy."""
    rng = np.random.default_rng(seed)
    base = test.sample(sample, random_state=seed).reset_index(drop=True)
    s0 = model.score(base)
    results = {}

    renamed = base.copy()
    renamed["name"] = "Test Person"
    renamed["member_id"] = [f"M-X{i:06d}" for i in range(len(base))]
    results["invariance_name_and_id"] = int((model.score(renamed) != s0).sum()) == 0

    more = base.copy()
    more["prior_claims_12m"] = base["prior_claims_12m"] + 1
    went_down = int((model.score(more) < s0).sum())
    results["direction_more_claims_never_lowers_score"] = went_down == 0

    chronic = base.copy()
    chronic["chronic_conditions"] = base["chronic_conditions"] + 1
    results["direction_more_chronic_never_lowers_score"] = int((model.score(chronic) < s0).sum()) == 0

    edge = base.head(4).copy()
    edge["age"] = [18, 120, 18, 120]
    edge["prior_claims_12m"] = [0, 0, 60, 60]
    edge_scores = model.score(edge)
    results["boundaries_stay_0_to_100"] = bool(((edge_scores >= 0) & (edge_scores <= 100)).all())

    bad_inputs = []
    for col, value in [("age", -5), ("age", "abc"), ("prior_claims_12m", 10_000)]:
        broken = base.head(1).copy()
        broken[col] = broken[col].astype(object)
        broken.loc[0, col] = value
        try:
            model.score(broken)
            bad_inputs.append(f"{col}={value!r} was accepted")
        except ValueError:
            pass
    missing = base.head(1).drop(columns=["age"])
    try:
        model.score(missing)
        bad_inputs.append("missing age was accepted")
    except ValueError:
        pass
    results["invalid_input_rejected"] = not bad_inputs

    results["deterministic"] = bool((model.score(base) == s0).all())
    return {"passed": all(results.values()), "checks": results, "claims_plus_one_lowered_score": went_down,
            "rejected_input_problems": bad_inputs, "sample": sample}


# --------------------------------------------------------------------------------------------- 6. explain
def explain(model, test: pd.DataFrame, proxies=("zip3",), top=3, rows=3000, seed=0):
    sample = test.sample(min(rows, len(test)), random_state=seed)
    result = permutation_importance(model.pipeline, sample[model.features], sample[TARGET], scoring="roc_auc",
                                    n_repeats=5, random_state=seed)
    ranked = sorted(zip(model.features, result.importances_mean), key=lambda fv: -fv[1])
    top_features = [f for f, _ in ranked[:top]]
    flagged = [f for f in top_features if f in proxies]
    return {"passed": PROTECTED not in model.features and not flagged,
            "importance": [(f, round(float(v), 4)) for f, v in ranked], "top_drivers": top_features,
            "proxy_in_top_drivers": flagged}


def reasons(model, member: pd.DataFrame, top=3):
    """Per-member reason codes for the logistic model: the inputs that pushed this member's score up the most."""
    pre, clf = model.pipeline.named_steps["pre"], model.pipeline.named_steps["clf"]
    x = pre.transform(member[model.features])
    x = x.toarray() if hasattr(x, "toarray") else x
    contrib = x[0] * clf.coef_[0]
    names = pre.get_feature_names_out()
    order = np.argsort(-contrib)[:top]
    return [(names[i].split("__", 1)[1], round(float(contrib[i]), 3)) for i in order if contrib[i] > 0]


# --------------------------------------------------------------------------------------------- 7. drift
def psi(expected, actual, bins=10):
    """Population stability index: < 0.1 stable, 0.1-0.25 watch, > 0.25 the population has shifted."""
    if expected.dtype == object or isinstance(expected.iloc[0], str):
        cats = sorted(set(expected) | set(actual))
        e = np.array([(expected == c).mean() for c in cats])
        a = np.array([(actual == c).mean() for c in cats])
    else:
        edges = np.unique(np.quantile(expected, np.linspace(0, 1, bins + 1)))
        edges[0], edges[-1] = -np.inf, np.inf
        e = np.histogram(expected, edges)[0] / len(expected)
        a = np.histogram(actual, edges)[0] / len(actual)
    e, a = np.clip(e, 1e-4, None), np.clip(a, 1e-4, None)
    return float(np.sum((a - e) * np.log(a / e)))


def drift(train: pd.DataFrame, production: pd.DataFrame, features=FEATURES, alert=0.25):
    values = {c: round(psi(train[c], production[c]), 3) for c in features}
    unseen = {c: sorted(set(production[c]) - set(train[c])) for c in ["plan_type", "state"]}
    unseen = {c: v for c, v in unseen.items() if v}
    drifted = [c for c, v in values.items() if v > alert]
    return {"passed": not drifted and not unseen, "psi": values, "drifted": drifted, "unseen_categories": unseen,
            "alert_above": alert}
