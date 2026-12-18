"""pytest suite for the claim-risk model: every layer has a test that the current champion passes and, where it
matters, a test proving the check catches a broken model or bad data (a check that can't fail tests nothing)."""
import numpy as np
import pytest

import checks
import model_eval
from data import CHALLENGER_EXTRA, FEATURES, FUTURE_COLUMNS, PROTECTED, generate
from model import train_challenger, train_champion


@pytest.fixture(scope="session")
def train():
    return generate(20000, seed=42)


@pytest.fixture(scope="session")
def holdout(train):
    return generate(8000, seed=7)


@pytest.fixture(scope="session")
def champion(train):
    return train_champion(train)


@pytest.fixture(scope="session")
def challenger(train):
    return train_challenger(train)


# 1. data -------------------------------------------------------------------------------------------------------
def test_training_data_passes_data_checks(train):
    assert checks.data_checks(train)["passed"]


def test_data_checks_catch_bad_rows(train):
    bad = train.head(1000).copy()
    bad.loc[0, "age"] = 150
    bad.loc[1, "plan_type"] = "Platinum"
    bad.loc[2, "member_id"] = bad.loc[3, "member_id"]
    bad.loc[10:200, "tenure_years"] = np.nan
    problems = " | ".join(checks.data_checks(bad)["problems"])
    assert "age: 1 rows outside" in problems and "Platinum" in problems
    assert "duplicate member_id" in problems and "tenure_years" in problems


def test_no_future_columns_or_protected_attribute_in_features():
    for features in (FEATURES, FEATURES + CHALLENGER_EXTRA):
        assert not set(features) & set(FUTURE_COLUMNS) and PROTECTED not in features


def test_leakage_check_catches_a_future_column(train):
    result = checks.leakage_check(train, FEATURES + ["paid_amount_next_year"])
    assert not result["passed"] and result["future_columns_in_features"] == ["paid_amount_next_year"]
    assert checks.leakage_check(train, FEATURES)["passed"]


# 2. accuracy and calibration -------------------------------------------------------------------------------------
def test_champion_accuracy_and_calibration(champion, holdout):
    result = checks.accuracy(champion, holdout)
    assert result["passed"], result
    assert result["auc"] >= 0.75 and result["ece"] <= 0.02


def test_calibration_check_catches_an_overconfident_model(champion, holdout):
    class Doubled:
        features = champion.features

        def predict_proba(self, df):
            return np.clip(champion.predict_proba(df) * 2, 0, 1)

    assert not checks.accuracy(Doubled(), holdout)["passed"]


# 3. slices -------------------------------------------------------------------------------------------------------
def test_champion_is_calibrated_in_every_slice(champion, holdout):
    result = checks.slices(champion, holdout)
    assert result["passed"], [s for s in result["slices"] if not s["ok"]]


# 4. fairness -----------------------------------------------------------------------------------------------------
def test_champion_passes_four_fifths_rule(champion, holdout):
    assert checks.fairness(champion, holdout)["passed"]


def test_challenger_zip_proxy_is_caught(challenger, holdout):
    result = checks.fairness(challenger, holdout)
    assert not result["passed"]
    assert result["flag_rate_ratio"] < 0.8
    shift = result["zip_proxy_score_shift_by_group"]
    assert shift["B"] > shift["A"]  # ZIP raises group B's scores more: a proxy for the protected attribute


# 5. behaviour ----------------------------------------------------------------------------------------------------
def test_champion_behaviour(champion, holdout):
    result = checks.behavior(champion, holdout)
    assert result["passed"], result["checks"]


def test_invalid_input_is_rejected_not_scored(champion, holdout):
    row = holdout.head(1).copy()
    row["age"] = -5
    with pytest.raises(ValueError, match="age outside"):
        champion.score(row)


def test_challenger_breaks_the_direction_rule(challenger, holdout):
    # Trees with no monotonic constraint: one more prior claim lowers some members' scores.
    result = checks.behavior(challenger, holdout)
    assert not result["checks"]["direction_more_claims_never_lowers_score"]


# 6. explainability -----------------------------------------------------------------------------------------------
def test_top_drivers_are_clinical_and_no_proxy(champion, holdout):
    result = checks.explain(champion, holdout)
    assert result["passed"] and set(result["top_drivers"]) <= {"age", "chronic_conditions", "prior_claims_12m",
                                                               "er_visits_12m"}


def test_reason_codes_for_one_member(champion, holdout):
    member = holdout.iloc[[int(champion.score(holdout).argmax())]]
    names = [n for n, _ in checks.reasons(champion, member)]
    assert names and set(names) <= {"age", "chronic_conditions", "prior_claims_12m", "er_visits_12m", "tenure_years"}


# 7. drift --------------------------------------------------------------------------------------------------------
def test_drift_is_stable_for_same_population(train):
    assert checks.drift(train, generate(5000, seed=11))["passed"]


def test_drift_alert_on_older_members_and_new_state(train):
    result = checks.drift(train, generate(5000, seed=99, age_shift=8, new_state="AZ"))
    assert not result["passed"] and "age" in result["drifted"] and result["unseen_categories"] == {"state": ["AZ"]}


# release gate ----------------------------------------------------------------------------------------------------
def test_gate_keeps_champion_despite_higher_challenger_auc(champion, challenger, holdout):
    a, b = model_eval.evaluate(champion, holdout), model_eval.evaluate(challenger, holdout)
    assert b["accuracy"]["auc"] > a["accuracy"]["auc"]  # the headline number favours the challenger...
    decision, reasons = model_eval.decide(a, b)
    assert decision == "KEEP champion"  # ...but fairness and behaviour block it
    assert "fairness failed" in reasons and "behavior failed" in reasons
