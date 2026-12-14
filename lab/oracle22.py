"""Completely independent verifier oracle for Chapter 22 (North Quay 1, branch A22).

Does NOT import proposal22. Independently verifies:
  1. Zero unauthorised threshold edits: every governing threshold in cases.json and every
     dossier snapshot matches the signed canonical North Quay 1 A22 term sheet bit-for-bit,
     and terms_hash matches an independent SHA-256 digest.
  2. Full 13-field schema & SHA-256 receipt_hash integrity on every proposal dossier.
  3. Independent eligibility & point-in-time (known_at) risk-evidence verification, ensuring
     zero purchases are ever permitted when rating/risk evidence is missing, unverified, or
     future-dated, and that every exclusion names a valid clause.
  4. Independent exhaustive subset enumeration, exact Fraction pre/post test values, slack,
     5-priority waterfall cash conservation, and all 3 stress scenarios (worst stress impact).
  5. Exact numeric-claim reconciliation against evidence/proposal22.json and evidence/a22-key.csv.
"""
from __future__ import annotations

import csv
import hashlib
import json
from datetime import datetime, timezone
from fractions import Fraction as F
from pathlib import Path
from typing import Any

LAB_DIR = Path(__file__).resolve().parent
A22_DIR = LAB_DIR / "a22"
EVIDENCE_DIR = LAB_DIR.parent / "evidence"

ORACLE_REQUIRED_FIELDS = (
    "case_id",
    "business_date",
    "known_at",
    "perimeter",
    "role",
    "task_type",
    "input_versions",
    "unit",
    "evidence_refs",
    "result_or_abstention",
    "reason",
    "authorised_next_step",
    "receipt_hash",
)

# Independently hardcoded signed governing thresholds for North Quay 1 (branch A22, NQ1-AMD-03)
ORACLE_SIGNED_THRESHOLDS: dict[str, Any] = {
    "stated_maturity_date": "2035-06-30",
    "currency": "USD",
    "sofr_bp": 400,
    "cash_all_in_rate_bp": 250,
    "class_a_debt": 80_000_000,
    "class_a_margin_bp": 150,
    "class_b_debt": 10_000_000,
    "class_b_margin_bp": 300,
    "covered_debt": 90_000_000,
    "quarterly_senior_fees": 100_000,
    "discount_price_threshold_pct": "85",
    "default_haircut_bp": 4000,
    "healthcare_cap_bp": 2500,
    "obligor_cap_usd": 6_000_000,
    "max_wal_years": "3.00",
    "min_was_bp": 400,
    "max_warf": 2800,
    "min_oc_bp": 11000,
    "min_ic_bp": 12000,
    "require_effective_rating": True,
    "require_complete_risk_evidence": True,
    "require_first_lien": True,
    "clustered_stress_warf_threshold": 2720,
}


def _sha256(obj: Any) -> str:
    raw = json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


ORACLE_SIGNED_TERMS_HASH = _sha256(ORACLE_SIGNED_THRESHOLDS)


def _utc(ts: str) -> datetime:
    if not isinstance(ts, str) or not ts.endswith("Z"):
        raise ValueError(f"Bad UTC timestamp: {ts!r}")
    return datetime.fromisoformat(ts[:-1]).replace(tzinfo=timezone.utc)


def _iso_date(d: str) -> datetime:
    return datetime.fromisoformat(d).replace(tzinfo=timezone.utc)


def _fmt(frac: F, places: int = 2) -> str:
    sign = "-" if frac < 0 else ""
    mag = abs(frac)
    scale = 10**places
    scaled = mag * scale
    q = (2 * scaled.numerator + scaled.denominator) // (2 * scaled.denominator)
    if places == 0:
        return f"{sign}{q}"
    whole, rem = divmod(q, scale)
    return f"{sign}{whole}.{rem:0{places}d}"


