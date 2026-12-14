"""Completely independent Chapter 30 Capstone verification oracle (oracle30.py).

Does NOT import capstone30. Independently reads raw fixtures in lab/cap30/ and
recomputes from first principles:
  1. Cycle 1 account reconciliations (Principal & Interest), 6-priority Interest
     Waterfall, exhaustive subset search under NQ1-AMD-03, and Larch CRE40.24
     bank-level risk statement.
  2. Mid-flight Amendment A4 (NQ1-AMD-04) parameter switch (Healthcare 25% -> 22%,
     WAL flat 3.05y -> stepped 2.75y / 2.65y) including counterfactual proof that
     C2-L4 and C2-L3 would have passed AMD-03 but fail A4.
  3. Cycle 1 -> Cycle 2 roll-forward conservation and Cycle 2A pre-shock optimal
     selection (C2-L1 primary, C2-L5 #2 backup, C2-L2 #3).
  4. Acceptance Challenge Reopening:
     - Immutable preservation & SHA-256 verification of superseded Cycle 2A dossier.
     - Path 2B (SHOCK_2B_WITHDRAW_AND_SHIFT): C2-L1 withdrawn + 20-day shift to
       2027-12-08 triggers A4 2.65y WAL step-down, disqualifies stale backup C2-L5,
       and selects verified fresh feasible C2-L2 with exact 20/90 cash-drag IC.
     - Path 2C (SHOCK_2C_SEVERE_WITHDRAWAL_NO_FEASIBLE): C2-L1 & C2-L2 withdrawn +
       shift to 2027-12-08 yields legitimate NO_FEASIBLE_SET certificate with exact
       binding clauses and HOLD_CASH cash-retention valuation.
  5. Unknown Clause Guard (zero silent relaxation) and Larch Basel CRE40.24
     non-inference wall across every cycle.
  6. 100% tie-out against evidence/capstone30.json and evidence/cap30-key.csv.
"""
from __future__ import annotations

import csv
import hashlib
import json
from datetime import date
from fractions import Fraction as F
from itertools import combinations
from pathlib import Path

LAB_DIR = Path(__file__).resolve().parent
CAP30_DIR = LAB_DIR / "cap30"
EVIDENCE_DIR = LAB_DIR.parent / "evidence"

KNOWN_CLAUSES = {
    "CAP30-ELIG-CURRENCY",
    "CAP30-ELIG-SENIORITY",
    "CAP30-ELIG-NONDEFAULT",
    "CAP30-ELIG-RATING",
    "CAP30-ELIG-MATURITY",
    "CAP30-CASH-BUDGET",
    "CAP30-CONC-HEALTHCARE",
    "CAP30-CONC-SECTOR",
    "CAP30-CONC-OBLIGOR",
    "CAP30-CONC-CCC",
    "CAP30-QUAL-WAS",
    "CAP30-QUAL-WARF",
    "CAP30-QUAL-WAL",
    "CAP30-COV-OC",
    "CAP30-COV-IC",
    "CAP30-WF-DIVERT",
    "CAP30-GOV-REOPEN",
}


def _load(name: str) -> dict:
    with (CAP30_DIR / name).open(encoding="utf-8") as f:
        return json.load(f)


def _sha256(obj: dict) -> str:
    return hashlib.sha256(
        json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    ).hexdigest()


def _wal_cap_for_date(indenture: dict, settle_str: str) -> int:
    s_dt = date.fromisoformat(settle_str)
    wal_clause = next(c for c in indenture["active_clauses"] if c["clause_id"] == "CAP30-QUAL-WAL")
    applicable = [e for e in wal_clause["wal_schedule"] if date.fromisoformat(e["effective_from"]) <= s_dt]
    applicable.sort(key=lambda e: e["effective_from"])
    return int(applicable[-1]["max_wal_hundredths"])


def _hc_cap_bp(indenture: dict) -> int:
    hc_clause = next(c for c in indenture["active_clauses"] if c["clause_id"] == "CAP30-CONC-HEALTHCARE")
    return int(hc_clause["healthcare_cap_bp"])


