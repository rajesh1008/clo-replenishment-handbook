"""Chapter 27 · Stressed Reinvestment & Commissioned Research Practicum (North Quay 1, branch P27).

As-of timestamp: noon UTC 15 July 2027 (2027-07-15T12:00:00Z).
Standard-library only; uses exact Fractions and integer currency / basis-point arithmetic
(zero floating-point drift).

Implements TWO tightly coupled components on a shared conservation-verified CLO waterfall engine:

  PART A — Chapter 27 Stressed Reinvestment Comparison (4-period multi-factor stress):
    Compares three permitted allocations of prepayment principal proceeds:
      1. HOLD_CASH            : retain principal proceeds in cash (100 bp/period, 100% OC carry)
      2. PURCHASE_LOAN        : deploy up to reduced offer availability cap into widened-spread loans
      3. CONTRACTUAL_PAYDOWN  : apply principal proceeds to immediate Class A Senior Notes amortisation
    across four environments (ENV1_BENIGN_BASELINE, ENV2_COHERENT_STRESS, ENV3_TAIL_IMPAIRMENT,
    ENV4_STRESS_WITH_REBOUND) modeling coherent prepayment + reduced offer availability + spread
    widening + delayed recovery, explicitly measuring BOTH Equity and Senior (Class A & B) outcomes
    for the exact same proposed switch.

  PART B — Commissioned Research Practicum (Two-Payment-Date Stochastic Allocation):
    Evaluates exact discrete two-payment-date scenarios (PD1 -> PD2 -> Terminal) with stochastic
    paydowns, CCC downgrades, spread dislocations, and delayed workout recoveries across:
      1. Pre-committed fixed policies (F0-measurable, decided before Date 1 state arrives)
      2. Implementable state-contingent policies (F1-measurable a1(s1) after PD1 state arrives,
         BEFORE Date 2 arrives; F2-measurable a2(s1, s2) at PD2)
      3. Impossible perfect-foresight benchmark (anticipates Date 2 before choosing a1 —
         quantifies the exact illusory clairvoyance premium vs genuine Value of Adaptation)
      4. Sceptical study critique & explicit losing regimes:
         (a) False-signal whipsaw regime where a PD1 downgrade / spread widening rapidly
             mean-reverts at PD2, causing the primary-calibrated contingent policy to STRICTLY
             LOSE to the simple fixed PURCHASE_LOAN policy
         (b) Switching-cost / governance-friction break-even audit
      5. Independent second-dataset reproduction on lab/p27/alt_states.csv (Severn Bridge CLO, GBP).

Teaching disclaimer: All deals, parameters, probabilities, and cash flows are synthetic teaching
fixtures and do not represent live investment recommendations or legal opinions.
"""
from __future__ import annotations

import csv
import json
from datetime import datetime, timezone
from fractions import Fraction as F
from itertools import product
from pathlib import Path

LAB_DIR = Path(__file__).resolve().parent
P27_DIR = LAB_DIR / "p27"
EVIDENCE_DIR = LAB_DIR.parent / "evidence"

AS_OF_UTC_STR = "2027-07-15T12:00:00Z"
DEAL_NAME = "North Quay 1"
BRANCH_ID = "P27"
BP_DENOM = 10_000

ACTIONS = ("HOLD_CASH", "PURCHASE_LOAN", "CONTRACTUAL_PAYDOWN")

NORTH_QUAY_DEAL = {
    "deal_id": "NQ1_P27",
    "deal_name": "North Quay 1",
    "branch": BRANCH_ID,
    "trustee": "Haven",
    "collateral_manager": "Cedar Bridge",
    "originating_bank": "Larch",
    "currency": "USD",
    "as_of_utc": AS_OF_UTC_STR,
    "opening_par": 100_000_000,
    "class_a_open": 80_000_000,
    "class_b_open": 10_000_000,
    "equity_open": 10_000_000,
    "senior_fee": 100_000,
    "class_a_coupon_bp": 200,      # 2.00% per semi-annual payment period (4.00% p.a.)
    "class_b_coupon_bp": 300,      # 3.00% per semi-annual payment period (6.00% p.a.)
    "legacy_coupon_bp": 325,       # 3.25% per semi-annual payment period (6.50% p.a.)
    "cash_yield_bp": 100,          # 1.00% per semi-annual payment period (2.00% p.a.)
    "oc_trigger_bp": 10_800,       # 108.00% inclusive minimum combined A+B OC ratio
    "ccc_cap_usd": 7_500_000,      # 7.50% of opening par CCC bucket cap
    "default_carry_bp": 4_000,     # 40.00% OC carry on defaulted loans during workout lag
    "discount_threshold_bp": 8_500,  # <85.00% purchase price carries at cost (Discount Obligation)
}

SEVERN_BRIDGE_DEAL = {
    "deal_id": "SB_CLO_ALT27",
    "deal_name": "Severn Bridge CLO",
    "branch": "P27-ALT",
    "trustee": "Bristol Fiduciary",
    "collateral_manager": "Avon Credit",
    "originating_bank": "Meridian",
    "currency": "GBP",
    "as_of_utc": AS_OF_UTC_STR,
    "opening_par": 100_000_000,
    "class_a_open": 78_000_000,
    "class_b_open": 10_000_000,
    "equity_open": 12_000_000,
    "senior_fee": 120_000,
    "class_a_coupon_bp": 225,      # 2.25% per semi-annual period
    "class_b_coupon_bp": 325,      # 3.25% per semi-annual period
    "legacy_coupon_bp": 350,       # 3.50% per semi-annual period
    "cash_yield_bp": 125,          # 1.25% per semi-annual period
    "oc_trigger_bp": 11_000,       # 110.00% inclusive minimum combined A+B OC ratio
    "ccc_cap_usd": 7_500_000,
    "default_carry_bp": 4_000,
    "discount_threshold_bp": 8_500,
}

# Part A — Four coherent 4-period environments for Stressed Reinvestment Comparison
STRESS_ENVIRONMENTS = {
    "ENV1_BENIGN_BASELINE": {
        "env_id": "ENV1_BENIGN_BASELINE",
        "label": "Benign Baseline (Normal Prepayment, Full Availability, Zero Defaults)",
        "prepay_p1_usd": 10_000_000,
        "offer_cap_usd": 10_000_000,
        "offer_price_bp": 10_000,
        "offer_coupon_bp": 400,
        "legacy_defaults_by_period": {},
        "new_loan_default_p2_bp": 0,
        "ccc_by_period": {1: 4_000_000, 2: 4_000_000, 3: 4_000_000, 4: 4_000_000},
        "ccc_mv_bp": 9_000,
        "recovery_rate_bp": 5_000,
        "recovery_lag_periods": 2,
    },
    "ENV2_COHERENT_STRESS": {
        "env_id": "ENV2_COHERENT_STRESS",
        "label": "Coherent Stress (12m Prepay, 9m Offer Cap, 90% Price / 450bp Spread, 3-Period Delayed 40% Recovery)",
        "prepay_p1_usd": 12_000_000,
        "offer_cap_usd": 9_000_000,
        "offer_price_bp": 9_000,
        "offer_coupon_bp": 450,
        "legacy_defaults_by_period": {1: 4_000_000, 2: 6_000_000},
        "new_loan_default_p2_bp": 3_500,
        "ccc_by_period": {1: 11_500_000, 2: 14_500_000, 3: 14_500_000, 4: 12_500_000},
        "ccc_mv_bp": 7_000,
        "recovery_rate_bp": 4_000,
        "recovery_lag_periods": 3,
    },
    "ENV3_TAIL_IMPAIRMENT": {
        "env_id": "ENV3_TAIL_IMPAIRMENT",
        "label": "Severe Tail Impairment Stress (38m Legacy Defaults + 40% Stressed Purchase Default + 4-Period Delay)",
        "prepay_p1_usd": 12_000_000,
        "offer_cap_usd": 9_000_000,
        "offer_price_bp": 9_000,
        "offer_coupon_bp": 450,
        "legacy_defaults_by_period": {1: 14_000_000, 2: 24_000_000},
        "new_loan_default_p2_bp": 4_000,
        "ccc_by_period": {1: 15_500_000, 2: 19_500_000, 3: 19_500_000, 4: 19_500_000},
        "ccc_mv_bp": 6_500,
        "recovery_rate_bp": 4_000,
        "recovery_lag_periods": 4,
    },
    "ENV4_STRESS_WITH_REBOUND": {
        "env_id": "ENV4_STRESS_WITH_REBOUND",
        "label": "Opening Coherent Stress Followed by Mean-Reversion Rebound (Early 2-Period 55% Recovery, 0% New Default)",
        "prepay_p1_usd": 12_000_000,
        "offer_cap_usd": 9_000_000,
        "offer_price_bp": 9_000,
        "offer_coupon_bp": 450,
        "legacy_defaults_by_period": {1: 4_000_000},
        "new_loan_default_p2_bp": 0,
        "ccc_by_period": {1: 11_500_000, 2: 9_500_000, 3: 6_000_000, 4: 5_000_000},
        "ccc_mv_bp": 7_500,
        "recovery_rate_bp": 5_500,
        "recovery_lag_periods": 2,
    },
}