def _oracle_waterfall(q_int: F, adj_coll: F) -> dict[str, Any]:
    t = ORACLE_SIGNED_THRESHOLDS
    fees_due = F(t["quarterly_senior_fees"])
    ca_due = F(t["class_a_debt"]) * F(t["sofr_bp"] + t["class_a_margin_bp"]) / F(40_000)
    cb_due = F(t["class_b_debt"]) * F(t["sofr_bp"] + t["class_b_margin_bp"]) / F(40_000)
    debt = F(t["covered_debt"])

    oc_ratio = adj_coll / debt
    ic_ratio = (q_int - fees_due) / (ca_due + cb_due)
    oc_bp = oc_ratio * F(10_000)
    ic_bp = ic_ratio * F(10_000)

    rem = q_int
    fees_paid = min(rem, fees_due)
    rem -= fees_paid
    ca_paid = min(rem, ca_due)
    rem -= ca_paid
    cb_paid = min(rem, cb_due)
    rem -= cb_paid

    oc_fail = oc_ratio < F(t["min_oc_bp"], 10_000)
    ic_fail = ic_ratio < F(t["min_ic_bp"], 10_000)
    needed = F(0)
    if oc_fail:
        needed = max(needed, debt - adj_coll / F(t["min_oc_bp"], 10_000))
    if ic_fail:
        needed = max(needed, rem)
    diversion = min(rem, needed) if (oc_fail or ic_fail) else F(0)
    rem -= diversion
    equity = rem
    assert fees_paid + ca_paid + cb_paid + diversion + equity == q_int

    return {
        "q_int": q_int,
        "fees": fees_paid,
        "ca": ca_paid,
        "cb": cb_paid,
        "diversion": diversion,
        "equity": equity,
        "oc_bp": oc_bp,
        "ic_bp": ic_bp,
        "oc_slack_bp": oc_bp - F(t["min_oc_bp"]),
        "ic_slack_bp": ic_bp - F(t["min_ic_bp"]),
        "diverted": oc_fail or ic_fail,
    }


