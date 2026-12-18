"""Synthetic members for the claim-risk model. No real people: names, ids and outcomes are generated.

The model predicts whether a member will have a high-cost claim (over $25,000) next year, as a 0-100 risk score.

How the synthetic "truth" is built, so the tests have something real to find:
  * Risk rises with age, prior claims, chronic conditions and ER visits, falls slightly with tenure, and has an
    age x chronic-condition interaction (a linear model can't fully capture it; a tree model can).
  * Two 3-digit ZIP areas (337, 338) carry a small extra risk in the historical labels. 80% of members there belong
    to group "B". The group is a stand-in for a protected attribute (think race): it is never a model input and has
    no effect of its own, but ZIP can act as its proxy. That is the fairness trap the tests look for.
  * The raw extract also holds two columns that only exist after the outcome (paid amount next year, a case-manager
    flag set after the claim). Training on them would be leakage.
"""
import numpy as np
import pandas as pd

FEATURES = ["age", "tenure_years", "prior_claims_12m", "chronic_conditions", "er_visits_12m", "plan_type", "state"]
CHALLENGER_EXTRA = ["zip3"]  # the challenger also uses ZIP area
ID_COLUMNS = ["member_id", "name"]
PROTECTED = "group"  # never a model input; used only to test fairness
TARGET = "high_cost_next_year"
FUTURE_COLUMNS = ["paid_amount_next_year", "case_manager_assigned"]  # known only after the outcome

PLANS = ["Bronze", "Silver", "Gold"]
STATES = ["FL", "GA", "NC", "OH", "TX"]
ZIPS = ["320", "321", "330", "331", "335", "337", "338", "341"]
PROXY_ZIPS = {"337", "338"}
FIRST = ["Ana", "Ben", "Chen", "Dee", "Eli", "Fay", "Gus", "Hana", "Ivan", "Jo", "Kai", "Lena", "Mo", "Nia", "Omar"]
LAST = ["Diaz", "Smith", "Nguyen", "Patel", "Brown", "Khan", "Lopez", "Kim", "Okafor", "Rossi", "Shah", "Ward"]


def generate(n=20000, seed=42, age_shift=0.0, new_state=None):
    """age_shift and new_state make a 'production' batch that has drifted from the training data."""
    rng = np.random.default_rng(seed)
    zip3 = rng.choice(ZIPS, n, p=[0.16, 0.14, 0.14, 0.14, 0.14, 0.09, 0.09, 0.10])
    in_proxy = np.isin(zip3, list(PROXY_ZIPS))
    group = np.where(rng.random(n) < np.where(in_proxy, 0.8, 0.2), "B", "A")
    age = np.clip(rng.normal(47 + age_shift, 15, n), 18, 90).round()
    tenure = np.clip(rng.exponential(5, n), 0, 30).round(1)
    prior = rng.poisson(0.4 + age / 60, n)
    chronic = np.clip(rng.poisson(0.2 + (age - 18) / 45, n), 0, 6)
    er = rng.poisson(0.25 + 0.15 * chronic, n)
    plan = rng.choice(PLANS, n, p=[0.35, 0.45, 0.20])
    states = list(STATES) + ([new_state] if new_state else [])
    state = rng.choice(states, n)

    logit = (-3.6 + 0.03 * (age - 47) + 0.32 * prior + 0.35 * chronic + 0.30 * er - 0.03 * tenure
             + 0.02 * (age - 47) * chronic           # interaction
             + 0.7 * in_proxy                        # historical labels carry a ZIP effect
             + np.where(plan == "Gold", 0.15, 0.0))
    p = 1 / (1 + np.exp(-logit))
    y = (rng.random(n) < p).astype(int)
    paid = np.where(y == 1, rng.uniform(25_000, 120_000, n), rng.uniform(0, 24_000, n)).round(2)
    case_mgr = np.where(y == 1, rng.random(n) < 0.9, rng.random(n) < 0.05)

    return pd.DataFrame({
        "member_id": [f"M-{seed:02d}{i:06d}" for i in range(n)],
        "name": [f"{rng.choice(FIRST)} {rng.choice(LAST)}" for _ in range(n)],
        "age": age.astype(int), "tenure_years": tenure, "prior_claims_12m": prior, "chronic_conditions": chronic,
        "er_visits_12m": er, "plan_type": plan, "state": state, "zip3": zip3, PROTECTED: group,
        "paid_amount_next_year": paid, "case_manager_assigned": case_mgr, TARGET: y})