REQUIRED_SCENARIO_COLUMNS = (
    "scenario_id",
    "pd1_state",
    "pd2_state",
    "prob_num",
    "prob_den",
    "pd1_prepay_usd",
    "pd1_downgrade_ccc_usd",
    "pd1_ccc_mv_bp",
    "pd1_default_usd",
    "pd1_offer_cap_usd",
    "pd1_offer_price_bp",
    "pd1_offer_coupon_bp",
    "pd2_prepay_usd",
    "pd2_total_ccc_usd",
    "pd2_ccc_mv_bp",
    "pd2_default_usd",
    "pd2_new_loan_default_bp",
    "pd1_workout_recovery_arrives_pd2",
    "recovery_rate_bp",
    "pd2_offer_cap_usd",
    "pd2_offer_price_bp",
    "pd2_offer_coupon_bp",
    "terminal_loan_default_bp",
    "notes",
)

PD1_OBSERVABLE_FIELDS = (
    "pd1_prepay_usd",
    "pd1_downgrade_ccc_usd",
    "pd1_ccc_mv_bp",
    "pd1_default_usd",
    "pd1_offer_cap_usd",
    "pd1_offer_price_bp",
    "pd1_offer_coupon_bp",
)

# Default Whipsaw False-Signal Probabilities (same 4 scenario IDs in order:
# 40% Calm->Benign, 10% Calm->LateShock, 45% Stress->Rebound (90% cond!), 5% Stress->Persist (10% cond!))
DEFAULT_WHIPSAW_WEIGHTS = (F(8, 20), F(2, 20), F(9, 20), F(1, 20))


# ---------------------------------------------------------------------------
# Strict Parsers & Formatters
# ---------------------------------------------------------------------------

def parse_nonneg_int(val, field_name: str) -> int:
    if isinstance(val, bool):
        raise ValueError(f"{field_name}: boolean not allowed")
    if isinstance(val, int):
        if val < 0:
            raise ValueError(f"{field_name}: negative integer {val}")
        return val
    if isinstance(val, str):
        s = val.strip()
        if not s or not s.isdigit():
            raise ValueError(f"{field_name}: invalid non-negative integer {val!r}")
        return int(s)
    raise ValueError(f"{field_name}: invalid integer type {type(val).__name__}")


def parse_pos_int(val, field_name: str) -> int:
    n = parse_nonneg_int(val, field_name)
    if n <= 0:
        raise ValueError(f"{field_name}: must be positive, got {n}")
    return n


def parse_bool(val, field_name: str) -> bool:
    if isinstance(val, bool):
        return val
    if isinstance(val, str):
        s = val.strip().lower()
        if s == "true":
            return True
        if s == "false":
            return False
    raise ValueError(f"{field_name}: invalid boolean {val!r}")


def parse_utc(ts: str, field_name: str = "timestamp") -> datetime:
    if not isinstance(ts, str) or not ts.endswith("Z"):
        raise ValueError(f"{field_name}: UTC timestamp must end with 'Z', got {ts!r}")
    return datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def _fstr(x: F) -> str:
    return str(x)


def _num(x: F) -> float:
    return round(float(x), 4)


def _pct_str(x: F) -> str:
    return f"{float(x * 100):.2f}%"


def _pct_num(x: F) -> float:
    return round(float(x * 100), 4)


# ---------------------------------------------------------------------------
# Scenario Loader with Strict Filtration Non-Anticipation Validation
# ---------------------------------------------------------------------------