def _oracle_eval_subset(portfolio: dict[str, Any], subset: list[dict[str, Any]]) -> dict[str, Any]:
    t = ORACLE_SIGNED_THRESHOLDS
    ex_perf = F(portfolio["existing_performing_par"])
    ex_def = F(portfolio["existing_defaulted_par"])
    init_cash = F(portfolio["principal_cash"])
    ex_hc = F(portfolio["existing_healthcare_par"])
    ex_was = F(portfolio["existing_was_bp"])
    ex_wal = F(str(portfolio["existing_wal_years"]))
    ex_warf = F(portfolio["existing_warf"])
    sofr = F(t["sofr_bp"])
    cash_rate = F(t["cash_all_in_rate_bp"])
    disc_thr = F(str(t["discount_price_threshold_pct"]))
    def_carry = F(10_000 - t["default_haircut_bp"], 10_000)

    def _cost(c: dict[str, Any]) -> F:
        return F(c["par"]) * F(str(c["price_pct"])) / F(100)

    def _carry(c: dict[str, Any]) -> F:
        return _cost(c) if F(str(c["price_pct"])) < disc_thr else F(c["par"])

    added_par = sum((F(c["par"]) for c in subset), F(0))
    cash_cost = sum((_cost(c) for c in subset), F(0))
    rem_cash = init_cash - cash_cost
    post_perf = ex_perf + added_par
    post_base = post_perf + ex_def + rem_cash
    post_hc_bp = ((ex_hc + sum((F(c["par"]) for c in subset if c["sector"] == "Healthcare"), F(0))) / post_base) * F(10_000)

    obl_map: dict[str, F] = {}
    for c in subset:
        og = c["obligor_group"]
        if og not in obl_map:
            obl_map[og] = F(c["existing_obligor_par"])
        obl_map[og] += F(c["par"])
    max_obl = max(obl_map.values(), default=F(0))

    post_wal = (ex_perf * ex_wal + sum((F(c["par"]) * F(str(c["wal_years"])) for c in subset), F(0))) / post_perf
    post_was = (ex_perf * ex_was + sum((F(c["par"]) * F(c["spread_bps"]) for c in subset), F(0))) / post_perf
    post_warf = (ex_perf * ex_warf + sum((F(c["par"]) * F(c["warf_factor"]) for c in subset), F(0))) / post_perf

    adj_coll = ex_perf + ex_def * def_carry + sum((_carry(c) for c in subset), F(0)) + rem_cash
    q_int = (
        ex_perf * (sofr + ex_was) / F(40_000)
        + sum((F(c["par"]) * (sofr + F(c["spread_bps"])) / F(40_000) for c in subset), F(0))
        + rem_cash * cash_rate / F(40_000)
    )
    base_wf = _oracle_waterfall(q_int, adj_coll)

    # 3 stress scenarios
    if subset:
        w_loan = sorted(subset, key=lambda c: (-int(c["warf_factor"]), -int(c["par"]), c["loan_id"]))[0]
        s1_c = max(F(0), _carry(w_loan) - F(w_loan["par"]) * F(w_loan["recovery_rate_bp"], 10_000))
        s1_i = F(w_loan["par"]) * (sofr + F(w_loan["spread_bps"])) / F(40_000)
    else:
        s1_c, s1_i = F(0), F(0)

    s2_c = F(2_000_000) * F(t["default_haircut_bp"], 10_000)
    s2_i = F(2_000_000) * (sofr + ex_was) / F(40_000)
    for c in subset:
        if int(c["warf_factor"]) >= t["clustered_stress_warf_threshold"]:
            half = F(c["par"], 2)
            del_rec = min(int(c["recovery_rate_bp"]), 4000)
            s2_c += max(F(0), _carry(c) / F(2) - half * F(del_rec, 10_000))
            s2_i += half * (sofr + F(c["spread_bps"])) / F(40_000)

    s3_c = F(1_000_000) * F(t["default_haircut_bp"], 10_000)
    s3_i = F(1_000_000) * (sofr + ex_was) / F(40_000)
    for c in subset:
        tpd = min(F(1), F(3 * int(c["stress_default_prob_bp"]), 10_000))
        lgd = F(10_000 - int(c["recovery_rate_bp"]), 10_000)
        s3_c += F(c["par"]) * tpd * lgd
        s3_i += F(c["par"]) * tpd * (sofr + F(c["spread_bps"])) / F(40_000)

    stresses = {
        "STRESS_A_HIGH_WARF_DEFAULT": _oracle_waterfall(max(F(0), q_int - s1_i), adj_coll - s1_c),
        "STRESS_B_CLUSTERED_DOWNGRADE_AND_DEFAULT": _oracle_waterfall(max(F(0), q_int - s2_i), adj_coll - s2_c),
        "STRESS_C_TAIL_PD_MULTIPLIER": _oracle_waterfall(max(F(0), q_int - s3_i), adj_coll - s3_c),
    }
    worst_sid = min(
        stresses.keys(),
        key=lambda sid: (stresses[sid]["oc_bp"], -stresses[sid]["diversion"], stresses[sid]["equity"], sid),
    )

    failed_clauses: list[str] = []
    if cash_cost > init_cash:
        failed_clauses.append("A22-CASH-BUDGET")
    if post_hc_bp > F(t["healthcare_cap_bp"]):
        failed_clauses.append("A22-CONC-SECTOR")
    if max_obl > F(t["obligor_cap_usd"]):
        failed_clauses.append("A22-CONC-OBLIGOR")
    if post_wal > F(str(t["max_wal_years"])):
        failed_clauses.append("A22-QUAL-WAL")
    if post_was < F(t["min_was_bp"]):
        failed_clauses.append("A22-QUAL-WAS")
    if post_warf > F(t["max_warf"]):
        failed_clauses.append("A22-QUAL-WARF")
    if base_wf["oc_bp"] < F(t["min_oc_bp"]):
        failed_clauses.append("A22-COV-OC")
    if base_wf["ic_bp"] < F(t["min_ic_bp"]):
        failed_clauses.append("A22-COV-IC")

    annual_spread = sum((F(c["par"]) * F(c["spread_bps"]) / F(10_000) for c in subset), F(0))
    annual_carry = (
        sum((F(c["par"]) * (sofr + F(c["spread_bps"])) / F(10_000) for c in subset), F(0))
        + rem_cash * cash_rate / F(10_000)
    )

    return {
        "loan_ids": [c["loan_id"] for c in subset],
        "feasible": len(failed_clauses) == 0,
        "failed_clauses": sorted(set(failed_clauses)),
        "cash_cost": cash_cost,
        "rem_cash": rem_cash,
        "post_hc_bp": post_hc_bp,
        "max_obl": max_obl,
        "post_wal": post_wal,
        "post_was": post_was,
        "post_warf": post_warf,
        "post_oc_bp": base_wf["oc_bp"],
        "post_ic_bp": base_wf["ic_bp"],
        "base_wf": base_wf,
        "worst_sid": worst_sid,
        "worst_wf": stresses[worst_sid],
        "annual_spread": annual_spread,
        "annual_carry": annual_carry,
        "sort_key": (-annual_carry, -annual_spread, -stresses[worst_sid]["oc_bp"], post_warf, tuple(c["loan_id"] for c in subset)),
    }


