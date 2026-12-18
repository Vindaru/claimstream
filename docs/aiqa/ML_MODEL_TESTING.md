# Testing a classic ML model: the claim-risk score

Personal project, synthetic members only. Code: `risk-model/`. CI job: `risk-model`.

The copilot and RAG work tests an LLM, whose output is text. This tests a **scoring model**: it gives each member
a 0-100 risk score for a high-cost claim (over $25,000) next year, and members scoring 20 or more are flagged for
care-management outreach. There is no text to grade: the tests check numbers, behaviour and fairness.

## The scenario

- **v1 champion**: logistic regression on age, tenure, prior claims, chronic conditions, ER visits, plan and state.
- **v2 challenger**: gradient-boosted trees on the same inputs **plus ZIP area**. Its AUC is higher, so on the
  headline number it looks like an upgrade.

The synthetic data has three things for the tests to find (see `data.py`): an interaction a linear model can't fully
capture (why v2's AUC is higher), two ZIP areas whose historical labels carry extra risk and where 80% of members
are in group "B" (a stand-in for a protected attribute that is never an input), and two columns that only exist
after the outcome (leakage bait).

## The layers (`checks.py`)

| # | Layer | What it checks | Gate |
|---|---|---|---|
| 1 | Data | schema, ranges, allowed values, missing, duplicate members, target is 0/1; leakage (future columns, any single column with AUC > 0.95) | must pass |
| 2 | Accuracy | AUC, precision/recall at the outreach threshold, calibration (Brier, expected calibration error) | AUC >= 0.75, ECE <= 0.02 |
| 3 | Slices | predicted vs actual rate per age band, plan, state (AUC per slice reported) | gap <= 3 points |
| 4 | Fairness | flag rate by group (four-fifths rule); ZIP proxy test: set every ZIP to the most common one and compare the score shift per group | ratio >= 0.8, proxy gap <= 1 point |
| 5 | Behaviour | invariance (name, member id), direction (one more claim or chronic condition never lowers the score), 0-100 at the extremes, invalid input rejected, deterministic | all pass |
| 6 | Explainability | permutation importance; top drivers must not include a proxy; per-member reason codes (v1) | no proxy in top 3 |
| 7 | Drift | PSI per input between training data and a production batch; unseen categories | monitoring alert, not a release gate |

Release rule (`model_eval.py`): the challenger replaces the champion only if it passes every layer **and** its AUC
is at least the champion's.

## Result (synthetic, 2026-12-18)

| | v1 champion | v2 challenger |
|---|---|---|
| AUC | 0.799 | **0.805** |
| Calibration error (ECE) | 0.010 | 0.012 |
| Precision / recall at score >= 20 | 36% / 48% | 40% / 44% |
| Worst slice calibration gap | -2.4 points (65+) | -2.9 points (65+) |
| Flag-rate ratio, group A vs B | 0.92 | **0.65** (A 9.5%, B 14.5%) |
| ZIP proxy: score shift A / B | n/a | +0.4 / +2.0 points |
| One more prior claim lowered the score | 0 of 1,000 members | **5 of 1,000** |
| Decision | | **KEEP champion** (fairness and behaviour failed) |

Drift monitor on a production batch with members 8 years older on average and a new state (AZ): age PSI 0.28,
state PSI 1.25 plus an unseen category, so it alerts.

## What the result teaches

- A higher AUC is not a release decision. v2 is more accurate overall and still fails two layers.
- The protected attribute was never an input, yet v2 flags group B 50% more often: ZIP carried it in. Removing the
  sensitive column is not enough; you test outcomes by group and test proxies.
- There is a real tension the test makes visible: v1 under-predicts risk in the two ZIP areas (10% predicted vs
  14-17% actual). Using ZIP fixes that calibration but creates disparate impact. That trade-off is a business,
  legal and compliance decision; the tests put numbers on it, they don't make it.
- Trees with no constraints can break common sense (more claims, lower score). Fixes: monotonic constraints, or a
  simpler model. A behaviour test catches it even when accuracy looks fine.
- Within one age band, AUC is naturally lower than overall (the main driver, age, barely varies), so slices are
  gated on calibration, not AUC.

## Run it

```bash
cd risk-model
pip install -r requirements.txt
python -m pytest -q          # 17 tests: each layer passes for the champion, and each check catches a broken case
python model_eval.py         # the comparison table and the release decision
```

Not covered here (ideas for later): serving the model behind an API with contract and latency tests, monotonic
constraints for a v3 challenger, SHAP values, real outcome feedback and retraining.