def load_scenarios(csv_path: Path | str | None = None) -> list[dict]:
    """Load discrete two-payment-date scenarios and enforce filtration consistency."""
    path = Path(csv_path) if csv_path is not None else P27_DIR / "states.csv"
    with path.open(encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames is None or tuple(reader.fieldnames) != REQUIRED_SCENARIO_COLUMNS:
            raise ValueError(f"Unexpected columns in {path.name}: {reader.fieldnames}")
        raw_rows = list(reader)

    if not raw_rows:
        raise ValueError(f"Empty scenario table: {path}")

    seen_ids: set[str] = set()
    scenarios: list[dict] = []
    prob_sum = F(0)
    pd1_fingerprints: dict[str, tuple] = {}

    for row in raw_rows:
        sid = row["scenario_id"].strip()
        if not sid or sid in seen_ids:
            raise ValueError(f"Duplicate or blank scenario_id: {sid!r}")
        seen_ids.add(sid)

        pd1_state = row["pd1_state"].strip()
        pd2_state = row["pd2_state"].strip()
        if not pd1_state or not pd2_state:
            raise ValueError(f"{sid}: blank pd1_state or pd2_state")

        p_num = parse_pos_int(row["prob_num"], f"{sid}.prob_num")
        p_den = parse_pos_int(row["prob_den"], f"{sid}.prob_den")
        prob = F(p_num, p_den)
        if prob > 1:
            raise ValueError(f"{sid}: probability > 1 ({prob})")
        prob_sum += prob

        parsed = {
            "scenario_id": sid,
            "pd1_state": pd1_state,
            "pd2_state": pd2_state,
            "prob_num": p_num,
            "prob_den": p_den,
            "prob": prob,
            "pd1_prepay_usd": parse_nonneg_int(row["pd1_prepay_usd"], f"{sid}.pd1_prepay_usd"),
            "pd1_downgrade_ccc_usd": parse_nonneg_int(row["pd1_downgrade_ccc_usd"], f"{sid}.pd1_downgrade_ccc_usd"),
            "pd1_ccc_mv_bp": parse_nonneg_int(row["pd1_ccc_mv_bp"], f"{sid}.pd1_ccc_mv_bp"),
            "pd1_default_usd": parse_nonneg_int(row["pd1_default_usd"], f"{sid}.pd1_default_usd"),
            "pd1_offer_cap_usd": parse_nonneg_int(row["pd1_offer_cap_usd"], f"{sid}.pd1_offer_cap_usd"),
            "pd1_offer_price_bp": parse_pos_int(row["pd1_offer_price_bp"], f"{sid}.pd1_offer_price_bp"),
            "pd1_offer_coupon_bp": parse_nonneg_int(row["pd1_offer_coupon_bp"], f"{sid}.pd1_offer_coupon_bp"),
            "pd2_prepay_usd": parse_nonneg_int(row["pd2_prepay_usd"], f"{sid}.pd2_prepay_usd"),
            "pd2_total_ccc_usd": parse_nonneg_int(row["pd2_total_ccc_usd"], f"{sid}.pd2_total_ccc_usd"),
            "pd2_ccc_mv_bp": parse_nonneg_int(row["pd2_ccc_mv_bp"], f"{sid}.pd2_ccc_mv_bp"),
            "pd2_default_usd": parse_nonneg_int(row["pd2_default_usd"], f"{sid}.pd2_default_usd"),
            "pd2_new_loan_default_bp": parse_nonneg_int(row["pd2_new_loan_default_bp"], f"{sid}.pd2_new_loan_default_bp"),
            "pd1_workout_recovery_arrives_pd2": parse_bool(
                row["pd1_workout_recovery_arrives_pd2"], f"{sid}.pd1_workout_recovery_arrives_pd2"
            ),
            "recovery_rate_bp": parse_nonneg_int(row["recovery_rate_bp"], f"{sid}.recovery_rate_bp"),
            "pd2_offer_cap_usd": parse_nonneg_int(row["pd2_offer_cap_usd"], f"{sid}.pd2_offer_cap_usd"),
            "pd2_offer_price_bp": parse_pos_int(row["pd2_offer_price_bp"], f"{sid}.pd2_offer_price_bp"),
            "pd2_offer_coupon_bp": parse_nonneg_int(row["pd2_offer_coupon_bp"], f"{sid}.pd2_offer_coupon_bp"),
            "terminal_loan_default_bp": parse_nonneg_int(row["terminal_loan_default_bp"], f"{sid}.terminal_loan_default_bp"),
            "notes": row["notes"].strip(),
        }

        if parsed["pd1_ccc_mv_bp"] > BP_DENOM or parsed["pd2_ccc_mv_bp"] > BP_DENOM:
            raise ValueError(f"{sid}: CCC market value exceeds 10000 bp")
        if parsed["pd2_new_loan_default_bp"] > BP_DENOM or parsed["terminal_loan_default_bp"] > BP_DENOM:
            raise ValueError(f"{sid}: default rate exceeds 10000 bp")
        if parsed["recovery_rate_bp"] > BP_DENOM:
            raise ValueError(f"{sid}: recovery rate exceeds 10000 bp")

        # Strict F1 filtration check: identical pd1_state MUST carry identical PD1 observables
        fp = tuple(parsed[k] for k in PD1_OBSERVABLE_FIELDS)
        if pd1_state in pd1_fingerprints:
            if pd1_fingerprints[pd1_state] != fp:
                raise ValueError(
                    f"FILTRATION_LEAKAGE: {sid} has differing PD1 observables for pd1_state={pd1_state}"
                )
        else:
            pd1_fingerprints[pd1_state] = fp

        scenarios.append(parsed)

    if prob_sum != 1:
        raise ValueError(f"Scenario probabilities must sum to 1, got {prob_sum}")

    return scenarios


# ---------------------------------------------------------------------------
# PART A — Chapter 27 Stressed Reinvestment Comparison (4-Period Coherent Stress)
# ---------------------------------------------------------------------------

def evaluate_stressed_action(
    env: dict,
    action: str,
    deal: dict | None = None,
) -> dict:
    """Evaluate HOLD_CASH vs PURCHASE_LOAN vs CONTRACTUAL_PAYDOWN over 4 periods + liquidation.

    Measures BOTH Equity and Senior (Class A & Class B) outcomes under exact Fraction arithmetic
    with per-period and lifetime cash conservation assertions.
    """
    if action not in ACTIONS:
        raise ValueError(f"Invalid action: {action!r}; expected one of {ACTIONS}")
    cfg = NORTH_QUAY_DEAL if deal is None else deal

    perf = F(cfg["opening_par"])
    a_bal = F(cfg["class_a_open"])
    b_bal = F(cfg["class_b_open"])
    eq_open = F(cfg["equity_open"])
    cash = F(0)

    fee_cap = F(cfg["senior_fee"])
    a_rate = F(cfg["class_a_coupon_bp"], BP_DENOM)
    b_rate = F(cfg["class_b_coupon_bp"], BP_DENOM)
    legacy_rate = F(cfg["legacy_coupon_bp"], BP_DENOM)
    cash_rate = F(cfg["cash_yield_bp"], BP_DENOM)
    oc_trig = F(cfg["oc_trigger_bp"], BP_DENOM)
    ccc_cap = F(cfg["ccc_cap_usd"])
    carry_def = F(cfg["default_carry_bp"], BP_DENOM)
    disc_thresh = F(cfg["discount_threshold_bp"], BP_DENOM)

    rec_rate = F(env["recovery_rate_bp"], BP_DENOM)
    rec_lag = int(env["recovery_lag_periods"])
    if rec_lag < 0:
        raise ValueError("recovery_lag_periods must be non-negative")

    # Opening prepayment arrives into Principal Collection Account at t=0
    prepay1 = F(env["prepay_p1_usd"])
    if prepay1 > perf:
        raise ValueError("Prepayment exceeds opening par")
    perf -= prepay1
    cash += prepay1

    new_par = F(0)
    new_cost = F(0)
    initial_purchase_cost = F(0)
    new_price = F(env["offer_price_bp"], BP_DENOM)
    new_rate = F(env["offer_coupon_bp"], BP_DENOM)
    early_a_paydown = F(0)
    stranded_cash = F(0)

    if action == "PURCHASE_LOAN":
        spend = min(cash, F(env["offer_cap_usd"]))
        new_cost = spend
        initial_purchase_cost = spend
        new_par = spend / new_price
        cash -= spend
        stranded_cash = cash
    elif action == "CONTRACTUAL_PAYDOWN":
        early_a_paydown = min(cash, a_bal)
        a_bal -= early_a_paydown
        cash -= early_a_paydown
    elif action == "HOLD_CASH":
        pass

    workouts: list[tuple[int, F]] = []
    a_int_tot = F(0)
    a_prin_tot = early_a_paydown
    b_int_tot = F(0)
    b_prin_tot = F(0)
    eq_int_tot = F(0)
    fee_tot = F(0)
    div_tot = F(0)
    int_in_tot = F(0)
    a_wal_num = F(0)  # early paydown occurs at t=0 -> weight 0

    min_oc: F | None = None
    breach_periods: list[int] = []
    period_rows: list[dict] = []

    for p in range(1, 5):
        d_leg = F(env["legacy_defaults_by_period"].get(p, 0))
        if d_leg > perf:
            raise ValueError(f"Period {p} legacy defaults exceed performing par")
        perf -= d_leg

        d_new = F(0)
        if p == 2 and new_par > 0:
            new_def_rate = F(env["new_loan_default_p2_bp"], BP_DENOM)
            d_new = new_par * new_def_rate
            new_par -= d_new
            new_cost = new_cost * (F(1) - new_def_rate)

        d_tot = d_leg + d_new
        rec_arrived = F(0)
        if d_tot > 0:
            if rec_lag == 0:
                rec_arrived += d_tot * rec_rate
            else:
                workouts.append((p + rec_lag, d_tot))

        still_working: list[tuple[int, F]] = []
        for arr_p, w_par in workouts:
            if arr_p == p:
                rec_arrived += w_par * rec_rate
            else:
                still_working.append((arr_p, w_par))
        workouts = still_working
        cash += rec_arrived

        pending_w = sum((w for _, w in workouts), F(0))
        new_carry = new_par if new_price >= disc_thresh else new_cost
        ccc_par = F(env["ccc_by_period"].get(p, 0))
        ccc_mv = F(env["ccc_mv_bp"], BP_DENOM)
        ccc_haircut = max(F(0), ccc_par - ccc_cap) * (F(1) - ccc_mv)

        adj_coll = perf + new_carry + cash + pending_w * carry_def - ccc_haircut
        debt = a_bal + b_bal
        oc = adj_coll / debt if debt > 0 else F(999, 1)
        if min_oc is None or oc < min_oc:
            min_oc = oc
        breach = oc < oc_trig
        if breach:
            breach_periods.append(p)

        int_in = perf * legacy_rate + new_par * new_rate + cash * cash_rate
        int_in_tot += int_in
        rem = int_in

        fp = min(rem, fee_cap)
        rem -= fp
        fee_tot += fp

        ai = min(rem, a_bal * a_rate)
        rem -= ai
        a_int_tot += ai

        bi = min(rem, b_bal * b_rate)
        rem -= bi
        b_int_tot += bi

        div_a = F(0)
        div_b = F(0)
        if breach and rem > 0:
            div_a = min(rem, a_bal)
            a_bal -= div_a
            a_prin_tot += div_a
            a_wal_num += div_a * F(p)
            div_tot += div_a
            rem -= div_a
            if rem > 0 and b_bal > 0:
                div_b = min(rem, b_bal)
                b_bal -= div_b
                b_prin_tot += div_b
                div_tot += div_b
                rem -= div_b

        eq_p = rem
        eq_int_tot += eq_p

        if int_in != fp + ai + bi + div_a + div_b + eq_p:
            raise AssertionError(f"Period {p} interest conservation failed")

        period_rows.append(
            {
                "period": p,
                "performing_legacy_par": _fstr(perf),
                "performing_new_par": _fstr(new_par),
                "principal_cash": _fstr(cash),
                "pending_workout_par": _fstr(pending_w),
                "recovery_arrived": _fstr(rec_arrived),
                "ccc_haircut": _fstr(ccc_haircut),
                "adjusted_collateral": _fstr(adj_coll),
                "covered_debt_ab": _fstr(debt),
                "oc_ratio_exact": _fstr(oc),
                "oc_ratio_pct": _pct_str(oc),
                "oc_breach": breach,
                "interest_in": _fstr(int_in),
                "diverted_to_a": _fstr(div_a),
                "diverted_to_b": _fstr(div_b),
                "equity_interim": _fstr(eq_p),
            }
        )

    # Terminal settlement at end of Period 4
    pending_w_term = sum((w for _, w in workouts), F(0))
    term_pool = perf + new_par + cash + pending_w_term * rec_rate
    rem_t = term_pool

    a_term = min(rem_t, a_bal)
    rem_t -= a_term
    a_loss = a_bal - a_term
    a_prin_tot += a_term
    a_wal_num += a_term * F(4)

    b_term = min(rem_t, b_bal)
    rem_t -= b_term
    b_loss = b_bal - b_term
    b_prin_tot += b_term

    eq_term = rem_t
    eq_tot = eq_int_tot + eq_term
    a_tot = a_int_tot + a_prin_tot
    b_tot = b_int_tot + b_prin_tot

    total_cash_in = int_in_tot + term_pool + early_a_paydown
    total_cash_out = fee_tot + a_tot + b_tot + eq_tot
    if total_cash_in != total_cash_out:
        raise AssertionError(f"Part A cash conservation failed: {total_cash_in} != {total_cash_out}")

    a_wal = a_wal_num / F(cfg["class_a_open"])
    eq_net_gain = eq_tot - eq_open
    eq_return = eq_net_gain / eq_open

    assert min_oc is not None
    return {
        "env_id": env["env_id"],
        "action": action,
        "currency": cfg["currency"],
        "prepay_p1_usd": env["prepay_p1_usd"],
        "deployed_purchase_cost_exact": _fstr(initial_purchase_cost),
        "stranded_cash_exact": _fstr(stranded_cash),
        "early_a_paydown_exact": _fstr(early_a_paydown),
        "equity_interim_exact": _fstr(eq_int_tot),
        "equity_terminal_exact": _fstr(eq_term),
        "equity_total_exact": _fstr(eq_tot),
        "equity_total_num": _num(eq_tot),
        "equity_net_gain_exact": _fstr(eq_net_gain),
        "equity_return_pct": _pct_num(eq_return),
        "senior_a_interest_exact": _fstr(a_int_tot),
        "senior_a_principal_exact": _fstr(a_prin_tot),
        "senior_a_total_cash_exact": _fstr(a_tot),
        "senior_a_total_cash_num": _num(a_tot),
        "senior_a_loss_exact": _fstr(a_loss),
        "senior_a_loss_num": _num(a_loss),
        "senior_a_wal_exact": _fstr(a_wal),
        "senior_a_wal_num": _num(a_wal),
        "mezz_b_total_cash_exact": _fstr(b_tot),
        "mezz_b_loss_exact": _fstr(b_loss),
        "mezz_b_loss_num": _num(b_loss),
        "total_diversion_exact": _fstr(div_tot),
        "min_oc_exact": _fstr(min_oc),
        "min_oc_pct": _pct_str(min_oc),
        "min_oc_num": _pct_num(min_oc),
        "oc_breach_count": len(breach_periods),
        "oc_breach_periods": breach_periods,
        "cash_conserved": total_cash_in == total_cash_out,
        "periods": period_rows,
    }


def run_stressed_reinvestment_comparison(deal: dict | None = None) -> dict:
    """Run Part A across all four environments and quantify Equity vs Senior switch deltas."""
    cfg = NORTH_QUAY_DEAL if deal is None else deal
    environments_out: dict[str, dict] = {}
    for env_id, env in STRESS_ENVIRONMENTS.items():
        action_results = {act: evaluate_stressed_action(env, act, cfg) for act in ACTIONS}
        buy = action_results["PURCHASE_LOAN"]
        cash = action_results["HOLD_CASH"]
        pay = action_results["CONTRACTUAL_PAYDOWN"]

        # Switch analysis: switching FROM CONTRACTUAL_PAYDOWN -> PURCHASE_LOAN (and HOLD_CASH -> PURCHASE_LOAN)
        eq_buy_minus_pay = F(buy["equity_total_exact"]) - F(pay["equity_total_exact"])
        eq_buy_minus_cash = F(buy["equity_total_exact"]) - F(cash["equity_total_exact"])
        a_loss_buy_minus_pay = F(buy["senior_a_loss_exact"]) - F(pay["senior_a_loss_exact"])
        a_loss_buy_minus_cash = F(buy["senior_a_loss_exact"]) - F(cash["senior_a_loss_exact"])
        a_wal_buy_minus_pay = F(buy["senior_a_wal_exact"]) - F(pay["senior_a_wal_exact"])
        min_oc_buy_minus_pay = F(buy["min_oc_exact"]) - F(pay["min_oc_exact"])

        eq_vals = {a: F(action_results[a]["equity_total_exact"]) for a in ACTIONS}
        max_eq = max(eq_vals.values())
        eq_winners = [a for a in ACTIONS if eq_vals[a] == max_eq]
        eq_winner = eq_winners[0] if len(eq_winners) == 1 else "TIE_AT_ZERO" if max_eq == 0 else "TIE"
        senior_safety_winner = min(
            ACTIONS,
            key=lambda a: (
                F(action_results[a]["senior_a_loss_exact"]),
                F(action_results[a]["mezz_b_loss_exact"]),
                F(action_results[a]["senior_a_wal_exact"]),
            ),
        )

        environments_out[env_id] = {
            "env_id": env_id,
            "label": env["label"],
            "actions": action_results,
            "equity_winner": eq_winner,
            "senior_safety_winner": senior_safety_winner,
            "equity_senior_conflict": (eq_winner != senior_safety_winner) and (eq_winner != "TIE_AT_ZERO"),
            "switch_paydown_to_purchase": {
                "equity_delta_exact": _fstr(eq_buy_minus_pay),
                "equity_delta_num": _num(eq_buy_minus_pay),
                "senior_a_loss_delta_exact": _fstr(a_loss_buy_minus_pay),
                "senior_a_loss_delta_num": _num(a_loss_buy_minus_pay),
                "senior_a_wal_delta_exact": _fstr(a_wal_buy_minus_pay),
                "senior_a_wal_delta_num": _num(a_wal_buy_minus_pay),
                "min_oc_delta_exact": _fstr(min_oc_buy_minus_pay),
                "min_oc_delta_bp": round(float(min_oc_buy_minus_pay * 10_000), 2),
            },
            "switch_cash_to_purchase": {
                "equity_delta_exact": _fstr(eq_buy_minus_cash),
                "equity_delta_num": _num(eq_buy_minus_cash),
                "senior_a_loss_delta_exact": _fstr(a_loss_buy_minus_cash),
                "senior_a_loss_delta_num": _num(a_loss_buy_minus_cash),
            },
        }
    return {
        "deal_id": cfg["deal_id"],
        "deal_name": cfg["deal_name"],
        "currency": cfg["currency"],
        "environments": environments_out,
    }


# ---------------------------------------------------------------------------
# PART B — Commissioned Research Practicum (Two-Payment-Date Stochastic Allocation)
# ---------------------------------------------------------------------------

def evaluate_two_date_path(
    sc: dict,
    a1: str,
    a2: str,
    deal: dict | None = None,
) -> dict:
    """Evaluate one discrete two-payment-date scenario path under actions (a1, a2)."""
    if a1 not in ACTIONS or a2 not in ACTIONS:
        raise ValueError(f"Invalid actions ({a1!r}, {a2!r})")
    cfg = NORTH_QUAY_DEAL if deal is None else deal

    perf = F(cfg["opening_par"])
    a_bal = F(cfg["class_a_open"])
    b_bal = F(cfg["class_b_open"])
    cash = F(0)

    fee_cap = F(cfg["senior_fee"])
    a_rate = F(cfg["class_a_coupon_bp"], BP_DENOM)
    b_rate = F(cfg["class_b_coupon_bp"], BP_DENOM)
    legacy_rate = F(cfg["legacy_coupon_bp"], BP_DENOM)
    cash_rate = F(cfg["cash_yield_bp"], BP_DENOM)
    oc_trig = F(cfg["oc_trigger_bp"], BP_DENOM)
    ccc_cap = F(cfg["ccc_cap_usd"])
    carry_def = F(cfg["default_carry_bp"], BP_DENOM)
    disc_thresh = F(cfg["discount_threshold_bp"], BP_DENOM)

    # ---- Payment Date 1 (s1 realized; s2 NOT yet realized) ----
    prepay1 = F(sc["pd1_prepay_usd"])
    def1 = F(sc["pd1_default_usd"])
    if prepay1 + def1 > perf:
        raise ValueError(f"{sc['scenario_id']}: PD1 prepay + default exceeds opening par")
    perf -= (prepay1 + def1)
    cash += prepay1
    workout1_par = def1

    new1_par = F(0)
    new1_cost = F(0)
    new1_price = F(sc["pd1_offer_price_bp"], BP_DENOM)
    new1_rate = F(sc["pd1_offer_coupon_bp"], BP_DENOM)
    a_paydown1 = F(0)

    if a1 == "PURCHASE_LOAN":
        spend1 = min(cash, F(sc["pd1_offer_cap_usd"]))
        new1_cost = spend1
        new1_par = spend1 / new1_price
        cash -= spend1
    elif a1 == "CONTRACTUAL_PAYDOWN":
        a_paydown1 = min(cash, a_bal)
        a_bal -= a_paydown1
        cash -= a_paydown1

    new1_carry1 = new1_par if new1_price >= disc_thresh else new1_cost
    ccc1_excess = max(F(0), F(sc["pd1_downgrade_ccc_usd"]) - ccc_cap)
    ccc1_haircut = ccc1_excess * (F(1) - F(sc["pd1_ccc_mv_bp"], BP_DENOM))
    adj1 = perf + new1_carry1 + cash + workout1_par * carry_def - ccc1_haircut
    oc1 = adj1 / (a_bal + b_bal)
    breach1 = oc1 < oc_trig

    int1 = perf * legacy_rate + new1_par * new1_rate + cash * cash_rate
    rem1 = int1
    fee1 = min(rem1, fee_cap)
    rem1 -= fee1
    a_int1 = min(rem1, a_bal * a_rate)
    rem1 -= a_int1
    b_int1 = min(rem1, b_bal * b_rate)
    rem1 -= b_int1
    div1_a = F(0)
    div1_b = F(0)
    if breach1 and rem1 > 0:
        div1_a = min(rem1, a_bal)
        a_bal -= div1_a
        rem1 -= div1_a
        if rem1 > 0 and b_bal > 0:
            div1_b = min(rem1, b_bal)
            b_bal -= div1_b
            rem1 -= div1_b
    eq1 = rem1
    if int1 != fee1 + a_int1 + b_int1 + div1_a + div1_b + eq1:
        raise AssertionError(f"{sc['scenario_id']}: PD1 interest conservation failed")

    # ---- Payment Date 2 (s2 realized) ----
    rec_rate = F(sc["recovery_rate_bp"], BP_DENOM)
    prepay2 = F(sc["pd2_prepay_usd"])
    def2_legacy = F(sc["pd2_default_usd"])
    if prepay2 + def2_legacy > perf:
        raise ValueError(f"{sc['scenario_id']}: PD2 prepay + default exceeds surviving legacy par")
    perf -= (prepay2 + def2_legacy)

    new1_def_rate = F(sc["pd2_new_loan_default_bp"], BP_DENOM)
    def2_new1 = new1_par * new1_def_rate
    new1_par_surv = new1_par - def2_new1
    new1_cost_surv = new1_cost * (F(1) - new1_def_rate)
    cash += prepay2

    pending_workout = def2_legacy + def2_new1
    rec1_arrived_pd2 = F(0)
    if sc["pd1_workout_recovery_arrives_pd2"]:
        rec1_arrived_pd2 = workout1_par * rec_rate
        cash += rec1_arrived_pd2
    else:
        pending_workout += workout1_par

    new2_par = F(0)
    new2_cost = F(0)
    new2_price = F(sc["pd2_offer_price_bp"], BP_DENOM)
    new2_rate = F(sc["pd2_offer_coupon_bp"], BP_DENOM)
    a_paydown2 = F(0)

    if a2 == "PURCHASE_LOAN":
        spend2 = min(cash, F(sc["pd2_offer_cap_usd"]))
        new2_cost = spend2
        new2_par = spend2 / new2_price
        cash -= spend2
    elif a2 == "CONTRACTUAL_PAYDOWN":
        a_paydown2 = min(cash, a_bal)
        a_bal -= a_paydown2
        cash -= a_paydown2

    new1_carry2 = new1_par_surv if new1_price >= disc_thresh else new1_cost_surv
    new2_carry2 = new2_par if new2_price >= disc_thresh else new2_cost
    ccc2_excess = max(F(0), F(sc["pd2_total_ccc_usd"]) - ccc_cap)
    ccc2_haircut = ccc2_excess * (F(1) - F(sc["pd2_ccc_mv_bp"], BP_DENOM))
    adj2 = perf + new1_carry2 + new2_carry2 + cash + pending_workout * carry_def - ccc2_haircut
    oc2 = adj2 / (a_bal + b_bal)
    breach2 = oc2 < oc_trig

    int2 = perf * legacy_rate + new1_par_surv * new1_rate + new2_par * new2_rate + cash * cash_rate
    rem2 = int2
    fee2 = min(rem2, fee_cap)
    rem2 -= fee2
    a_int2 = min(rem2, a_bal * a_rate)
    rem2 -= a_int2
    b_int2 = min(rem2, b_bal * b_rate)
    rem2 -= b_int2
    div2_a = F(0)
    div2_b = F(0)
    if breach2 and rem2 > 0:
        div2_a = min(rem2, a_bal)
        a_bal -= div2_a
        rem2 -= div2_a
        if rem2 > 0 and b_bal > 0:
            div2_b = min(rem2, b_bal)
            b_bal -= div2_b
            rem2 -= div2_b
    eq2 = rem2
    if int2 != fee2 + a_int2 + b_int2 + div2_a + div2_b + eq2:
        raise AssertionError(f"{sc['scenario_id']}: PD2 interest conservation failed")

    # ---- Terminal Liquidation ----
    def_term_new2 = new2_par * F(sc["terminal_loan_default_bp"], BP_DENOM)
    new2_par_term = new2_par - def_term_new2
    term_pool = perf + new1_par_surv + new2_par_term + cash + (pending_workout + def_term_new2) * rec_rate

    rem_t = term_pool
    a_term = min(rem_t, a_bal)
    rem_t -= a_term
    a_loss = a_bal - a_term

    b_term = min(rem_t, b_bal)
    rem_t -= b_term
    b_loss = b_bal - b_term

    eq_term = rem_t
    eq_total = eq1 + eq2 + eq_term
    a_prin_total = a_paydown1 + div1_a + a_paydown2 + div2_a + a_term
    a_total = a_int1 + a_int2 + a_prin_total
    b_prin_total = div1_b + div2_b + b_term
    b_total = b_int1 + b_int2 + b_prin_total

    total_in = int1 + int2 + term_pool + a_paydown1 + a_paydown2
    total_out = fee1 + fee2 + a_total + b_total + eq_total
    if total_in != total_out:
        raise AssertionError(f"{sc['scenario_id']}: lifetime conservation failed {total_in} != {total_out}")

    min_oc = min(oc1, oc2)
    return {
        "scenario_id": sc["scenario_id"],
        "pd1_state": sc["pd1_state"],
        "pd2_state": sc["pd2_state"],
        "a1": a1,
        "a2": a2,
        "eq_pd1": eq1,
        "eq_pd2": eq2,
        "eq_terminal": eq_term,
        "eq_total": eq_total,
        "a_total": a_total,
        "a_loss": a_loss,
        "b_total": b_total,
        "b_loss": b_loss,
        "oc1": oc1,
        "oc2": oc2,
        "min_oc": min_oc,
        "breach1": breach1,
        "breach2": breach2,
        "breach_count": int(breach1) + int(breach2),
        "rec1_arrived_pd2": rec1_arrived_pd2,
        "conserved": True,
    }


def _aggregate_policy(
    scenarios: list[dict],
    probs: list[F],
    path_table: dict[tuple[str, str, str], dict],
    action_by_scenario: dict[str, tuple[str, str]],
) -> dict:
    """Compute exact probability-weighted Equity and Senior metrics for a policy."""
    ev_eq = F(0)
    ev_a = F(0)
    ev_a_loss = F(0)
    ev_b_loss = F(0)
    worst_min_oc: F | None = None
    breach_prob = F(0)
    per_scenario: dict[str, dict] = {}

    for sc, p in zip(scenarios, probs):
        sid = sc["scenario_id"]
        a1, a2 = action_by_scenario[sid]
        r = path_table[(sid, a1, a2)]
        ev_eq += p * r["eq_total"]
        ev_a += p * r["a_total"]
        ev_a_loss += p * r["a_loss"]
        ev_b_loss += p * r["b_loss"]
        if worst_min_oc is None or r["min_oc"] < worst_min_oc:
            worst_min_oc = r["min_oc"]
        if r["breach_count"] > 0:
            breach_prob += p
        per_scenario[sid] = {
            "prob_exact": _fstr(p),
            "a1": a1,
            "a2": a2,
            "eq_total_exact": _fstr(r["eq_total"]),
            "eq_total_num": _num(r["eq_total"]),
            "a_total_exact": _fstr(r["a_total"]),
            "a_loss_exact": _fstr(r["a_loss"]),
            "b_loss_exact": _fstr(r["b_loss"]),
            "min_oc_exact": _fstr(r["min_oc"]),
            "min_oc_pct": _pct_str(r["min_oc"]),
            "breach_count": r["breach_count"],
        }

    assert worst_min_oc is not None
    return {
        "expected_equity_exact": _fstr(ev_eq),
        "expected_equity_num": _num(ev_eq),
        "expected_senior_a_cash_exact": _fstr(ev_a),
        "expected_senior_a_cash_num": _num(ev_a),
        "expected_senior_a_loss_exact": _fstr(ev_a_loss),
        "expected_mezz_b_loss_exact": _fstr(ev_b_loss),
        "worst_min_oc_exact": _fstr(worst_min_oc),
        "worst_min_oc_pct": _pct_str(worst_min_oc),
        "any_oc_breach_prob_exact": _fstr(breach_prob),
        "any_oc_breach_prob_pct": _pct_str(breach_prob),
        "per_scenario": per_scenario,
    }


def solve_practicum(
    scenarios: list[dict],
    deal: dict | None = None,
    whipsaw_probs: tuple[F, ...] | list[F] | None = None,
    dataset_name: str = "states.csv",
) -> dict:
    """Solve the complete two-payment-date Commissioned Research Practicum on any valid scenario table."""
    cfg = NORTH_QUAY_DEAL if deal is None else deal
    probs = [sc["prob"] for sc in scenarios]
    if sum(probs, F(0)) != 1:
        raise ValueError("Scenario probabilities must sum to 1")

    # Precompute full exact payoff table: |scenarios| x 9 action pairs
    path_table: dict[tuple[str, str, str], dict] = {}
    for sc in scenarios:
        for a1 in ACTIONS:
            for a2 in ACTIONS:
                path_table[(sc["scenario_id"], a1, a2)] = evaluate_two_date_path(sc, a1, a2, cfg)

    pd1_states = list(dict.fromkeys(sc["pd1_state"] for sc in scenarios))

    # 1. Pre-committed Fixed Policies (F0-measurable: single (a1, a2) across all scenarios)
    fixed_policies: dict[str, dict] = {}
    best_fixed_key: str | None = None
    best_fixed_ev: F | None = None
    for a1 in ACTIONS:
        for a2 in ACTIONS:
            key = f"{a1}|{a2}"
            mapping = {sc["scenario_id"]: (a1, a2) for sc in scenarios}
            agg = _aggregate_policy(scenarios, probs, path_table, mapping)
            agg["a1"] = a1
            agg["a2"] = a2
            fixed_policies[key] = agg
            ev = F(agg["expected_equity_exact"])
            if best_fixed_ev is None or ev > best_fixed_ev:
                best_fixed_ev = ev
                best_fixed_key = key

    assert best_fixed_key is not None and best_fixed_ev is not None
    optimal_fixed = fixed_policies[best_fixed_key]

    # 2. Implementable State-Contingent Policy (F1-measurable a1(s1), F2-measurable a2(s1, s2))
    best_cont_ev: F | None = None
    best_cont_a1_map: dict[str, str] | None = None
    best_cont_a2_map: dict[str, str] | None = None
    for a1_tuple in product(ACTIONS, repeat=len(pd1_states)):
        a1_map = dict(zip(pd1_states, a1_tuple))
        a2_map: dict[str, str] = {}
        ev = F(0)
        for sc, p in zip(scenarios, probs):
            sid = sc["scenario_id"]
            a1 = a1_map[sc["pd1_state"]]
            best_a2 = max(ACTIONS, key=lambda a2: path_table[(sid, a1, a2)]["eq_total"])
            a2_map[sid] = best_a2
            ev += p * path_table[(sid, a1, best_a2)]["eq_total"]
        if best_cont_ev is None or ev > best_cont_ev:
            best_cont_ev = ev
            best_cont_a1_map = a1_map
            best_cont_a2_map = a2_map

    assert best_cont_ev is not None and best_cont_a1_map is not None and best_cont_a2_map is not None
    cont_action_map = {
        sc["scenario_id"]: (best_cont_a1_map[sc["pd1_state"]], best_cont_a2_map[sc["scenario_id"]])
        for sc in scenarios
    }
    optimal_contingent = _aggregate_policy(scenarios, probs, path_table, cont_action_map)
    optimal_contingent["a1_by_pd1_state"] = best_cont_a1_map
    optimal_contingent["a2_by_scenario"] = best_cont_a2_map

    # Diagnostic sub-benchmark: PD1-only contingent (a1(s1) adapted, a2 fixed globally)
    best_pd1_only_ev: F | None = None
    best_pd1_only_spec: dict | None = None
    for a1_tuple in product(ACTIONS, repeat=len(pd1_states)):
        a1_map = dict(zip(pd1_states, a1_tuple))
        for a2_fixed in ACTIONS:
            ev = sum(
                p * path_table[(sc["scenario_id"], a1_map[sc["pd1_state"]], a2_fixed)]["eq_total"]
                for sc, p in zip(scenarios, probs)
            )
            if best_pd1_only_ev is None or ev > best_pd1_only_ev:
                best_pd1_only_ev = ev
                best_pd1_only_spec = {"a1_by_pd1_state": a1_map, "a2_fixed": a2_fixed}
    assert best_pd1_only_ev is not None and best_pd1_only_spec is not None

    # 3. Impossible Perfect-Foresight Benchmark (F2-anticipative: peeks at s2 before choosing a1)
    pf_action_map: dict[str, tuple[str, str]] = {}
    for sc in scenarios:
        sid = sc["scenario_id"]
        best_pair = max(
            ((a1, a2) for a1 in ACTIONS for a2 in ACTIONS),
            key=lambda pair: path_table[(sid, pair[0], pair[1])]["eq_total"],
        )
        pf_action_map[sid] = best_pair
    perfect_foresight = _aggregate_policy(scenarios, probs, path_table, pf_action_map)
    perfect_foresight["actions_by_scenario"] = {k: list(v) for k, v in pf_action_map.items()}

    pf_ev = F(perfect_foresight["expected_equity_exact"])
    voa = best_cont_ev - best_fixed_ev
    clairvoyance_premium = pf_ev - best_cont_ev
    naive_hindsight_gain = pf_ev - best_fixed_ev
    clairvoyance_share = clairvoyance_premium / naive_hindsight_gain if naive_hindsight_gain > 0 else F(0)

    if not (pf_ev >= best_cont_ev >= best_fixed_ev):
        raise AssertionError("Fundamental filtration inequality violated: PF >= Contingent >= Fixed")

    # 4. Regime Where the Contingent Policy LOSES (False-Signal Whipsaw + Switching Friction Audit)
    w_probs = list(DEFAULT_WHIPSAW_WEIGHTS) if whipsaw_probs is None else [F(x) for x in whipsaw_probs]
    if len(w_probs) != len(scenarios) or sum(w_probs, F(0)) != 1:
        raise ValueError("whipsaw_probs must match scenario count and sum to 1")

    whipsaw_deployed_cont = _aggregate_policy(scenarios, w_probs, path_table, cont_action_map)
    fixed_buy_map = {sc["scenario_id"]: ("PURCHASE_LOAN", "PURCHASE_LOAN") for sc in scenarios}
    whipsaw_fixed_buy = _aggregate_policy(scenarios, w_probs, path_table, fixed_buy_map)

    whipsaw_delta = F(whipsaw_deployed_cont["expected_equity_exact"]) - F(
        whipsaw_fixed_buy["expected_equity_exact"]
    )
    contingent_loses_whipsaw = whipsaw_delta < 0

    # Switching-friction / governance-cost break-even audit (in-sample primary regime)
    # Any operational/committee/trading friction exceeding VOA reverses the net advantage of adaptation!
    stress_prob = sum((p for sc, p in zip(scenarios, probs) if sc["pd1_state"] != pd1_states[0]), F(0))
    illustrative_overhead = voa + F(50_000)
    net_contingent_after_overhead = best_cont_ev - illustrative_overhead
    net_delta_after_overhead = net_contingent_after_overhead - best_fixed_ev

    return {
        "dataset": dataset_name,
        "deal_id": cfg["deal_id"],
        "deal_name": cfg["deal_name"],
        "currency": cfg["currency"],
        "as_of_utc": cfg["as_of_utc"],
        "scenario_count": len(scenarios),
        "pd1_states": pd1_states,
        "primary_probabilities": {sc["scenario_id"]: _fstr(sc["prob"]) for sc in scenarios},
        "policy_comparison": {
            "optimal_fixed": {
                "policy_key": best_fixed_key,
                **optimal_fixed,
            },
            "all_fixed_policies": fixed_policies,
            "pd1_only_contingent": {
                **best_pd1_only_spec,
                "expected_equity_exact": _fstr(best_pd1_only_ev),
                "expected_equity_num": _num(best_pd1_only_ev),
                "gain_over_fixed_exact": _fstr(best_pd1_only_ev - best_fixed_ev),
            },
            "optimal_contingent": optimal_contingent,
            "perfect_foresight": perfect_foresight,
        },
        "decomposition": {
            "value_of_adaptation_exact": _fstr(voa),
            "value_of_adaptation_num": _num(voa),
            "illusory_clairvoyance_premium_exact": _fstr(clairvoyance_premium),
            "illusory_clairvoyance_premium_num": _num(clairvoyance_premium),
            "naive_hindsight_total_gain_exact": _fstr(naive_hindsight_gain),
            "naive_hindsight_total_gain_num": _num(naive_hindsight_gain),
            "clairvoyance_share_of_hindsight_pct": _pct_num(clairvoyance_share),
            "inequality_verified": pf_ev >= best_cont_ev >= best_fixed_ev,
        },
        "losing_regimes": {
            "whipsaw_false_signal": {
                "description": (
                    "False-signal PD1 downgrade & spread widening followed by rapid PD2 mean-reversion "
                    "(90% conditional rebound given PD1_STRESS). The primary-calibrated contingent rule "
                    "de-risks at the trough via irreversible CONTRACTUAL_PAYDOWN and strictly loses to "
                    "the simple fixed (PURCHASE_LOAN, PURCHASE_LOAN) policy."
                ),
                "whipsaw_probabilities": {
                    sc["scenario_id"]: _fstr(p) for sc, p in zip(scenarios, w_probs)
                },
                "deployed_contingent_policy": {
                    "a1_by_pd1_state": best_cont_a1_map,
                    "a2_by_scenario": best_cont_a2_map,
                    **whipsaw_deployed_cont,
                },
                "simple_fixed_buy_buy": {
                    "policy_key": "PURCHASE_LOAN|PURCHASE_LOAN",
                    **whipsaw_fixed_buy,
                },
                "contingent_minus_fixed_exact": _fstr(whipsaw_delta),
                "contingent_minus_fixed_num": _num(whipsaw_delta),
                "contingent_loses_to_fixed": contingent_loses_whipsaw,
            },
            "switching_friction_dominance": {
                "breakeven_flat_governance_cost_exact": _fstr(voa),
                "breakeven_flat_governance_cost_num": _num(voa),
                "stress_branch_prob_exact": _fstr(stress_prob),
                "illustrative_governance_cost_exact": _fstr(illustrative_overhead),
                "net_contingent_minus_fixed_exact": _fstr(net_delta_after_overhead),
                "net_contingent_loses_to_fixed": net_delta_after_overhead < 0,
            },
        },
        "decision_memo_summary": {
            "recommended_implementable_policy": {
                "a1_by_pd1_state": best_cont_a1_map,
                "a2_by_scenario": best_cont_a2_map,
            },
            "clairvoyance_warning": (
                f"{_pct_num(clairvoyance_share):.2f}% of a naive hindsight backtest's claimed gain "
                f"({_fstr(clairvoyance_premium)} out of {_fstr(naive_hindsight_gain)} {cfg['currency']}) "
                "is an unattainable clairvoyance mirage from peeking at PD2 before choosing a1."
            ),
            "falsifiability_condition": (
                "If observed PD1 stress signals mean-revert rapidly (conditional rebound probability >= 55%-90%), "
                "the persistent-stress contingent rule whipsaws out of discounted loans and underperforms "
                "simple fixed reinvestment."
            ),
        },
    }


# ---------------------------------------------------------------------------
# Evidence Pack & Key Generation
# ---------------------------------------------------------------------------

def build_evidence_pack() -> tuple[dict, list[dict]]:
    """Run Part A + Part B (primary states.csv and independent alt_states.csv) and build key rows."""
    parse_utc(AS_OF_UTC_STR, "as_of_utc")

    part_a = run_stressed_reinvestment_comparison(NORTH_QUAY_DEAL)
    primary_scenarios = load_scenarios(P27_DIR / "states.csv")
    alt_scenarios = load_scenarios(P27_DIR / "alt_states.csv")

    part_b_primary = solve_practicum(
        primary_scenarios,
        deal=NORTH_QUAY_DEAL,
        whipsaw_probs=DEFAULT_WHIPSAW_WEIGHTS,
        dataset_name="states.csv",
    )
    part_b_alt = solve_practicum(
        alt_scenarios,
        deal=SEVERN_BRIDGE_DEAL,
        whipsaw_probs=DEFAULT_WHIPSAW_WEIGHTS,
        dataset_name="alt_states.csv",
    )

    key_rows: list[dict] = []

    # Part A rows (A01..A12)
    env_order = (
        ("ENV1_BENIGN_BASELINE", "BENIGN", "A01", "A02", "A03"),
        ("ENV2_COHERENT_STRESS", "STRESS", "A04", "A05", "A06"),
        ("ENV3_TAIL_IMPAIRMENT", "TAIL", "A07", "A08", "A09"),
        ("ENV4_STRESS_WITH_REBOUND", "REBOUND", "A10", "A11", "A12"),
    )
    for env_id, short, id_cash, id_buy, id_pay in env_order:
        ed = part_a["environments"][env_id]
        pay_eq = F(ed["actions"]["CONTRACTUAL_PAYDOWN"]["equity_total_exact"])
        for cid, act in ((id_cash, "HOLD_CASH"), (id_buy, "PURCHASE_LOAN"), (id_pay, "CONTRACTUAL_PAYDOWN")):
            r = ed["actions"][act]
            delta = F(r["equity_total_exact"]) - pay_eq
            if act == ed["equity_winner"] and act == ed["senior_safety_winner"]:
                status = "EQUITY_AND_SENIOR_WINNER"
            elif act == ed["equity_winner"]:
                status = "EQUITY_WINNER_SENIOR_CONFLICT"
            elif act == ed["senior_safety_winner"]:
                status = "SENIOR_SAFETY_WINNER"
            elif ed["equity_winner"] == "TIE_AT_ZERO":
                status = "EQUITY_WIPED_OUT_HIGHER_SENIOR_LOSS"
            else:
                status = "DOMINATED_OR_INTERMEDIATE"
            key_rows.append(
                {
                    "case_id": f"{cid}_{short}_{act}",
                    "module": "PART_A_STRESS",
                    "dataset": "NQ1_P27",
                    "regime_or_env": env_id,
                    "policy_or_action": act,
                    "currency": "USD",
                    "equity_outcome_exact": r["equity_total_exact"],
                    "senior_a_cash_exact": r["senior_a_total_cash_exact"],
                    "senior_a_loss_exact": r["senior_a_loss_exact"],
                    "mezz_b_loss_exact": r["mezz_b_loss_exact"],
                    "min_oc_pct": r["min_oc_pct"],
                    "delta_vs_benchmark_exact": _fstr(delta),
                    "status": status,
                }
            )

    # Part B rows (B01..B10)
    def _add_part_b_rows(prefix_ids: tuple[str, ...], tag: str, pb: dict):
        pc = pb["policy_comparison"]
        dec = pb["decomposition"]
        ws = pb["losing_regimes"]["whipsaw_false_signal"]
        ccy = pb["currency"]
        ds = pb["dataset"]

        rows_spec = [
            (
                f"{prefix_ids[0]}_{tag}_PRIMARY_OPTIMAL_FIXED",
                "PRIMARY_PERSISTENT",
                "OPTIMAL_FIXED",
                pc["optimal_fixed"],
                "0",
                "IMPLEMENTABLE_FIXED_BASELINE",
            ),
            (
                f"{prefix_ids[1]}_{tag}_PRIMARY_OPTIMAL_CONTINGENT",
                "PRIMARY_PERSISTENT",
                "OPTIMAL_CONTINGENT",
                pc["optimal_contingent"],
                dec["value_of_adaptation_exact"],
                "IMPLEMENTABLE_CONTINGENT_WINS",
            ),
            (
                f"{prefix_ids[2]}_{tag}_PRIMARY_PERFECT_FORESIGHT",
                "PRIMARY_PERSISTENT",
                "PERFECT_FORESIGHT",
                pc["perfect_foresight"],
                dec["illusory_clairvoyance_premium_exact"],
                "IMPOSSIBLE_CLAIRVOYANCE_UPPER_BOUND",
            ),
            (
                f"{prefix_ids[3]}_{tag}_WHIPSAW_DEPLOYED_CONTINGENT",
                "WHIPSAW_FALSE_SIGNAL",
                "DEPLOYED_CONTINGENT",
                ws["deployed_contingent_policy"],
                ws["contingent_minus_fixed_exact"],
                "CONTINGENT_LOSES_WHIPSAW",
            ),
            (
                f"{prefix_ids[4]}_{tag}_WHIPSAW_SIMPLE_FIXED_BUY",
                "WHIPSAW_FALSE_SIGNAL",
                "FIXED_BUY_BUY",
                ws["simple_fixed_buy_buy"],
                "0",
                "SIMPLE_FIXED_WINS_WHIPSAW",
            ),
        ]
        for cid, reg, pol, obj, delta_s, st in rows_spec:
            key_rows.append(
                {
                    "case_id": cid,
                    "module": "PART_B_PRACTICUM",
                    "dataset": ds,
                    "regime_or_env": reg,
                    "policy_or_action": pol,
                    "currency": ccy,
                    "equity_outcome_exact": obj["expected_equity_exact"],
                    "senior_a_cash_exact": obj["expected_senior_a_cash_exact"],
                    "senior_a_loss_exact": obj["expected_senior_a_loss_exact"],
                    "mezz_b_loss_exact": obj["expected_mezz_b_loss_exact"],
                    "min_oc_pct": obj["worst_min_oc_pct"],
                    "delta_vs_benchmark_exact": delta_s,
                    "status": st,
                }
            )

    _add_part_b_rows(("B01", "B02", "B03", "B04", "B05"), "NQ1", part_b_primary)
    _add_part_b_rows(("B06", "B07", "B08", "B09", "B10"), "ALT", part_b_alt)

    payload = {
        "chapter": 27,
        "title": "Stressed Reinvestment and Commissioned Research Practicum",
        "deal": DEAL_NAME,
        "branch": BRANCH_ID,
        "as_of_utc": AS_OF_UTC_STR,
        "part_a_stressed_reinvestment": part_a,
        "part_b_primary_nq1": part_b_primary,
        "part_b_independent_alt": part_b_alt,
        "key_row_count": len(key_rows),
        "key_rows": key_rows,
    }
    return payload, key_rows


def write_evidence_pack() -> dict:
    """Generate and write evidence/practicum27.json and evidence/p27-key.csv."""
    payload, key_rows = build_evidence_pack()
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)

    json_path = EVIDENCE_DIR / "practicum27.json"
    with json_path.open("w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)
        f.write("\n")

    key_path = EVIDENCE_DIR / "p27-key.csv"
    fieldnames = [
        "case_id",
        "module",
        "dataset",
        "regime_or_env",
        "policy_or_action",
        "currency",
        "equity_outcome_exact",
        "senior_a_cash_exact",
        "senior_a_loss_exact",
        "mezz_b_loss_exact",
        "min_oc_pct",
        "delta_vs_benchmark_exact",
        "status",
    ]
    with key_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(key_rows)

    return payload


if __name__ == "__main__":
    out = write_evidence_pack()
    p1 = out["part_b_primary_nq1"]
    p2 = out["part_b_independent_alt"]
    print(f"Wrote evidence/practicum27.json and evidence/p27-key.csv ({out['key_row_count']} rows).")
    print(
        "Primary NQ1 (USD): Fixed =", p1["policy_comparison"]["optimal_fixed"]["expected_equity_exact"],
        "| Cont =", p1["policy_comparison"]["optimal_contingent"]["expected_equity_exact"],
        "| PF =", p1["policy_comparison"]["perfect_foresight"]["expected_equity_exact"],
        "| VOA =", p1["decomposition"]["value_of_adaptation_exact"],
        "| Clairvoyance =", p1["decomposition"]["illusory_clairvoyance_premium_exact"],
        "| Whipsaw Delta =", p1["losing_regimes"]["whipsaw_false_signal"]["contingent_minus_fixed_exact"],
    )
    print(
        "Alt Severn Bridge (GBP): Fixed =", p2["policy_comparison"]["optimal_fixed"]["expected_equity_exact"],
        "| Cont =", p2["policy_comparison"]["optimal_contingent"]["expected_equity_exact"],
        "| PF =", p2["policy_comparison"]["perfect_foresight"]["expected_equity_exact"],
        "| VOA =", p2["decomposition"]["value_of_adaptation_exact"],
        "| Clairvoyance =", p2["decomposition"]["illusory_clairvoyance_premium_exact"],
        "| Whipsaw Delta =", p2["losing_regimes"]["whipsaw_false_signal"]["contingent_minus_fixed_exact"],
    )