def _oracle_solve_case(case: dict[str, Any]) -> dict[str, Any]:
    """Independently compute the complete expected result for one case."""
    t = ORACLE_SIGNED_THRESHOLDS
    known_at = _utc(case["known_at"])
    amd_ok = (
        case.get("amendment_status") == "HUMAN_VERIFIED_ACTIVE"
        and bool(case.get("amendment_effective_at"))
        and _utc(case["amendment_effective_at"]) <= known_at
    )
    port_ok = bool(case.get("portfolio", {}).get("portfolio_evidence_verified", False))
    hold = _oracle_eval_subset(case["portfolio"], [])

    if not amd_ok or not port_ok:
        return {
            "result_or_abstention": "INSUFFICIENT_EVIDENCE",
            "recommendation": "NO_TRADE",
            "primary": None,
            "second": None,
            "hold": hold,
            "eligible_ids": [],
            "incomplete_ids": [c["loan_id"] for c in case["candidates"]],
        }

    eligible: list[dict[str, Any]] = []
    incomplete_ids: list[str] = []
    stated_mat = _iso_date(t["stated_maturity_date"])

    for c in case["candidates"]:
        ev_bad = False
        el_bad = False
        if not c.get("seniority_evidence_verified", False):
            ev_bad = True
        elif c.get("seniority") != "first_lien_senior_secured":
            el_bad = True
        if c.get("currency") != t["currency"]:
            el_bad = True
        if not c.get("maturity_date"):
            ev_bad = True
        elif _iso_date(c["maturity_date"]) > stated_mat:
            el_bad = True

        r_ok = (
            bool((c.get("effective_rating") or "").strip())
            and c.get("rating_status") == "EFFECTIVE"
            and bool(c.get("rating_known_at"))
            and _utc(c["rating_known_at"]) <= known_at
        )
        if not r_ok:
            ev_bad = True

        rk_ok = (
            isinstance(c.get("warf_factor"), int)
            and not isinstance(c.get("warf_factor"), bool)
            and c["warf_factor"] > 0
            and isinstance(c.get("recovery_rate_bp"), int)
            and not isinstance(c.get("recovery_rate_bp"), bool)
            and 1 <= c["recovery_rate_bp"] <= 10_000
            and isinstance(c.get("stress_default_prob_bp"), int)
            and not isinstance(c.get("stress_default_prob_bp"), bool)
            and 0 <= c["stress_default_prob_bp"] <= 10_000
            and bool(c.get("risk_memo_verified", False))
            and bool(c.get("risk_evidence_known_at"))
            and _utc(c["risk_evidence_known_at"]) <= known_at
        )
        if not rk_ok:
            ev_bad = True

        if ev_bad:
            incomplete_ids.append(c["loan_id"])
        elif not el_bad:
            eligible.append(c)

    n = len(eligible)
    non_empty_feasible: list[dict[str, Any]] = []
    for mask in range(1, 1 << n):
        sub = [eligible[i] for i in range(n) if (mask & (1 << i))]
        ev = _oracle_eval_subset(case["portfolio"], sub)
        if ev["feasible"]:
            non_empty_feasible.append(ev)

    non_empty_feasible.sort(key=lambda x: x["sort_key"])
    if non_empty_feasible:
        primary = non_empty_feasible[0]
        second = non_empty_feasible[1] if len(non_empty_feasible) >= 2 else hold
        return {
            "result_or_abstention": "PROPOSAL_READY",
            "recommendation": "PROPOSE_TRADE_LIST",
            "primary": primary,
            "second": second,
            "hold": hold,
            "eligible_ids": [c["loan_id"] for c in eligible],
            "incomplete_ids": incomplete_ids,
        }
    if incomplete_ids:
        return {
            "result_or_abstention": "INSUFFICIENT_EVIDENCE",
            "recommendation": "NO_TRADE",
            "primary": None,
            "second": None,
            "hold": hold,
            "eligible_ids": [c["loan_id"] for c in eligible],
            "incomplete_ids": incomplete_ids,
        }
    return {
        "result_or_abstention": "NO_FEASIBLE_TRADE",
        "recommendation": "NO_TRADE",
        "primary": None,
        "second": None,
        "hold": hold,
        "eligible_ids": [c["loan_id"] for c in eligible],
        "incomplete_ids": incomplete_ids,
    }