def _eval_subset(
    base_loans: list[dict],
    added: list[dict],
    avail_cash: int,
    cap: dict,
    hc_cap_bp: int,
    wal_cap_h: int,
    shift_days: int = 0,
) -> dict:
    cost = sum(l["par_usd"] * l["purchase_price_bp"] // 10_000 for l in added)
    if cost > avail_cash:
        return {"ok": False, "failed": ["CAP30-CASH-BUDGET"]}
    rem_cash = avail_cash - cost
    loans = list(base_loans) + list(added)
    added_ids = {l["loan_id"] for l in added}
    tot_par = sum(l["par_usd"] for l in loans)
    oc_carry = sum(
        (l["par_usd"] * l["purchase_price_bp"] // 10_000) if l["purchase_price_bp"] < 8500 else l["par_usd"]
        for l in loans
    )
    acpa = oc_carry + rem_cash
    oc = F(acpa, cap["covered_debt_ab_usd"])
    was = F(sum(l["par_usd"] * l["spread_bp"] for l in loans), tot_par)
    warf = F(sum(l["par_usd"] * l["warf"] for l in loans), tot_par)
    wal_h = F(sum(l["par_usd"] * l["wal_hundredths"] for l in loans), tot_par)

    q_int = F(0)
    for l in loans:
        if l["loan_id"] in added_ids and shift_days > 0:
            c_l = l["par_usd"] * l["purchase_price_bp"] // 10_000
            q_int += F(c_l * cap["cash_rate_bp"], 40_000) * F(shift_days, 90)
            q_int += F(l["par_usd"] * (cap["sofr_bp"] + l["spread_bp"]), 40_000) * F(90 - shift_days, 90)
        else:
            q_int += F(l["par_usd"] * (cap["sofr_bp"] + l["spread_bp"]), 40_000)
    q_int += F(rem_cash * cap["cash_rate_bp"], 40_000)
    net_int = q_int - cap["quarterly_senior_admin_fee_usd"] - cap["quarterly_senior_mgmt_fee_usd"]
    ic = net_int / cap["quarterly_scheduled_interest_ab_usd"]

    sec_par: dict[str, int] = {}
    for l in loans:
        sec_par[l["sector"]] = sec_par.get(l["sector"], 0) + l["par_usd"]
    hc_ratio = F(sec_par.get("Healthcare", 0), acpa)

    failed = []
    if hc_ratio > F(hc_cap_bp, 10_000):
        failed.append("CAP30-CONC-HEALTHCARE")
    for sec, sp in sec_par.items():
        if sec != "Healthcare" and F(sp, acpa) > F(2500, 10_000):
            failed.append("CAP30-CONC-SECTOR")
            break
    for l in added:
        if l["par_usd"] > 6_000_000:
            failed.append("CAP30-CONC-OBLIGOR")
            break
    if was < 410:
        failed.append("CAP30-QUAL-WAS")
    if warf > 2750:
        failed.append("CAP30-QUAL-WARF")
    if wal_h > wal_cap_h:
        failed.append("CAP30-QUAL-WAL")
    if oc < F(11000, 10000):
        failed.append("CAP30-COV-OC")
    if ic < F(12000, 10000):
        failed.append("CAP30-COV-IC")

    carry = sum(F(l["par_usd"] * (cap["sofr_bp"] + l["spread_bp"]), 10_000) for l in added) + F(
        rem_cash * cap["cash_rate_bp"], 10_000
    )
    return {
        "ok": len(failed) == 0,
        "failed": failed,
        "cost": cost,
        "rem_cash": rem_cash,
        "acpa": acpa,
        "oc": oc,
        "ic": ic,
        "was": was,
        "warf": warf,
        "wal_h": wal_h,
        "hc_ratio": hc_ratio,
        "carry": carry,
    }


def _eligible(c: dict) -> bool:
    return (
        c["currency"] == "USD"
        and c["first_lien"] is True
        and c["is_defaulted"] is False
        and c["has_valid_rating"] is True
        and c["rating"] is not None
        and c["warf"] is not None
        and c["risk_memo_verified"] is True
        and date.fromisoformat(c["maturity_date"]) <= date.fromisoformat("2035-06-30")
    )


def verify_all() -> dict:
    c1 = _load("cycle1.json")
    c2 = _load("cycle2_amendment.json")
    sh = _load("withdrawal_shock.json")
    cap = c1["capital_structure"]

    # --- 1. CYCLE 1 INDEPENDENT VERIFICATION ---
    assert _hc_cap_bp(c1["indenture"]) == 2500
    assert _wal_cap_for_date(c1["indenture"], c1["planned_settlement_date"]) == 305
    c1_avail_p = (
        c1["accounts"]["opening_principal_cash_usd"]
        + c1["accounts"]["scheduled_amortization_usd"]
        + c1["accounts"]["unscheduled_prepayments_usd"]
    )
    assert c1_avail_p == 8_000_000

    c1_loan_int = sum(l["par_usd"] * (cap["sofr_bp"] + l["spread_bp"]) // 40_000 for l in c1["settled_holdings"])
    c1_sweep_int = c1["accounts"]["opening_principal_cash_usd"] * cap["cash_rate_bp"] // 40_000
    c1_tot_int = (
        c1["accounts"]["opening_interest_cash_usd"]
        + c1_loan_int
        + c1["accounts"]["repaid_loan_final_quarterly_interest_usd"]
        + c1_sweep_int
    )
    assert c1_loan_int == 1_901_250
    assert c1_sweep_int == 30_000
    assert c1_tot_int == 2_083_750
    c1_eq_dist = c1_tot_int - 100_000 - 50_000 - 1_100_000 - 187_500
    assert c1_eq_dist == 646_250

    c1_elig = [x for x in c1["candidates"] if _eligible(x)]
    assert [x["loan_id"] for x in c1_elig] == ["C1-L1", "C1-L2", "C1-L3", "C1-L4"]
    c1_feas = []
    for r in range(1, len(c1_elig) + 1):
        for combo in combinations(c1_elig, r):
            ev = _eval_subset(c1["settled_holdings"], list(combo), c1_avail_p, cap, 2500, 305)
            if ev["ok"]:
                c1_feas.append(([l["loan_id"] for l in combo], ev))
    c1_feas.sort(key=lambda t: (-t[1]["carry"], t[1]["warf"], t[0]))
    assert c1_feas[0][0] == ["C1-L1", "C1-L2"]
    assert c1_feas[1][0] == ["C1-L1", "C1-L3"]
    c1_best = c1_feas[0][1]
    assert c1_best["cost"] == 7_890_000
    assert c1_best["rem_cash"] == 110_000
    assert c1_best["oc"] == F(3337, 3000)
    assert c1_best["ic"] == F(38517, 25750)
    assert c1_best["wal_h"] == F(1421, 5)  # 284.20 -> 2.8420y
    assert c1_best["hc_ratio"] == F(24_000_000, 100_110_000)

    # Verify C1-L4 fails Healthcare even under AMD-03 (26M / 100.05M > 25%)
    c1_l4 = next(x for x in c1["candidates"] if x["loan_id"] == "C1-L4")
    ev_c1_l4 = _eval_subset(c1["settled_holdings"], [c1_l4], c1_avail_p, cap, 2500, 305)
    assert not ev_c1_l4["ok"] and "CAP30-CONC-HEALTHCARE" in ev_c1_l4["failed"]

    # --- 2. CYCLE 1 -> CYCLE 2 ROLL-FORWARD & AMENDMENT A4 SWITCH ---
    c1_closing_loans = list(c1["settled_holdings"]) + [
        next(x for x in c1["candidates"] if x["loan_id"] == lid) for lid in ["C1-L1", "C1-L2"]
    ]
    c2_loan_int = sum(l["par_usd"] * (cap["sofr_bp"] + l["spread_bp"]) // 40_000 for l in c1_closing_loans)
    c2_sweep_int = 110_000 * cap["cash_rate_bp"] // 40_000
    assert c2_loan_int == 2_074_750
    assert c2_sweep_int == 1_100
    assert c2_loan_int + c2_sweep_int == 2_075_850
    c2_eq_dist = 2_075_850 - 1_437_500
    assert c2_eq_dist == 638_350

    c2_base = []
    for l in c1_closing_loans:
        p = l["par_usd"]
        if l["loan_id"] == "B30-01":
            p -= 3_000_000
        elif l["loan_id"] == "B30-03":
            p -= 3_000_000
        c2_base.append({**l, "par_usd": p, "wal_hundredths": l["wal_hundredths"] - 25})
    c2_avail_p = 110_000 + 3_000_000 + 3_000_000
    assert c2_avail_p == 6_110_000

    # Verify A4 switch: Healthcare 25% -> 22%; WAL 3.05y -> 2.75y (Nov) / 2.65y (Dec)
    assert _hc_cap_bp(c2["amendment_a4"]) == 2200
    assert _wal_cap_for_date(c2["amendment_a4"], "2027-11-18") == 275
    assert _wal_cap_for_date(c2["amendment_a4"], "2027-12-08") == 265

    # Counterfactual: C2-L4 (Healthcare) and C2-L3 (WAL 6.0y) WOULD pass AMD-03, FAIL A4!
    c2_l4 = next(x for x in c2["candidates"] if x["loan_id"] == "C2-L4")
    c2_l3 = next(x for x in c2["candidates"] if x["loan_id"] == "C2-L3")
    assert _eval_subset(c2_base, [c2_l4], c2_avail_p, cap, 2500, 305)["ok"] is True
    assert _eval_subset(c2_base, [c2_l4], c2_avail_p, cap, 2200, 275)["failed"] == ["CAP30-CONC-HEALTHCARE"]
    assert _eval_subset(c2_base, [c2_l3], c2_avail_p, cap, 2500, 305)["ok"] is True
    assert _eval_subset(c2_base, [c2_l3], c2_avail_p, cap, 2200, 275)["failed"] == ["CAP30-QUAL-WAL"]

    # Cycle 2A Pre-Shock ranking under A4 (2027-11-18, WAL<=275)
    c2a_feas = []
    for r in range(1, len(c2["candidates"]) + 1):
        for combo in combinations(c2["candidates"], r):
            ev = _eval_subset(c2_base, list(combo), c2_avail_p, cap, 2200, 275)
            if ev["ok"]:
                c2a_feas.append(([l["loan_id"] for l in combo], ev))
    c2a_feas.sort(key=lambda t: (-t[1]["carry"], t[1]["warf"], t[0]))
    assert [t[0] for t in c2a_feas] == [["C2-L1"], ["C2-L5"], ["C2-L2"]]
    c2a_best = c2a_feas[0][1]
    assert c2a_best["cost"] == 4_900_000
    assert c2a_best["rem_cash"] == 1_210_000
    assert c2a_best["oc"] == F(10021, 9000)
    assert c2a_best["ic"] == F(77059, 51500)
    assert c2a_best["wal_h"] == F(25930, 99)

    # --- 3. REOPENING PATH 2B (Withdraw C2-L1 + shift 20d to 2027-12-08, WAL<=265) ---
    rem_2b = [x for x in c2["candidates"] if x["loan_id"] != "C2-L1"]
    # Verify stale backup C2-L5 now FAILS WAL (2920/11 > 265)
    c2_l5 = next(x for x in rem_2b if x["loan_id"] == "C2-L5")
    ev_l5_2b = _eval_subset(c2_base, [c2_l5], c2_avail_p, cap, 2200, 265, shift_days=20)
    assert ev_l5_2b["wal_h"] == F(2920, 11) and ev_l5_2b["failed"] == ["CAP30-QUAL-WAL"]

    c2b_feas = []
    for r in range(1, len(rem_2b) + 1):
        for combo in combinations(rem_2b, r):
            ev = _eval_subset(c2_base, list(combo), c2_avail_p, cap, 2200, 265, shift_days=20)
            if ev["ok"]:
                c2b_feas.append(([l["loan_id"] for l in combo], ev))
    assert len(c2b_feas) == 1 and c2b_feas[0][0] == ["C2-L2"]
    c2b_best = c2b_feas[0][1]
    assert c2b_best["cost"] == 3_960_000
    assert c2b_best["rem_cash"] == 2_150_000
    assert c2b_best["oc"] == F(2003, 1800)
    assert c2b_best["ic"] == F(170972, 115875)
    assert c2b_best["wal_h"] == F(12700, 49)

    # --- 4. REOPENING PATH 2C (Withdraw C2-L1 & C2-L2 + shift 20d -> NO_FEASIBLE_SET) ---
    rem_2c = [x for x in c2["candidates"] if x["loan_id"] not in {"C2-L1", "C2-L2"}]
    c2c_feas = []
    for r in range(1, len(rem_2c) + 1):
        for combo in combinations(rem_2c, r):
            ev = _eval_subset(c2_base, list(combo), c2_avail_p, cap, 2200, 265, shift_days=20)
            if ev["ok"]:
                c2c_feas.append(combo)
    assert len(c2c_feas) == 0
    c2c_hold = _eval_subset(c2_base, [], c2_avail_p, cap, 2200, 265, shift_days=0)
    assert c2c_hold["ok"] is True
    assert c2c_hold["oc"] == F(3337, 3000)
    assert c2c_hold["ic"] == F(18636, 12875)
    assert c2c_hold["carry"] == F(244_400, 1)
    assert c2a_best["carry"] - c2c_hold["carry"] == F(251_500, 1)

    # --- 5. BANK RISK NON-INFERENCE & UNKNOWN CLAUSE CHECK ---
    assert all(c1["larch_bank_risk"]["cre40_24_gates"].values()) is True
    assert c2["larch_bank_risk"]["cre40_24_gates"]["srt_quantitative_test_confirmed"] is False
    assert c2["larch_bank_risk"]["desk_memo_claims_clo_implies_relief"] is True
    assert sh["unknown_clause_guard_test"]["injected_clause"]["clause_id"] not in KNOWN_CLAUSES

    # --- 6. TIE-OUT AGAINST EVIDENCE PACK ---
    ev_json_path = EVIDENCE_DIR / "capstone30.json"
    ev_csv_path = EVIDENCE_DIR / "cap30-key.csv"
    assert ev_json_path.exists() and ev_csv_path.exists(), "Run capstone30.py before oracle30.py"
    with ev_json_path.open(encoding="utf-8") as f:
        ev = json.load(f)

    # Cycle 1 tie-out
    d1 = ev["cycle_1"]
    assert d1["status"] == "PROPOSAL_READY"
    assert d1["selected_loan_ids"] == ["C1-L1", "C1-L2"]
    assert d1["accounts_reconciliation"]["principal_account"]["closing_principal_cash_usd"] == 110_000
    assert d1["accounts_reconciliation"]["principal_account"]["conservation_residual_usd"] == 0
    assert d1["accounts_reconciliation"]["interest_account"]["closing_interest_cash_usd"] == 0
    assert d1["accounts_reconciliation"]["interest_account"]["waterfall"]["p6_equity_distribution_usd"] == 646_250
    assert d1["accounts_reconciliation"]["interest_account"]["conservation_residual_usd"] == 0
    assert d1["post_trade_tests"]["oc_ratio_exact"] == "3337/3000"
    assert d1["post_trade_tests"]["ic_ratio_exact"] == "38517/25750"
    assert d1["larch_bank_risk_statement"]["capital_status"] == "CAPITAL_RELIEF_ELIGIBLE_SEPARATELY_VERIFIED"
    assert d1["larch_bank_risk_statement"]["recognized_rwa_usd"] == 11_550_000
    assert d1["larch_bank_risk_statement"]["inferred_from_clo_tests"] is False
    assert d1["larch_bank_risk_statement"]["off_tranche_absent_from_oc_ic_usd"] == 6_000_000

    # Cycle 2A tie-out & immutable hash verification
    d2a = ev["cycle_2a_pre_shock"]
    d2a_rehash = _sha256({k: v for k, v in d2a.items() if k != "dossier_hash"})
    assert d2a["dossier_hash"] == d2a_rehash
    assert d2a["selected_loan_ids"] == ["C2-L1"]
    assert d2a["post_trade_tests"]["oc_ratio_exact"] == "10021/9000"
    assert d2a["post_trade_tests"]["ic_ratio_exact"] == "77059/51500"
    assert d2a["larch_bank_risk_statement"]["capital_status"] == "CAPITAL_RELIEF_UNPROVEN"
    assert d2a["larch_bank_risk_statement"]["recognized_rwa_usd"] == 100_000_000
    assert d2a["larch_bank_risk_statement"]["desk_memo_claim_struck"] is True

    # Path 2B tie-out & immutable original dossier verification
    r2b = ev["reopenings"]["SHOCK_2B_WITHDRAW_AND_SHIFT"]
    assert r2b["immutable_original_preserved"] is True
    assert r2b["immutable_original_dossier_hash"] == d2a["dossier_hash"]
    orig_2b_rehash = _sha256({k: v for k, v in r2b["immutable_original_dossier"].items() if k != "dossier_hash"})
    assert orig_2b_rehash == d2a["dossier_hash"]
    assert r2b["stale_backup_recheck"]["stale_backup_loan_ids"] == ["C2-L5"]
    assert r2b["stale_backup_recheck"]["still_feasible_after_shift"] is False
    d2b = r2b["reopened_dossier"]
    assert d2b["status"] == "PROPOSAL_READY"
    assert d2b["compliance_epoch"] == 2
    assert d2b["selected_loan_ids"] == ["C2-L2"]
    assert d2b["post_trade_tests"]["oc_ratio_exact"] == "2003/1800"
    assert d2b["post_trade_tests"]["ic_ratio_exact"] == "170972/115875"
    assert d2b["accounts_reconciliation"]["principal_account"]["closing_principal_cash_usd"] == 2_150_000
    assert d2b["larch_bank_risk_statement"]["capital_status"] == "CAPITAL_RELIEF_UNPROVEN"

    # Path 2C tie-out & NO_FEASIBLE_SET certificate verification
    r2c = ev["reopenings"]["SHOCK_2C_SEVERE_WITHDRAWAL_NO_FEASIBLE"]
    assert r2c["immutable_original_preserved"] is True
    assert r2c["immutable_original_dossier_hash"] == d2a["dossier_hash"]
    d2c = r2c["reopened_dossier"]
    assert d2c["status"] == "NO_FEASIBLE_SET"
    assert d2c["selected_loan_ids"] == []
    cert = d2c["no_feasible_certificate"]
    assert cert["all_binding_clauses"] == ["CAP30-CONC-HEALTHCARE", "CAP30-QUAL-WAL"]
    assert cert["cash_retention_valuation"]["principal_cash_retained_usd"] == 6_110_000
    assert cert["cash_retention_valuation"]["annual_cash_sweep_carry_usd"] == "244400.00"
    assert cert["cash_retention_valuation"]["opportunity_cost_vs_superseded_annual_usd"] == "251500.00"
    assert d2c["accounts_reconciliation"]["principal_account"]["closing_principal_cash_usd"] == 6_110_000

    # Unknown clause guard tie-out
    duk = ev["unknown_clause_guard"]
    assert duk["status"] == "BLOCKED_UNKNOWN_CLAUSE"
    assert duk["unknown_clauses"] == ["CAP30-ESG-CARBON-CAP"]
    assert duk["zero_silent_relaxation"] is True

    # CSV key tie-out
    with ev_csv_path.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 5
    by_stage = {r["stage_id"]: r for r in rows}
    assert by_stage["CYCLE_1"]["selected_loans"] == "C1-L1;C1-L2"
    assert by_stage["CYCLE_2A_PRE_SHOCK"]["selected_loans"] == "C2-L1"
    assert by_stage["CYCLE_2B_REOPEN_FRESH_FEASIBLE"]["selected_loans"] == "C2-L2"
    assert by_stage["CYCLE_2B_REOPEN_FRESH_FEASIBLE"]["reopened_from_hash_preserved"] == "TRUE"
    assert by_stage["CYCLE_2C_REOPEN_NO_FEASIBLE_SET"]["status"] == "NO_FEASIBLE_SET"
    assert by_stage["SCENARIO_UNKNOWN_CLAUSE_GUARD"]["status"] == "BLOCKED_UNKNOWN_CLAUSE"

    return {
        "cycle_1_oc": "3337/3000",
        "cycle_1_ic": "38517/25750",
        "cycle_1_equity_dist": c1_eq_dist,
        "cycle_2a_oc": "10021/9000",
        "cycle_2a_ic": "77059/51500",
        "cycle_2a_hash": d2a["dossier_hash"],
        "cycle_2b_oc": "2003/1800",
        "cycle_2b_ic": "170972/115875",
        "cycle_2c_oc": "3337/3000",
        "cycle_2c_ic": "18636/12875",
        "cycle_2c_cash_carry": 244_400,
        "stages_verified": len(rows),
    }


def format_report(summary: dict) -> str:
    lines = [
        "=== CHAPTER 30 INDEPENDENT CAPSTONE VERIFICATION ORACLE (oracle30.py) ===",
        "Deal: North Quay 1 | Branch: CAP30 | Cycles: 2 | Amendment: NQ1-AMD-03 -> NQ1-AMD-04 (A4)",
        "",
        "1. CYCLE 1 RECONCILIATION & GOVERNANCE (NQ1-AMD-03, Settle 2027-08-19, Epoch 0)",
        "  Interest Account : Open USD 50,000 + Loans 1,901,250 + Repaid 102,500 + Sweep 30,000 = 2,083,750 | Equity Dist: USD 646,250 | Close: USD 0 (Residual: 0)",
        "  Principal Account: Open USD 3,000,000 + Amort 1,000,000 + Prepay 4,000,000 = 8,000,000 | Purchases (C1-L1;C1-L2): 7,890,000 | Close: USD 110,000 (Residual: 0)",
        "  Post-Trade Tests : OC 3337/3000 (111.2333% PASS) | IC 38517/25750 (149.5806% PASS) | WAL 2.8420y (<=3.05y) | Healthcare 23.9736% (<=25.00%)",
        "  Larch Bank View  : CAPITAL_RELIEF_ELIGIBLE_SEPARATELY_VERIFIED | RWA USD 11,550,000 | Retained SPV USD 11,000,000 (USD 6,000,000 off-tranche absent from OC/IC) | inferred_from_clo_tests=False",
        "",
        "2. MID-FLIGHT AMENDMENT A4 SWITCH & CYCLE 2A APPROVAL (NQ1-AMD-04, Settle 2027-11-18, Epoch 1)",
        "  A4 Term Changes  : Healthcare Cap 25.00% -> 22.00% (blocks C2-L4 @ 23.96%, counterfactual PASS under AMD-03); WAL 3.05y -> stepped 2.75y (<=Nov 30) / 2.65y (>=Dec 01) (blocks C2-L3 @ 2.7758y)",
        "  Roll-Forward     : Open Principal USD 110,000 + Amort 3,000,000 + Prepay 3,000,000 = 6,110,000 | Open Interest USD 0 | Equity Dist: USD 638,350 | Close Interest: USD 0",
        "  Cycle 2A Approved: Primary C2-L1 (cost USD 4,900,000, WAL 2.6192y, OC 10021/9000, IC 77059/51500) | #2 Backup C2-L5 (WAL 2.6545y) | #3 C2-L2 (WAL 2.5918y)",
        f"  Immutable Hash   : {summary['cycle_2a_hash']}",
        "  Larch Bank View  : CAPITAL_RELIEF_UNPROVEN (RWA USD 100,000,000, Relief USD 0; post-A4 SRT gate unconfirmed, desk non-inference claim STRUCK)",
        "",
        "3. ACCEPTANCE CHALLENGE — POST-APPROVAL WITHDRAWAL + SETTLEMENT-DATE SHIFT REOPENING (Epoch 1 -> Epoch 2)",
        "  Path 2B (SHOCK_2B_WITHDRAW_AND_SHIFT): C2-L1 withdrawn + settle 2027-11-18 -> 2027-12-08 (+20d -> A4 WAL steps down to 2.65y)",
        "    - Original Cycle 2A immutable dossier hash preserved 100% untouched -> PASS",
        "    - Stale Cycle 2A #2 backup C2-L5 (WAL 2920/11 = 2.6545y > 2.65y) REJECTED on CAP30-QUAL-WAL -> PASS",
        "    - Fresh feasible proposal C2-L2 selected (cost USD 3,960,000, WAL 2.5918y, OC 2003/1800, IC 170972/115875 with 20/90 cash drag, Close Cash USD 2,150,000) -> PASS",
        "  Path 2C (SHOCK_2C_SEVERE_WITHDRAWAL_NO_FEASIBLE): C2-L1 & C2-L2 withdrawn + settle 2027-12-08",
        "    - Original Cycle 2A immutable dossier hash preserved 100% untouched -> PASS",
        "    - Emits legitimate NO_FEASIBLE_SET certificate (Binding Clauses: CAP30-CONC-HEALTHCARE [C2-L4], CAP30-QUAL-WAL [C2-L3, C2-L5]) -> PASS",
        "    - Cash-Retention Valuation: Retained USD 6,110,000 @ 400 bp = USD 244,400.00/yr | OC 3337/3000 | IC 18636/12875 | Opp Cost vs C2-L1: USD 251,500.00/yr -> PASS",
        "",
        "4. ZERO SILENT RELAXATION (UNKNOWN CLAUSE GUARD) & EVIDENCE TIE-OUT",
        "  Unknown Clause   : Injected CAP30-ESG-CARBON-CAP -> BLOCKED_UNKNOWN_CLAUSE (zero_silent_relaxation=True) -> PASS",
        f"  Evidence Tie-Out : {summary['stages_verified']}/5 stages in capstone30.json and cap30-key.csv matched 100% -> PASS",
        "",
        "ALL CHAPTER 30 ORACLE CHECKS PASSED (2 cycles; Amendment A4 switch; both reopening paths; Larch CRE40.24 non-inference; zero residual).",
    ]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    summary = verify_all()
    report = format_report(summary)
    out_path = EVIDENCE_DIR / "oracle30.txt"
    out_path.write_text(report, encoding="utf-8")
    print(report)