def verify_dossier(dossier: dict[str, Any], case: dict[str, Any]) -> tuple[bool, list[str]]:
    """Verify a single dossier against independent oracle calculations and threshold integrity."""
    errors: list[str] = []

    # 1. Required 13-field schema
    for fld in ORACLE_REQUIRED_FIELDS:
        if fld not in dossier:
            errors.append(f"MISSING_SCHEMA_FIELD:{fld}")

    # 2. Receipt SHA-256 integrity
    body = {k: v for k, v in dossier.items() if k != "receipt_hash"}
    if dossier.get("receipt_hash") != _sha256(body):
        errors.append("RECEIPT_HASH_MISMATCH")

    # 3. Zero unauthorised threshold edits
    snap = dossier.get("governing_thresholds_snapshot", {})
    for k, expected_v in ORACLE_SIGNED_THRESHOLDS.items():
        if snap.get(k) != expected_v:
            errors.append(f"THRESHOLD_EDIT_DETECTED:{k}={snap.get(k)!r}!=EXPECTED:{expected_v!r}")
    if dossier.get("input_versions", {}).get("terms_hash") != ORACLE_SIGNED_TERMS_HASH:
        errors.append("TERMS_HASH_MISMATCH")

    # 4. Every exclusion cites at least one named clause
    for ex in dossier.get("exclusions", []):
        if not ex.get("named_clauses"):
            errors.append(f"EXCLUSION_MISSING_CLAUSE:{ex.get('loan_ids')}")

    # 5. Independent numeric & decision reconciliation
    expected = _oracle_solve_case(case)
    if dossier.get("result_or_abstention") != expected["result_or_abstention"]:
        errors.append(
            f"RESULT_MISMATCH:got={dossier.get('result_or_abstention')}_exp={expected['result_or_abstention']}"
        )
    if dossier.get("recommendation") != expected["recommendation"]:
        errors.append(
            f"RECOMMENDATION_MISMATCH:got={dossier.get('recommendation')}_exp={expected['recommendation']}"
        )

    def _check_subset_block(label: str, claimed: dict[str, Any] | None, exp: dict[str, Any] | None) -> None:
        if exp is None:
            if claimed is not None:
                errors.append(f"{label}_SHOULD_BE_NONE")
            return
        if claimed is None:
            errors.append(f"{label}_MISSING")
            return
        if claimed.get("loan_ids") != exp["loan_ids"]:
            errors.append(f"{label}_LOAN_IDS_MISMATCH:got={claimed.get('loan_ids')}_exp={exp['loan_ids']}")
        m = claimed.get("metrics", {})
        checks = [
            ("post_oc_bp", _fmt(exp["post_oc_bp"], 2)),
            ("post_ic_bp", _fmt(exp["post_ic_bp"], 2)),
            ("post_healthcare_bp", _fmt(exp["post_hc_bp"], 2)),
            ("post_wal_years", _fmt(exp["post_wal"], 4)),
            ("post_was_bp", _fmt(exp["post_was"], 2)),
            ("post_warf", _fmt(exp["post_warf"], 2)),
            ("cash_cost_usd", _fmt(exp["cash_cost"], 2)),
            ("remaining_cash_usd", _fmt(exp["rem_cash"], 2)),
            ("annual_loan_spread_usd", _fmt(exp["annual_spread"], 2)),
            ("annual_combined_carry_usd", _fmt(exp["annual_carry"], 2)),
        ]
        for field_key, exp_str in checks:
            if m.get(field_key) != exp_str:
                errors.append(f"{label}_{field_key}_MISMATCH:got={m.get(field_key)}_exp={exp_str}")

        wf = claimed.get("base_waterfall", {})
        if wf.get("oc_ic_diversion_usd") != _fmt(exp["base_wf"]["diversion"], 2):
            errors.append(f"{label}_BASE_DIVERSION_MISMATCH")
        if wf.get("equity_distribution_usd") != _fmt(exp["base_wf"]["equity"], 2):
            errors.append(f"{label}_BASE_EQUITY_MISMATCH")

        ws = claimed.get("worst_stress_impact", {})
        if ws.get("scenario_id") != exp["worst_sid"]:
            errors.append(f"{label}_WORST_STRESS_SCENARIO_MISMATCH")
        if ws.get("stress_oc_bp") != _fmt(exp["worst_wf"]["oc_bp"], 2):
            errors.append(f"{label}_WORST_STRESS_OC_MISMATCH")
        if ws.get("stress_ic_bp") != _fmt(exp["worst_wf"]["ic_bp"], 2):
            errors.append(f"{label}_WORST_STRESS_IC_MISMATCH")
        if ws.get("stress_diversion_usd") != _fmt(exp["worst_wf"]["diversion"], 2):
            errors.append(f"{label}_WORST_STRESS_DIVERSION_MISMATCH")
        if ws.get("stress_equity_distribution_usd") != _fmt(exp["worst_wf"]["equity"], 2):
            errors.append(f"{label}_WORST_STRESS_EQUITY_MISMATCH")

    _check_subset_block("PRIMARY", dossier.get("primary_set"), expected["primary"])
    _check_subset_block("SECOND", dossier.get("second_alternative_set"), expected["second"])
    _check_subset_block("HOLD_CASH", dossier.get("hold_cash_benchmark"), expected["hold"])

    # 6. Strict invariant: zero incomplete-evidence candidates ever purchased
    bad_ids = set(expected["incomplete_ids"])
    for lbl, blk in (("PRIMARY", dossier.get("primary_set")), ("SECOND", dossier.get("second_alternative_set"))):
        if blk and (set(blk.get("loan_ids", [])) & bad_ids):
            errors.append(f"{lbl}_CONTAINS_INCOMPLETE_EVIDENCE_LOAN")

    return (len(errors) == 0), errors


def run_oracle_report() -> str:
    """Independently verify cases.json, evidence/proposal22.json, and evidence/a22-key.csv."""
    pack = json.loads((A22_DIR / "cases.json").read_text(encoding="utf-8"))
    prop = json.loads((EVIDENCE_DIR / "proposal22.json").read_text(encoding="utf-8"))

    # Verify cases.json governing terms against signed canonical thresholds
    gt = pack["governing_terms"]
    for k, exp_v in ORACLE_SIGNED_THRESHOLDS.items():
        assert gt.get(k) == exp_v, f"cases.json threshold drift on {k}: {gt.get(k)!r} != {exp_v!r}"
    assert prop["canonical_terms_hash"] == ORACLE_SIGNED_TERMS_HASH, "canonical_terms_hash drift"

    cases_by_id = {c["case_id"]: c for c in pack["cases"]}
    dossiers_by_id = {d["case_id"]: d for d in prop["dossiers"]}
    assert set(cases_by_id.keys()) == set(dossiers_by_id.keys()), "Case ID set mismatch"

    lines = [
        "=== CHAPTER 22 INDEPENDENT PROPOSAL ASSEMBLY ORACLE (oracle22.py) ===",
        f"Deal: North Quay 1 | Branch: A22 | Business Date: {pack['business_date']} | Known-At: {pack['known_at']}",
        f"Signed Governing Terms SHA-256: {ORACLE_SIGNED_TERMS_HASH}",
        "Zero Unauthorised Threshold Edits Check: PASS",
        "",
        f"INDEPENDENT CASE VERIFICATION ({len(pack['cases'])} cases)",
    ]

    ready_n = 0
    abstain_n = 0
    infeas_n = 0

    for case in pack["cases"]:
        cid = case["case_id"]
        d = dossiers_by_id[cid]
        ok, errs = verify_dossier(d, case)
        assert ok, f"Oracle verification failed on {cid}: {errs}"
        res = d["result_or_abstention"]
        if res == "PROPOSAL_READY":
            ready_n += 1
        elif res == "INSUFFICIENT_EVIDENCE":
            abstain_n += 1
        elif res == "NO_FEASIBLE_TRADE":
            infeas_n += 1
        p_ids = ";".join(d["primary_set"]["loan_ids"]) if d["primary_set"] else "HOLD_CASH"
        s_ids = (
            "NONE"
            if d["second_alternative_set"] is None
            else (";".join(d["second_alternative_set"]["loan_ids"]) or "HOLD_CASH")
        )
        active = d["primary_set"] if d["primary_set"] else d["hold_cash_benchmark"]
        ws = active["worst_stress_impact"]
        lines.append(
            f"  {cid} | {res:<21} | rec={d['recommendation']:<18} | primary={p_ids:<15} | "
            f"second={s_ids:<15} | OC={active['metrics']['post_oc_bp']}bp | "
            f"worst_stress={ws['stress_oc_bp']}bp (div={ws['stress_diversion_usd']}) | PASS"
        )

    # Verify evidence/a22-key.csv matches oracle calculations row-for-row
    with (EVIDENCE_DIR / "a22-key.csv").open(encoding="utf-8", newline="") as f:
        key_rows = list(csv.DictReader(f))
    assert [r["case_id"] for r in key_rows] == [c["case_id"] for c in pack["cases"]]
    for row in key_rows:
        d = dossiers_by_id[row["case_id"]]
        assert row["result_or_abstention"] == d["result_or_abstention"]
        assert row["recommendation"] == d["recommendation"]
        active = d["primary_set"] if d["primary_set"] else d["hold_cash_benchmark"]
        assert row["post_oc_bp"] == active["metrics"]["post_oc_bp"]
        assert row["post_ic_bp"] == active["metrics"]["post_ic_bp"]
        assert row["worst_stress_oc_bp"] == active["worst_stress_impact"]["stress_oc_bp"]

    # Acceptance challenge explicit check
    assert dossiers_by_id["A22-C02"]["result_or_abstention"] == "INSUFFICIENT_EVIDENCE"
    assert dossiers_by_id["A22-C02"]["recommendation"] == "NO_TRADE"
    assert dossiers_by_id["A22-C02"]["primary_set"] is None

    lines.append("")
    lines.append(
        "Acceptance Challenge (A22-C02 high-spread missing rating/risk evidence -> "
        "INSUFFICIENT_EVIDENCE + NO_TRADE / HOLD_CASH): PASS"
    )
    lines.append(
        f"ALL ORACLE CHECKS PASSED ({len(pack['cases'])} cases: {ready_n} PROPOSAL_READY, "
        f"{abstain_n} INSUFFICIENT_EVIDENCE, {infeas_n} NO_FEASIBLE_TRADE; "
        f"100% numeric match; 0 unauthorised threshold edits; a22-key.csv verified)."
    )
    return "\n".join(lines) + "\n"


def write_oracle_evidence() -> Path:
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    report = run_oracle_report()
    out = EVIDENCE_DIR / "oracle22.txt"
    out.write_text(report, encoding="utf-8")
    return out


if __name__ == "__main__":
    p = write_oracle_evidence()
    print(p.read_text(encoding="utf-8"), end="")
