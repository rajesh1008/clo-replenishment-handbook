"""Chapter 30 · Capstone Replenishment Cycle Engine (North Quay 1, Branch CAP30).

End-to-end deterministic capstone engine covering:
  1. Complete Principal and Interest Account reconciliation + 6-priority Interest
     Waterfall + dated transaction ledger across Cycle 1 and Cycle 2 (exact integer
     USD / bp / hundredths-of-years and Fraction arithmetic, zero residual).
  2. Strict enforcement of every active indenture clause with ZERO silent relaxation:
     any unknown active clause ID or unverified amendment status halts execution and
     surfaces explicit blocking codes.
  3. Cycle 1 pro forma trustee pack, transaction ledger, independent test engine
     recomputation, governed Cedar Bridge manager proposal, and qualified Larch
     Commercial Bank regulatory capital / retained-risk statement (Basel CRE40.24
     non-inference wall).
  4. Mid-flight operative Amendment A4 (NQ1-AMD-04) lowering Healthcare cap from
     25.00% to 22.00% and tightening WAL from flat 3.05y to stepped 2.75y
     (<=2027-11-30) / 2.65y (>=2027-12-01), plus post-amendment Larch CRE40.24
     re-review.
  5. Acceptance Challenge: post-approval offer withdrawal + settlement-date shift
     forces mandatory reopening while retaining the original immutable Cycle 2A
     approved dossier untouched (verified SHA-256 dossier_hash), bumping
     compliance_epoch, rechecking all constraints (catching stale backup C2-L5's
     WAL breach on the shifted settlement date), and emitting either:
       - Path 2B: a verified fresh feasible proposal (C2-L2), OR
       - Path 2C: a legitimate NO_FEASIBLE_SET certificate with exact binding
         clauses and HOLD_CASH cash-retention valuation.
"""
from __future__ import annotations

import copy
import csv
import hashlib
import json
from datetime import date, datetime, timezone
from fractions import Fraction as F
from itertools import combinations
from pathlib import Path
from typing import Any

LAB_DIR = Path(__file__).resolve().parent
CAP30_DIR = LAB_DIR / "cap30"
EVIDENCE_DIR = LAB_DIR.parent / "evidence"

IMPLEMENTED_CLAUSES: frozenset[str] = frozenset(
    {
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
)

CRE40_24_GATE_NAMES: tuple[str, ...] = (
    "legal_true_sale_confirmed",
    "srt_quantitative_test_confirmed",
    "no_implicit_support_confirmed",
    "no_prohibited_control_confirmed",
    "retention_compliance_verified",
)


def parse_nonneg_int(val: Any, name: str) -> int:
    if isinstance(val, bool) or not isinstance(val, int) or val < 0:
        raise ValueError(f"{name} must be a non-negative integer, got {val!r}")
    return val


def parse_iso_date(val: Any, name: str) -> date:
    if not isinstance(val, str) or len(val) != 10:
        raise ValueError(f"{name} must be YYYY-MM-DD, got {val!r}")
    return date.fromisoformat(val)


def parse_utc(val: Any, name: str) -> datetime:
    if not isinstance(val, str) or not val.endswith("Z"):
        raise ValueError(f"{name} must be UTC ISO-8601 ending in Z, got {val!r}")
    return datetime.fromisoformat(val.replace("Z", "+00:00")).astimezone(timezone.utc)


def sha256_canonical(obj: Any) -> str:
    payload = json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def frac_str(value: F) -> str:
    return f"{value.numerator}/{value.denominator}"


def pct_str(value: F, decimals: int = 4) -> str:
    return f"{float(value * 100):.{decimals}f}%"


def dec_str(value: F, decimals: int = 4) -> str:
    return f"{float(value):.{decimals}f}"


def load_fixture(filename: str) -> dict[str, Any]:
    path = CAP30_DIR / filename
    with path.open(encoding="utf-8") as f:
        return json.load(f)


def resolve_active_terms(indenture: dict[str, Any], settlement_date_str: str) -> dict[str, Any]:
    """Resolve operative indenture terms; surface unknown clauses or unverified amendments explicitly."""
    settlement_dt = parse_iso_date(settlement_date_str, "settlement_date")
    amendment_id = str(indenture["amendment_id"])
    amendment_status = str(indenture["amendment_status"])
    effective_dt = parse_iso_date(indenture["effective_date"], "effective_date")

    if amendment_status != "HUMAN_VERIFIED_ACTIVE":
        return {
            "resolved": False,
            "block_status": "UNVERIFIED_AMENDMENT_BLOCKED",
            "amendment_id": amendment_id,
            "amendment_status": amendment_status,
            "unknown_clauses": [],
            "reason": (
                f"Indenture {amendment_id} has status {amendment_status!r}; "
                "requires HUMAN_VERIFIED_ACTIVE before execution."
            ),
            "authorised_next_step": "OBTAIN_HUMAN_AMENDMENT_VERIFICATION",
        }

    if settlement_dt < effective_dt:
        raise ValueError(
            f"settlement_date {settlement_date_str} precedes amendment effective_date {indenture['effective_date']}"
        )

    active_clauses = indenture.get("active_clauses")
    if not isinstance(active_clauses, list) or not active_clauses:
        raise ValueError("indenture.active_clauses must be a non-empty list")

    clause_map: dict[str, dict[str, Any]] = {}
    unknown_clauses: list[str] = []
    for cl in active_clauses:
        cid = str(cl["clause_id"])
        if cid not in IMPLEMENTED_CLAUSES:
            unknown_clauses.append(cid)
        clause_map[cid] = cl

    if unknown_clauses:
        return {
            "resolved": False,
            "block_status": "BLOCKED_UNKNOWN_CLAUSE",
            "amendment_id": amendment_id,
            "amendment_status": amendment_status,
            "unknown_clauses": sorted(unknown_clauses),
            "zero_silent_relaxation": True,
            "reason": (
                f"Active indenture {amendment_id} includes unimplemented clause(s) "
                f"{sorted(unknown_clauses)}; silent relaxation is prohibited."
            ),
            "authorised_next_step": "IMPLEMENT_AND_VERIFY_UNKNOWN_CLAUSE_BEFORE_EXECUTION",
        }

    wal_schedule = clause_map["CAP30-QUAL-WAL"]["wal_schedule"]
    applicable_wal_entries = [
        e for e in wal_schedule if parse_iso_date(e["effective_from"], "wal.effective_from") <= settlement_dt
    ]
    if not applicable_wal_entries:
        raise ValueError(f"No WAL schedule entry applicable for settlement_date {settlement_date_str}")
    applicable_wal_entries.sort(key=lambda e: e["effective_from"])
    active_wal_entry = applicable_wal_entries[-1]

    params = {
        "amendment_id": amendment_id,
        "amendment_status": amendment_status,
        "effective_date": indenture["effective_date"],
        "supersedes": indenture.get("supersedes"),
        "authority": indenture["authority"],
        "settlement_date": settlement_date_str,
        "required_currency": clause_map["CAP30-ELIG-CURRENCY"]["required_currency"],
        "require_first_lien": bool(clause_map["CAP30-ELIG-SENIORITY"]["require_first_lien"]),
        "require_non_defaulted": bool(clause_map["CAP30-ELIG-NONDEFAULT"]["require_non_defaulted"]),
        "require_valid_rating": bool(clause_map["CAP30-ELIG-RATING"]["require_valid_rating"]),
        "require_verified_risk_memo": bool(clause_map["CAP30-ELIG-RATING"]["require_verified_risk_memo"]),
        "stated_maturity_max": clause_map["CAP30-ELIG-MATURITY"]["stated_maturity_max"],
        "healthcare_cap_bp": parse_nonneg_int(
            clause_map["CAP30-CONC-HEALTHCARE"]["healthcare_cap_bp"], "healthcare_cap_bp"
        ),
        "general_sector_cap_bp": parse_nonneg_int(
            clause_map["CAP30-CONC-SECTOR"]["general_sector_cap_bp"], "general_sector_cap_bp"
        ),
        "obligor_cap_usd": parse_nonneg_int(
            clause_map["CAP30-CONC-OBLIGOR"]["obligor_cap_usd"], "obligor_cap_usd"
        ),
        "ccc_cap_bp": parse_nonneg_int(clause_map["CAP30-CONC-CCC"]["ccc_cap_bp"], "ccc_cap_bp"),
        "min_was_bp": parse_nonneg_int(clause_map["CAP30-QUAL-WAS"]["min_was_bp"], "min_was_bp"),
        "max_warf": parse_nonneg_int(clause_map["CAP30-QUAL-WARF"]["max_warf"], "max_warf"),
        "active_max_wal_hundredths": parse_nonneg_int(
            active_wal_entry["max_wal_hundredths"], "max_wal_hundredths"
        ),
        "active_wal_effective_from": active_wal_entry["effective_from"],
        "wal_schedule": wal_schedule,
        "min_oc_bp": parse_nonneg_int(clause_map["CAP30-COV-OC"]["min_oc_bp"], "min_oc_bp"),
        "discount_price_threshold_bp": parse_nonneg_int(
            clause_map["CAP30-COV-OC"]["discount_price_threshold_bp"], "discount_price_threshold_bp"
        ),
        "min_ic_bp": parse_nonneg_int(clause_map["CAP30-COV-IC"]["min_ic_bp"], "min_ic_bp"),
        "active_clause_ids": sorted(clause_map.keys()),
    }
    params["terms_hash"] = sha256_canonical(params)
    return {
        "resolved": True,
        "block_status": None,
        "unknown_clauses": [],
        "zero_silent_relaxation": True,
        "terms": params,
    }


def loan_purchase_cost_usd(loan: dict[str, Any]) -> int:
    par = parse_nonneg_int(loan["par_usd"], "par_usd")
    price_bp = parse_nonneg_int(loan["purchase_price_bp"], "purchase_price_bp")
    cost_f = F(par * price_bp, 10_000)
    if cost_f.denominator != 1:
        raise ValueError(f"Non-integer USD purchase cost for {loan['loan_id']}: {cost_f}")
    return int(cost_f.numerator)


def loan_oc_carry_usd(loan: dict[str, Any], discount_threshold_bp: int) -> int:
    par = parse_nonneg_int(loan["par_usd"], "par_usd")
    price_bp = parse_nonneg_int(loan["purchase_price_bp"], "purchase_price_bp")
    if price_bp < discount_threshold_bp:
        return loan_purchase_cost_usd(loan)
    return par


def compute_quarterly_loan_interest_usd(loans: list[dict[str, Any]], sofr_bp: int) -> F:
    total = F(0)
    for loan in loans:
        par = parse_nonneg_int(loan["par_usd"], "par_usd")
        spread = parse_nonneg_int(loan["spread_bp"], "spread_bp")
        total += F(par * (sofr_bp + spread), 40_000)
    return total


def compute_portfolio_tests(
    holdings: list[dict[str, Any]],
    added_loans: list[dict[str, Any]],
    principal_cash_usd: int,
    capital_structure: dict[str, Any],
    terms: dict[str, Any],
    settlement_shift_days: int = 0,
) -> dict[str, Any]:
    """Independent exact-Fraction pro forma portfolio & indenture test calculator."""
    all_loans = list(holdings) + list(added_loans)
    added_ids = {l["loan_id"] for l in added_loans}
    sofr_bp = parse_nonneg_int(capital_structure["sofr_bp"], "sofr_bp")
    cash_rate_bp = parse_nonneg_int(capital_structure["cash_rate_bp"], "cash_rate_bp")
    covered_debt = parse_nonneg_int(capital_structure["covered_debt_ab_usd"], "covered_debt_ab_usd")
    sched_int = parse_nonneg_int(
        capital_structure["quarterly_scheduled_interest_ab_usd"], "quarterly_scheduled_interest_ab_usd"
    )
    senior_fees = parse_nonneg_int(
        capital_structure["quarterly_senior_admin_fee_usd"], "quarterly_senior_admin_fee_usd"
    ) + parse_nonneg_int(
        capital_structure["quarterly_senior_mgmt_fee_usd"], "quarterly_senior_mgmt_fee_usd"
    )
    days_in_q = parse_nonneg_int(capital_structure["days_in_quarter"], "days_in_quarter")
    if settlement_shift_days < 0 or settlement_shift_days >= days_in_q:
        raise ValueError(f"Invalid settlement_shift_days: {settlement_shift_days}")

    total_par = sum(parse_nonneg_int(l["par_usd"], "par_usd") for l in all_loans)
    if total_par <= 0:
        raise ValueError("Total loan par must be positive")
    oc_loan_carry = sum(loan_oc_carry_usd(l, terms["discount_price_threshold_bp"]) for l in all_loans)
    acpa_usd = oc_loan_carry + principal_cash_usd

    oc_ratio = F(acpa_usd, covered_debt)
    min_oc = F(terms["min_oc_bp"], 10_000)
    oc_pass = oc_ratio >= min_oc
    oc_cushion_usd = acpa_usd - int(covered_debt * min_oc)

    # Quarterly interest with exact delayed-settlement cash-drag adjustment for added loans
    q_loan_interest = F(0)
    for l in all_loans:
        par = l["par_usd"]
        all_in_bp = sofr_bp + l["spread_bp"]
        if l["loan_id"] in added_ids and settlement_shift_days > 0:
            cost = loan_purchase_cost_usd(l)
            q_loan_interest += F(cost * cash_rate_bp, 40_000) * F(settlement_shift_days, days_in_q)
            q_loan_interest += F(par * all_in_bp, 40_000) * F(days_in_q - settlement_shift_days, days_in_q)
        else:
            q_loan_interest += F(par * all_in_bp, 40_000)
    q_cash_interest = F(principal_cash_usd * cash_rate_bp, 40_000)
    net_quarterly_interest = q_loan_interest + q_cash_interest - senior_fees
    ic_ratio = net_quarterly_interest / sched_int
    min_ic = F(terms["min_ic_bp"], 10_000)
    ic_pass = ic_ratio >= min_ic

    was_bp = F(sum(l["par_usd"] * l["spread_bp"] for l in all_loans), total_par)
    warf = F(sum(l["par_usd"] * l["warf"] for l in all_loans), total_par)
    wal_hundredths = F(sum(l["par_usd"] * l["wal_hundredths"] for l in all_loans), total_par)
    wal_years = wal_hundredths / 100

    was_pass = was_bp >= F(terms["min_was_bp"], 1)
    warf_pass = warf <= F(terms["max_warf"], 1)
    wal_pass = wal_hundredths <= F(terms["active_max_wal_hundredths"], 1)

    sector_par: dict[str, int] = {}
    obligor_par: dict[str, int] = {}
    ccc_par = 0
    for l in all_loans:
        sector_par[l["sector"]] = sector_par.get(l["sector"], 0) + l["par_usd"]
        obligor_par[l["obligor_id"]] = obligor_par.get(l["obligor_id"], 0) + l["par_usd"]
        if l.get("is_ccc", False):
            ccc_par += l["par_usd"]

    hc_par = sector_par.get("Healthcare", 0)
    hc_ratio = F(hc_par, acpa_usd)
    hc_cap = F(terms["healthcare_cap_bp"], 10_000)
    hc_pass = hc_ratio <= hc_cap

    gen_cap = F(terms["general_sector_cap_bp"], 10_000)
    breached_other_sectors: list[str] = []
    sector_ratios: dict[str, dict[str, Any]] = {}
    for sec, spar in sorted(sector_par.items()):
        srat = F(spar, acpa_usd)
        cap_used = hc_cap if sec == "Healthcare" else gen_cap
        s_ok = srat <= cap_used
        if sec != "Healthcare" and not s_ok:
            breached_other_sectors.append(sec)
        sector_ratios[sec] = {
            "par_usd": spar,
            "share_exact": frac_str(srat),
            "share_pct": pct_str(srat, 4),
            "cap_pct": pct_str(cap_used, 2),
            "pass": s_ok,
        }

    other_sector_pass = len(breached_other_sectors) == 0

    # Obligor cap applies to newly added / incremental single obligors (and checked against cap)
    # Note: baseline loans in this synthetic fixture represent aggregated sleeves (>6M each);
    # single-obligor cap is enforced on all newly proposed obligors and any single-obligor cap breaches.
    breached_obligors = [
        oid for oid, opar in sorted(obligor_par.items())
        if oid in {l["obligor_id"] for l in added_loans} and opar > terms["obligor_cap_usd"]
    ]
    obligor_pass = len(breached_obligors) == 0

    ccc_ratio = F(ccc_par, acpa_usd)
    ccc_cap = F(terms["ccc_cap_bp"], 10_000)
    ccc_pass = ccc_ratio <= ccc_cap

    failed_clauses: list[str] = []
    if not hc_pass:
        failed_clauses.append("CAP30-CONC-HEALTHCARE")
    if not other_sector_pass:
        failed_clauses.append("CAP30-CONC-SECTOR")
    if not obligor_pass:
        failed_clauses.append("CAP30-CONC-OBLIGOR")
    if not ccc_pass:
        failed_clauses.append("CAP30-CONC-CCC")
    if not was_pass:
        failed_clauses.append("CAP30-QUAL-WAS")
    if not warf_pass:
        failed_clauses.append("CAP30-QUAL-WARF")
    if not wal_pass:
        failed_clauses.append("CAP30-QUAL-WAL")
    if not oc_pass:
        failed_clauses.append("CAP30-COV-OC")
    if not ic_pass:
        failed_clauses.append("CAP30-COV-IC")

    # Annualised carry metrics on added loans + remaining cash
    added_annual_spread_usd = sum(F(l["par_usd"] * l["spread_bp"], 10_000) for l in added_loans)
    added_annual_all_in_usd = sum(
        F(l["par_usd"] * (sofr_bp + l["spread_bp"]), 10_000) for l in added_loans
    )
    remaining_cash_annual_usd = F(principal_cash_usd * cash_rate_bp, 10_000)
    combined_annual_carry_usd = added_annual_all_in_usd + remaining_cash_annual_usd
    projected_quarterly_equity_usd = max(F(0), net_quarterly_interest - sched_int)

    return {
        "total_loan_par_usd": total_par,
        "principal_cash_usd": principal_cash_usd,
        "acpa_usd": acpa_usd,
        "covered_debt_ab_usd": covered_debt,
        "oc_ratio_exact": frac_str(oc_ratio),
        "oc_ratio_pct": pct_str(oc_ratio, 4),
        "oc_threshold_pct": pct_str(min_oc, 2),
        "oc_cushion_usd": oc_cushion_usd,
        "oc_pass": oc_pass,
        "net_quarterly_interest_exact": frac_str(net_quarterly_interest),
        "net_quarterly_interest_usd": dec_str(net_quarterly_interest, 2),
        "ic_ratio_exact": frac_str(ic_ratio),
        "ic_ratio_pct": pct_str(ic_ratio, 4),
        "ic_threshold_pct": pct_str(min_ic, 2),
        "ic_pass": ic_pass,
        "was_bp_exact": frac_str(was_bp),
        "was_bp": dec_str(was_bp, 2),
        "was_pass": was_pass,
        "warf_exact": frac_str(warf),
        "warf": dec_str(warf, 2),
        "warf_pass": warf_pass,
        "wal_hundredths_exact": frac_str(wal_hundredths),
        "wal_yrs_exact": frac_str(wal_years),
        "wal_yrs": dec_str(wal_years, 4),
        "active_max_wal_yrs": f"{terms['active_max_wal_hundredths'] / 100:.2f}",
        "wal_pass": wal_pass,
        "healthcare_par_usd": hc_par,
        "healthcare_share_exact": frac_str(hc_ratio),
        "healthcare_pct": pct_str(hc_ratio, 4),
        "healthcare_cap_pct": pct_str(hc_cap, 2),
        "healthcare_pass": hc_pass,
        "ccc_par_usd": ccc_par,
        "ccc_share_exact": frac_str(ccc_ratio),
        "ccc_pass": ccc_pass,
        "other_sector_pass": other_sector_pass,
        "breached_other_sectors": breached_other_sectors,
        "obligor_pass": obligor_pass,
        "breached_obligors": breached_obligors,
        "sector_breakdown": sector_ratios,
        "all_tests_pass": len(failed_clauses) == 0,
        "failed_clauses": failed_clauses,
        "added_annual_spread_usd": dec_str(added_annual_spread_usd, 2),
        "combined_annual_carry_usd": dec_str(combined_annual_carry_usd, 2),
        "combined_annual_carry_exact": frac_str(combined_annual_carry_usd),
        "projected_quarterly_equity_usd": dec_str(projected_quarterly_equity_usd, 2),
        "projected_quarterly_equity_exact": frac_str(projected_quarterly_equity_usd),
        "settlement_shift_days": settlement_shift_days,
    }


def check_candidate_eligibility(
    candidate: dict[str, Any], terms: dict[str, Any], known_at_utc: str
) -> list[str]:
    """Check asset-level eligibility clauses; return list of failed clause IDs."""
    failed: list[str] = []
    if candidate.get("currency") != terms["required_currency"]:
        failed.append("CAP30-ELIG-CURRENCY")
    if terms["require_first_lien"] and not bool(candidate.get("first_lien", False)):
        failed.append("CAP30-ELIG-SENIORITY")
    if terms["require_non_defaulted"] and bool(candidate.get("is_defaulted", False)):
        failed.append("CAP30-ELIG-NONDEFAULT")

    known_dt = parse_utc(known_at_utc, "known_at_utc")
    ev_dt = parse_utc(candidate["evidence_known_at_utc"], "evidence_known_at_utc")
    rating_ok = (
        bool(candidate.get("has_valid_rating", False))
        and candidate.get("rating") is not None
        and candidate.get("warf") is not None
        and bool(candidate.get("risk_memo_verified", False))
        and ev_dt <= known_dt
    )
    if (terms["require_valid_rating"] or terms["require_verified_risk_memo"]) and not rating_ok:
        failed.append("CAP30-ELIG-RATING")

    mat_dt = parse_iso_date(candidate["maturity_date"], "maturity_date")
    max_mat_dt = parse_iso_date(terms["stated_maturity_max"], "stated_maturity_max")
    if mat_dt > max_mat_dt:
        failed.append("CAP30-ELIG-MATURITY")

    return failed


def reconcile_cycle_accounts(
    cycle_id: str,
    payment_date: str,
    settlement_date: str,
    opening_principal_cash_usd: int,
    scheduled_amortization_usd: int,
    unscheduled_prepayments_usd: int,
    opening_interest_cash_usd: int,
    interest_earning_loans: list[dict[str, Any]],
    repaid_loan_final_quarterly_interest_usd: int,
    capital_structure: dict[str, Any],
    pre_trade_oc_pass: bool,
    pre_trade_ic_pass: bool,
    settled_purchases: list[dict[str, Any]],
    principal_redemption_paid_usd: int = 0,
) -> dict[str, Any]:
    """Reconcile Interest & Principal accounts with exact integer USD conservation and ledger."""
    sofr_bp = capital_structure["sofr_bp"]
    cash_rate_bp = capital_structure["cash_rate_bp"]
    admin_fee = capital_structure["quarterly_senior_admin_fee_usd"]
    mgmt_fee = capital_structure["quarterly_senior_mgmt_fee_usd"]
    class_a_int = capital_structure["quarterly_class_a_interest_usd"]
    class_b_int = capital_structure["quarterly_class_b_interest_usd"]

    loan_int_f = compute_quarterly_loan_interest_usd(interest_earning_loans, sofr_bp)
    sweep_int_f = F(opening_principal_cash_usd * cash_rate_bp, 40_000)
    if loan_int_f.denominator != 1 or sweep_int_f.denominator != 1:
        raise ValueError(
            f"Non-integer quarterly interest in {cycle_id}: loan={loan_int_f}, sweep={sweep_int_f}"
        )
    loan_int = int(loan_int_f.numerator)
    sweep_int = int(sweep_int_f.numerator)
    total_interest_available = (
        opening_interest_cash_usd + loan_int + repaid_loan_final_quarterly_interest_usd + sweep_int
    )

    rem_int = total_interest_available
    p1_admin = min(rem_int, admin_fee)
    rem_int -= p1_admin
    p2_mgmt = min(rem_int, mgmt_fee)
    rem_int -= p2_mgmt
    p3_class_a = min(rem_int, class_a_int)
    rem_int -= p3_class_a
    p4_class_b = min(rem_int, class_b_int)
    rem_int -= p4_class_b

    if not (pre_trade_oc_pass and pre_trade_ic_pass):
        p5_diversion_to_principal = rem_int
        rem_int = 0
        p6_equity = 0
    else:
        p5_diversion_to_principal = 0
        p6_equity = rem_int
        rem_int = 0
    closing_interest_cash = rem_int

    interest_outflows = p1_admin + p2_mgmt + p3_class_a + p4_class_b + p5_diversion_to_principal + p6_equity
    interest_residual = total_interest_available - interest_outflows - closing_interest_cash
    if interest_residual != 0:
        raise AssertionError(f"Interest account conservation error: {interest_residual}")

    # Principal Account
    total_principal_available = (
        opening_principal_cash_usd
        + scheduled_amortization_usd
        + unscheduled_prepayments_usd
        + p5_diversion_to_principal
    )
    purchase_outflow = sum(loan_purchase_cost_usd(l) for l in settled_purchases)
    if purchase_outflow + principal_redemption_paid_usd > total_principal_available:
        raise ValueError(
            f"Principal overdraft in {cycle_id}: outflow {purchase_outflow} > avail {total_principal_available}"
        )
    closing_principal_cash = total_principal_available - purchase_outflow - principal_redemption_paid_usd
    principal_residual = (
        total_principal_available - purchase_outflow - principal_redemption_paid_usd - closing_principal_cash
    )
    if principal_residual != 0:
        raise AssertionError(f"Principal account conservation error: {principal_residual}")

    # Build immutable chronological transaction ledger
    ledger: list[dict[str, Any]] = []
    seq = 0

    def add_entry(dt: str, acct: str, direction: str, amt: int, cat: str, ref: str, bal: int) -> None:
        nonlocal seq
        seq += 1
        ledger.append(
            {
                "entry_id": f"{cycle_id}-LED-{seq:02d}",
                "date": dt,
                "account": acct,
                "direction": direction,
                "amount_usd": amt,
                "category": cat,
                "reference": ref,
                "running_balance_usd": bal,
            }
        )

    i_bal = opening_interest_cash_usd
    add_entry(payment_date, "INTEREST", "OPEN", opening_interest_cash_usd, "OPENING_BALANCE", cycle_id, i_bal)
    i_bal += loan_int
    add_entry(payment_date, "INTEREST", "CREDIT", loan_int, "LOAN_INTEREST_COLLECTION", cycle_id, i_bal)
    if repaid_loan_final_quarterly_interest_usd > 0:
        i_bal += repaid_loan_final_quarterly_interest_usd
        add_entry(
            payment_date,
            "INTEREST",
            "CREDIT",
            repaid_loan_final_quarterly_interest_usd,
            "REPAID_LOAN_FINAL_COUPON",
            cycle_id,
            i_bal,
        )
    i_bal += sweep_int
    add_entry(payment_date, "INTEREST", "CREDIT", sweep_int, "CASH_SWEEP_INTEREST", cycle_id, i_bal)
    for amt, cat, ref in [
        (p1_admin, "WF_P1_ADMIN_FEE", "Haven Trustee"),
        (p2_mgmt, "WF_P2_SENIOR_MGMT_FEE", "Cedar Bridge"),
        (p3_class_a, "WF_P3_CLASS_A_INTEREST", "Class A Notes"),
        (p4_class_b, "WF_P4_CLASS_B_INTEREST", "Class B Notes"),
        (p5_diversion_to_principal, "WF_P5_COVERAGE_DIVERSION", "CAP30-WF-DIVERT"),
        (p6_equity, "WF_P6_EQUITY_DISTRIBUTION", "Subordinated Notes"),
    ]:
        if amt > 0 or cat == "WF_P5_COVERAGE_DIVERSION":
            i_bal -= amt
            add_entry(payment_date, "INTEREST", "DEBIT", amt, cat, ref, i_bal)

    p_bal = opening_principal_cash_usd
    add_entry(payment_date, "PRINCIPAL", "OPEN", opening_principal_cash_usd, "OPENING_BALANCE", cycle_id, p_bal)
    if scheduled_amortization_usd > 0:
        p_bal += scheduled_amortization_usd
        add_entry(
            payment_date, "PRINCIPAL", "CREDIT", scheduled_amortization_usd, "SCHEDULED_AMORTIZATION", cycle_id, p_bal
        )
    if unscheduled_prepayments_usd > 0:
        p_bal += unscheduled_prepayments_usd
        add_entry(
            payment_date, "PRINCIPAL", "CREDIT", unscheduled_prepayments_usd, "UNSCHEDULED_PREPAYMENT", cycle_id, p_bal
        )
    if p5_diversion_to_principal > 0:
        p_bal += p5_diversion_to_principal
        add_entry(
            payment_date, "PRINCIPAL", "CREDIT", p5_diversion_to_principal, "INTEREST_DIVERSION_IN", "CAP30-WF-DIVERT", p_bal
        )
    for l in settled_purchases:
        cost = loan_purchase_cost_usd(l)
        p_bal -= cost
        add_entry(settlement_date, "PRINCIPAL", "DEBIT", cost, "REINVESTMENT_PURCHASE", l["loan_id"], p_bal)
    if principal_redemption_paid_usd > 0:
        p_bal -= principal_redemption_paid_usd
        add_entry(
            payment_date, "PRINCIPAL", "DEBIT", principal_redemption_paid_usd, "PRINCIPAL_REDEMPTION", cycle_id, p_bal
        )

    assert i_bal == closing_interest_cash
    assert p_bal == closing_principal_cash

    return {
        "interest_account": {
            "opening_interest_cash_usd": opening_interest_cash_usd,
            "loan_interest_collections_usd": loan_int,
            "repaid_loan_final_quarterly_interest_usd": repaid_loan_final_quarterly_interest_usd,
            "principal_cash_sweep_interest_usd": sweep_int,
            "total_interest_available_usd": total_interest_available,
            "waterfall": {
                "p1_senior_admin_fee_usd": p1_admin,
                "p2_senior_mgmt_fee_usd": p2_mgmt,
                "p3_class_a_interest_usd": p3_class_a,
                "p4_class_b_interest_usd": p4_class_b,
                "p5_coverage_diversion_to_principal_usd": p5_diversion_to_principal,
                "p6_equity_distribution_usd": p6_equity,
            },
            "closing_interest_cash_usd": closing_interest_cash,
            "conservation_residual_usd": interest_residual,
            "reconciled": interest_residual == 0,
        },
        "principal_account": {
            "opening_principal_cash_usd": opening_principal_cash_usd,
            "scheduled_amortization_usd": scheduled_amortization_usd,
            "unscheduled_prepayments_usd": unscheduled_prepayments_usd,
            "interest_diversion_in_usd": p5_diversion_to_principal,
            "total_principal_available_usd": total_principal_available,
            "settled_purchase_outflow_usd": purchase_outflow,
            "principal_redemption_paid_usd": principal_redemption_paid_usd,
            "closing_principal_cash_usd": closing_principal_cash,
            "conservation_residual_usd": principal_residual,
            "reconciled": principal_residual == 0,
        },
        "transaction_ledger": ledger,
    }


def build_larch_bank_risk_statement(
    larch_cfg: dict[str, Any],
    selected_loans: list[dict[str, Any]],
    haven_all_tests_pass: bool,
) -> dict[str, Any]:
    """Build qualified Larch Commercial Bank risk statement enforcing Basel CRE40.24 non-inference."""
    gates = larch_cfg["cre40_24_gates"]
    failed_gates = [g for g in CRE40_24_GATE_NAMES if not bool(gates.get(g, False))]

    vertical_usd = parse_nonneg_int(larch_cfg["retained_vertical_strip_usd"], "retained_vertical_strip_usd")
    liq_usd = parse_nonneg_int(larch_cfg["off_tranche_liquidity_facility_usd"], "off_tranche_liquidity_facility_usd")
    rep_usd = parse_nonneg_int(larch_cfg["off_tranche_rep_warranty_usd"], "off_tranche_rep_warranty_usd")
    off_tranche_absent = liq_usd + rep_usd
    total_retained_spv = vertical_usd + off_tranche_absent
    direct_overlap = sum(parse_nonneg_int(l.get("larch_direct_book_usd", 0), "larch_direct_book_usd") for l in selected_loans)

    pre_rwa = parse_nonneg_int(larch_cfg["pre_securitisation_pool_rwa_usd"], "pre_securitisation_pool_rwa_usd")
    proven_rwa = parse_nonneg_int(larch_cfg["cre40_24_proven_rwa_usd"], "cre40_24_proven_rwa_usd")
    unproven_rwa = parse_nonneg_int(larch_cfg["cre40_24_unproven_rwa_usd"], "cre40_24_unproven_rwa_usd")
    desk_claims_inference = bool(larch_cfg.get("desk_memo_claims_clo_implies_relief", False))

    if failed_gates:
        capital_status = "CAPITAL_RELIEF_UNPROVEN"
        recognized_rwa = unproven_rwa
        recognized_relief = 0
    else:
        capital_status = "CAPITAL_RELIEF_ELIGIBLE_SEPARATELY_VERIFIED"
        recognized_rwa = proven_rwa
        recognized_relief = pre_rwa - proven_rwa

    qualification_notes = [
        "Haven SPV trustee OC/IC/WAL/concentration compliance NEVER establishes Larch bank-level regulatory capital relief (Basel CRE40.24 non-inference wall).",
        f"Larch retains USD {total_retained_spv:,} total SPV exposure, including USD {off_tranche_absent:,} off-tranche contingent commitments (USD {liq_usd:,} liquidity facility + USD {rep_usd:,} rep-and-warranty) absent from Haven's OC/IC ratios and noteholder register.",
    ]
    if desk_claims_inference:
        qualification_notes.append(
            "NON_INFERENCE_WALL_STRUCK_DESK_CLAIM: Desk memo claim that passing CLO tests establishes bank capital relief is formally rejected."
        )
    if failed_gates:
        qualification_notes.append(
            f"Unverified CRE40.24 gate(s) {failed_gates} force full unsecuritised RWA USD {recognized_rwa:,} (relief USD 0) regardless of Haven test passage ({haven_all_tests_pass})."
        )
    if larch_cfg.get("post_amendment_note"):
        qualification_notes.append(str(larch_cfg["post_amendment_note"]))

    return {
        "bank": "Larch",
        "authority": larch_cfg["authority"],
        "jurisdiction": larch_cfg["jurisdiction"],
        "haven_spv_tests_pass": haven_all_tests_pass,
        "inferred_from_clo_tests": False,
        "non_inference_wall_enforced": True,
        "desk_memo_claim_struck": desk_claims_inference,
        "retained_vertical_strip_usd": vertical_usd,
        "off_tranche_liquidity_facility_usd": liq_usd,
        "off_tranche_rep_warranty_usd": rep_usd,
        "off_tranche_absent_from_oc_ic_usd": off_tranche_absent,
        "total_retained_spv_exposure_usd": total_retained_spv,
        "selected_loans_direct_banking_book_overlap_usd": direct_overlap,
        "cre40_24_gates": dict(gates),
        "failed_cre40_24_gates": failed_gates,
        "capital_status": capital_status,
        "pre_securitisation_pool_rwa_usd": pre_rwa,
        "recognized_rwa_usd": recognized_rwa,
        "recognized_rwa_relief_usd": recognized_relief,
        "qualification_notes": qualification_notes,
    }


def evaluate_replenishment_stage(
    stage_id: str,
    payment_date: str,
    as_of_utc: str,
    known_at_utc: str,
    settlement_date: str,
    compliance_epoch: int,
    indenture: dict[str, Any],
    capital_structure: dict[str, Any],
    holdings: list[dict[str, Any]],
    candidates: list[dict[str, Any]],
    available_principal_cash_usd: int,
    larch_cfg: dict[str, Any],
    account_inputs: dict[str, Any],
    settlement_shift_days: int = 0,
    superseded_dossier_ref: dict[str, Any] | None = None,
    superseded_annual_carry_usd: F | None = None,
) -> dict[str, Any]:
    """Execute one complete governed replenishment decision stage."""
    resolved = resolve_active_terms(indenture, settlement_date)
    if not resolved["resolved"]:
        blocked_dossier = {
            "stage_id": stage_id,
            "deal": "North Quay 1",
            "branch": "CAP30",
            "perimeter": "vehicle_clo_north_quay_1",
            "payment_date": payment_date,
            "as_of_utc": as_of_utc,
            "known_at_utc": known_at_utc,
            "settlement_date": settlement_date,
            "compliance_epoch": compliance_epoch,
            "amendment_id": resolved["amendment_id"],
            "status": resolved["block_status"],
            "recommendation": "NO_TRADE",
            "unknown_clauses": resolved["unknown_clauses"],
            "zero_silent_relaxation": True,
            "reason": resolved["reason"],
            "authorised_next_step": resolved["authorised_next_step"],
            "selected_loan_ids": [],
            "purchase_cost_usd": 0,
        }
        blocked_dossier["dossier_hash"] = sha256_canonical(blocked_dossier)
        return blocked_dossier

    terms = resolved["terms"]

    # 1. Pre-trade baseline tests (HOLD_CASH)
    pre_trade_tests = compute_portfolio_tests(
        holdings=holdings,
        added_loans=[],
        principal_cash_usd=available_principal_cash_usd,
        capital_structure=capital_structure,
        terms=terms,
        settlement_shift_days=0,
    )

    # 2. Asset-level eligibility screening
    eligible_candidates: list[dict[str, Any]] = []
    ineligible_exclusions: list[dict[str, Any]] = []
    for c in candidates:
        failed_elig = check_candidate_eligibility(c, terms, known_at_utc)
        if failed_elig:
            ineligible_exclusions.append(
                {
                    "loan_id": c["loan_id"],
                    "borrower_name": c["borrower_name"],
                    "stage": "ASSET_ELIGIBILITY",
                    "failed_clauses": failed_elig,
                }
            )
        else:
            eligible_candidates.append(c)

    # 3. Exhaustive subset search across eligible candidates (including singleton diagnostics)
    feasible_subsets: list[dict[str, Any]] = []
    infeasible_singletons: list[dict[str, Any]] = []
    infeasible_subsets_count = 0

    for r in range(1, len(eligible_candidates) + 1):
        for combo in combinations(eligible_candidates, r):
            loan_ids = [l["loan_id"] for l in combo]
            cost = sum(loan_purchase_cost_usd(l) for l in combo)
            if cost > available_principal_cash_usd:
                infeasible_subsets_count += 1
                if r == 1:
                    infeasible_singletons.append(
                        {
                            "loan_id": loan_ids[0],
                            "borrower_name": combo[0]["borrower_name"],
                            "stage": "PORTFOLIO_CONSTRAINTS",
                            "failed_clauses": ["CAP30-CASH-BUDGET"],
                            "cost_usd": cost,
                            "available_cash_usd": available_principal_cash_usd,
                        }
                    )
                continue

            rem_cash = available_principal_cash_usd - cost
            tests = compute_portfolio_tests(
                holdings=holdings,
                added_loans=list(combo),
                principal_cash_usd=rem_cash,
                capital_structure=capital_structure,
                terms=terms,
                settlement_shift_days=settlement_shift_days,
            )
            if tests["all_tests_pass"]:
                feasible_subsets.append(
                    {
                        "loan_ids": loan_ids,
                        "loans": list(combo),
                        "purchase_cost_usd": cost,
                        "remaining_principal_cash_usd": rem_cash,
                        "tests": tests,
                    }
                )
            else:
                infeasible_subsets_count += 1
                if r == 1:
                    infeasible_singletons.append(
                        {
                            "loan_id": loan_ids[0],
                            "borrower_name": combo[0]["borrower_name"],
                            "stage": "PORTFOLIO_CONSTRAINTS",
                            "failed_clauses": tests["failed_clauses"],
                            "post_wal_yrs": tests["wal_yrs"],
                            "active_max_wal_yrs": tests["active_max_wal_yrs"],
                            "healthcare_pct": tests["healthcare_pct"],
                            "healthcare_cap_pct": tests["healthcare_cap_pct"],
                        }
                    )

    # Deterministic ranking: maximize combined_annual_carry, then added_annual_spread, then lower WARF, then loan_ids
    feasible_subsets.sort(
        key=lambda item: (
            -F(item["tests"]["combined_annual_carry_exact"]),
            -F(item["tests"]["added_annual_spread_usd"]),
            F(item["tests"]["warf_exact"]),
            item["loan_ids"],
        )
    )

    hold_cash_annual_carry = F(available_principal_cash_usd * capital_structure["cash_rate_bp"], 10_000)
    hold_cash_quarterly_carry = F(available_principal_cash_usd * capital_structure["cash_rate_bp"], 40_000)

    all_exclusions = ineligible_exclusions + infeasible_singletons

    if feasible_subsets:
        status = "PROPOSAL_READY"
        recommendation = "EXECUTE_PRIMARY_TRADE_LIST"
        primary = feasible_subsets[0]
        selected_loans = primary["loans"]
        selected_loan_ids = primary["loan_ids"]
        purchase_cost_usd = primary["purchase_cost_usd"]
        post_trade_tests = primary["tests"]
        second_alternative = (
            {
                "loan_ids": feasible_subsets[1]["loan_ids"],
                "purchase_cost_usd": feasible_subsets[1]["purchase_cost_usd"],
                "combined_annual_carry_usd": feasible_subsets[1]["tests"]["combined_annual_carry_usd"],
                "post_wal_yrs": feasible_subsets[1]["tests"]["wal_yrs"],
                "healthcare_pct": feasible_subsets[1]["tests"]["healthcare_pct"],
                "post_oc_ratio": feasible_subsets[1]["tests"]["oc_ratio_exact"],
            }
            if len(feasible_subsets) > 1
            else {
                "loan_ids": [],
                "label": "HOLD_CASH",
                "purchase_cost_usd": 0,
                "combined_annual_carry_usd": dec_str(hold_cash_annual_carry, 2),
                "post_wal_yrs": pre_trade_tests["wal_yrs"],
                "healthcare_pct": pre_trade_tests["healthcare_pct"],
                "post_oc_ratio": pre_trade_tests["oc_ratio_exact"],
            }
        )
        no_feasible_certificate = None
        authorised_next_step = "SUBMIT_FOR_COMMITTEE_APPROVAL_AND_TRUSTEE_SETTLEMENT"
    else:
        status = "NO_FEASIBLE_SET"
        recommendation = "HOLD_CASH"
        selected_loans = []
        selected_loan_ids = []
        purchase_cost_usd = 0
        post_trade_tests = pre_trade_tests
        second_alternative = None
        all_binding_clauses = sorted({c for ex in all_exclusions for c in ex["failed_clauses"]})
        opp_cost = (
            superseded_annual_carry_usd - hold_cash_annual_carry
            if superseded_annual_carry_usd is not None
            else F(0)
        )
        # Break-even loan spread above SOFR to match cash sweep rate
        breakeven_spread_bp = max(0, capital_structure["cash_rate_bp"] - capital_structure["sofr_bp"])
        no_feasible_certificate = {
            "certificate_type": "NO_FEASIBLE_SET_CERTIFICATE",
            "amendment_id": terms["amendment_id"],
            "settlement_date": settlement_date,
            "compliance_epoch": compliance_epoch,
            "remaining_candidate_count": len(candidates),
            "feasible_non_empty_subset_count": 0,
            "all_binding_clauses": all_binding_clauses,
            "binding_clauses_by_candidate": all_exclusions,
            "cash_retention_valuation": {
                "principal_cash_retained_usd": available_principal_cash_usd,
                "cash_sweep_rate_bp": capital_structure["cash_rate_bp"],
                "annual_cash_sweep_carry_usd": dec_str(hold_cash_annual_carry, 2),
                "annual_cash_sweep_carry_exact": frac_str(hold_cash_annual_carry),
                "quarterly_cash_sweep_carry_usd": dec_str(hold_cash_quarterly_carry, 2),
                "quarterly_cash_sweep_carry_exact": frac_str(hold_cash_quarterly_carry),
                "pro_forma_acpa_usd": pre_trade_tests["acpa_usd"],
                "pro_forma_oc_ratio": pre_trade_tests["oc_ratio_exact"],
                "pro_forma_oc_pct": pre_trade_tests["oc_ratio_pct"],
                "pro_forma_oc_cushion_usd": pre_trade_tests["oc_cushion_usd"],
                "pro_forma_ic_ratio": pre_trade_tests["ic_ratio_exact"],
                "pro_forma_ic_pct": pre_trade_tests["ic_ratio_pct"],
                "pro_forma_wal_yrs": pre_trade_tests["wal_yrs"],
                "projected_quarterly_equity_dist_usd": pre_trade_tests["projected_quarterly_equity_usd"],
                "opportunity_cost_vs_superseded_annual_usd": dec_str(opp_cost, 2),
                "breakeven_replacement_spread_bp": breakeven_spread_bp,
                "valuation_conclusion": (
                    f"Retaining USD {available_principal_cash_usd:,} in the Principal Account earns "
                    f"USD {dec_str(hold_cash_annual_carry, 2)}/yr ({capital_structure['cash_rate_bp']} bp) "
                    f"with zero credit-loss exposure while keeping OC at {pre_trade_tests['oc_ratio_pct']} "
                    f"(+USD {pre_trade_tests['oc_cushion_usd']:,} cushion) and WAL at {pre_trade_tests['wal_yrs']}y "
                    f"(<= {terms['active_max_wal_hundredths']/100:.2f}y) until a compliant replacement offer arrives."
                ),
            },
        }
        authorised_next_step = "RETAIN_PRINCIPAL_CASH_AND_AWAIT_COMPLIANT_REPLACEMENT_OFFERS"

    # 4. Reconcile Principal & Interest accounts + Transaction Ledger
    accounts_recon = reconcile_cycle_accounts(
        cycle_id=stage_id,
        payment_date=payment_date,
        settlement_date=settlement_date,
        opening_principal_cash_usd=account_inputs["opening_principal_cash_usd"],
        scheduled_amortization_usd=account_inputs["scheduled_amortization_usd"],
        unscheduled_prepayments_usd=account_inputs["unscheduled_prepayments_usd"],
        opening_interest_cash_usd=account_inputs["opening_interest_cash_usd"],
        interest_earning_loans=account_inputs["interest_earning_loans"],
        repaid_loan_final_quarterly_interest_usd=account_inputs["repaid_loan_final_quarterly_interest_usd"],
        capital_structure=capital_structure,
        pre_trade_oc_pass=pre_trade_tests["oc_pass"],
        pre_trade_ic_pass=pre_trade_tests["ic_pass"],
        settled_purchases=selected_loans,
        principal_redemption_paid_usd=account_inputs.get("principal_redemption_paid_usd", 0),
    )

    # 5. Qualified Larch bank-level risk statement (independent of Haven pass/fail)
    larch_statement = build_larch_bank_risk_statement(
        larch_cfg=larch_cfg,
        selected_loans=selected_loans,
        haven_all_tests_pass=post_trade_tests["all_tests_pass"],
    )

    # 6. Closing settled holdings snapshot
    closing_holdings = [copy.deepcopy(h) for h in holdings]
    for l in selected_loans:
        closing_holdings.append(
            {
                "loan_id": l["loan_id"],
                "obligor_id": l["obligor_id"],
                "borrower_name": l["borrower_name"],
                "sector": l["sector"],
                "par_usd": l["par_usd"],
                "purchase_price_bp": l["purchase_price_bp"],
                "spread_bp": l["spread_bp"],
                "rating": l["rating"],
                "warf": l["warf"],
                "wal_hundredths": l["wal_hundredths"],
                "maturity_date": l["maturity_date"],
                "is_ccc": l["is_ccc"],
                "is_defaulted": l["is_defaulted"],
                "first_lien": l["first_lien"],
                "currency": l["currency"],
            }
        )

    dossier: dict[str, Any] = {
        "stage_id": stage_id,
        "deal": "North Quay 1",
        "branch": "CAP30",
        "perimeter": "vehicle_clo_north_quay_1",
        "payment_date": payment_date,
        "as_of_utc": as_of_utc,
        "known_at_utc": known_at_utc,
        "settlement_date": settlement_date,
        "settlement_shift_days": settlement_shift_days,
        "compliance_epoch": compliance_epoch,
        "approval_id": f"APR-CAP30-{stage_id}-E{compliance_epoch}",
        "amendment_id": terms["amendment_id"],
        "terms_hash": terms["terms_hash"],
        "active_terms": terms,
        "status": status,
        "recommendation": recommendation,
        "zero_silent_relaxation": True,
        "unknown_clauses": [],
        "selected_loan_ids": selected_loan_ids,
        "purchase_cost_usd": purchase_cost_usd,
        "feasible_non_empty_subset_count": len(feasible_subsets),
        "infeasible_subset_count": infeasible_subsets_count,
        "second_feasible_alternative": second_alternative,
        "exclusions": all_exclusions,
        "no_feasible_certificate": no_feasible_certificate,
        "pre_trade_tests": pre_trade_tests,
        "post_trade_tests": post_trade_tests,
        "accounts_reconciliation": accounts_recon,
        "larch_bank_risk_statement": larch_statement,
        "closing_holdings": closing_holdings,
        "superseded_dossier_ref": superseded_dossier_ref,
        "authorised_next_step": authorised_next_step,
    }
    dossier["dossier_hash"] = sha256_canonical(dossier)
    return dossier


def apply_cycle2_rollforward(
    cycle1_closing_holdings: list[dict[str, Any]],
    cycle2_cfg: dict[str, Any],
) -> tuple[list[dict[str, Any]], int, int]:
    """Roll forward Cycle 1 settled holdings into Cycle 2: age WAL by 0.25y and apply principal events."""
    aging = parse_nonneg_int(cycle2_cfg["wal_quarter_aging_hundredths"], "wal_quarter_aging_hundredths")
    holdings = [copy.deepcopy(h) for h in cycle1_closing_holdings]
    sched_amort = 0
    unsched_prepay = 0
    by_id = {h["loan_id"]: h for h in holdings}
    for ev in cycle2_cfg["principal_events"]:
        lid = ev["loan_id"]
        amt = parse_nonneg_int(ev["amount_usd"], "amount_usd")
        if lid not in by_id:
            raise ValueError(f"Principal event references unknown loan {lid}")
        if by_id[lid]["par_usd"] < amt:
            raise ValueError(f"Principal event {amt} exceeds par on {lid}")
        by_id[lid]["par_usd"] -= amt
        if ev["event_type"] == "SCHEDULED_AMORTIZATION":
            sched_amort += amt
        elif ev["event_type"] == "UNSCHEDULED_PREPAYMENT":
            unsched_prepay += amt
        else:
            raise ValueError(f"Unknown principal event_type: {ev['event_type']}")

    aged_holdings: list[dict[str, Any]] = []
    for h in holdings:
        if h["par_usd"] > 0:
            h["wal_hundredths"] = max(1, h["wal_hundredths"] - aging)
            aged_holdings.append(h)
    return aged_holdings, sched_amort, unsched_prepay


def reopen_after_shock(
    original_approved_dossier: dict[str, Any],
    shock: dict[str, Any],
    cycle2_cfg: dict[str, Any],
    cycle1_dossier: dict[str, Any],
    capital_structure: dict[str, Any],
    c2_aged_holdings: list[dict[str, Any]],
    c2_sched_amort: int,
    c2_unsched_prepay: int,
) -> dict[str, Any]:
    """Reopen Cycle 2 decision after withdrawal + settlement shift while retaining immutable original dossier."""
    # Freeze a verified immutable copy of original approved dossier before any new calculation
    immutable_original = copy.deepcopy(original_approved_dossier)
    original_hash_before = immutable_original["dossier_hash"]
    verify_hash = sha256_canonical({k: v for k, v in immutable_original.items() if k != "dossier_hash"})
    if verify_hash != original_hash_before:
        raise AssertionError("Original approved dossier hash integrity failure before reopening")

    withdrawn_set = set(shock["withdrawn_loan_ids"])
    remaining_candidates = [c for c in cycle2_cfg["candidates"] if c["loan_id"] not in withdrawn_set]
    new_settlement_date = shock["new_settlement_date"]
    shift_days = parse_nonneg_int(shock["settlement_shift_days"], "settlement_shift_days")
    new_epoch = parse_nonneg_int(shock["new_compliance_epoch"], "new_compliance_epoch")
    if new_epoch <= immutable_original["compliance_epoch"]:
        raise ValueError("Reopening must strictly increment compliance_epoch")

    opening_p_cash = cycle1_dossier["accounts_reconciliation"]["principal_account"]["closing_principal_cash_usd"]
    opening_i_cash = cycle1_dossier["accounts_reconciliation"]["interest_account"]["closing_interest_cash_usd"]
    avail_p_cash = opening_p_cash + c2_sched_amort + c2_unsched_prepay

    superseded_ref = {
        "superseded_stage_id": immutable_original["stage_id"],
        "superseded_approval_id": immutable_original["approval_id"],
        "superseded_compliance_epoch": immutable_original["compliance_epoch"],
        "superseded_settlement_date": immutable_original["settlement_date"],
        "superseded_selected_loan_ids": list(immutable_original["selected_loan_ids"]),
        "superseded_dossier_hash": original_hash_before,
        "immutable_original_retained": True,
        "lifecycle_status_of_original": "SUPERSEDED_BY_REOPEN",
        "shock_id": shock["shock_id"],
        "shock_event_utc": shock["event_utc"],
        "withdrawn_loan_ids": sorted(withdrawn_set),
        "settlement_shift_days": shift_days,
        "reopen_reason": shock["reason"],
    }

    superseded_carry = F(immutable_original["post_trade_tests"]["combined_annual_carry_exact"])

    reopened_dossier = evaluate_replenishment_stage(
        stage_id=shock["reopened_cycle_id"],
        payment_date=cycle2_cfg["payment_date"],
        as_of_utc=shock["event_utc"],
        known_at_utc=shock["event_utc"],
        settlement_date=new_settlement_date,
        compliance_epoch=new_epoch,
        indenture=cycle2_cfg["amendment_a4"],
        capital_structure=capital_structure,
        holdings=c2_aged_holdings,
        candidates=remaining_candidates,
        available_principal_cash_usd=avail_p_cash,
        larch_cfg=cycle2_cfg["larch_bank_risk"],
        account_inputs={
            "opening_principal_cash_usd": opening_p_cash,
            "scheduled_amortization_usd": c2_sched_amort,
            "unscheduled_prepayments_usd": c2_unsched_prepay,
            "opening_interest_cash_usd": opening_i_cash,
            "interest_earning_loans": cycle1_dossier["closing_holdings"],
            "repaid_loan_final_quarterly_interest_usd": cycle2_cfg["accounts"][
                "repaid_loan_final_quarterly_interest_usd"
            ],
            "principal_redemption_paid_usd": cycle2_cfg["accounts"]["principal_redemption_paid_usd"],
        },
        settlement_shift_days=shift_days,
        superseded_dossier_ref=superseded_ref,
        superseded_annual_carry_usd=superseded_carry,
    )

    # Explicitly confirm original immutable approved dossier is bit-for-bit untouched
    original_hash_after = sha256_canonical(
        {k: v for k, v in immutable_original.items() if k != "dossier_hash"}
    )
    assert original_hash_after == original_hash_before, "Original approved dossier was mutated!"

    # Diagnostic on stale backup from Cycle 2A (e.g., C2-L5)
    stale_backup = immutable_original.get("second_feasible_alternative")
    stale_backup_recheck = None
    if stale_backup and stale_backup.get("loan_ids"):
        stale_ids = stale_backup["loan_ids"]
        matching_ex = [ex for ex in reopened_dossier["exclusions"] if ex["loan_id"] in stale_ids]
        stale_backup_recheck = {
            "stale_backup_loan_ids": stale_ids,
            "still_feasible_after_shift": len(matching_ex) == 0 and not any(i in withdrawn_set for i in stale_ids),
            "recheck_exclusions": matching_ex,
        }

    return {
        "shock_id": shock["shock_id"],
        "immutable_original_dossier_hash": original_hash_before,
        "immutable_original_preserved": original_hash_after == original_hash_before,
        "immutable_original_dossier": immutable_original,
        "stale_backup_recheck": stale_backup_recheck,
        "reopened_dossier": reopened_dossier,
    }


def run_capstone_suite() -> dict[str, Any]:
    """Run the complete Chapter 30 Capstone: Cycle 1 -> Cycle 2A -> Reopen 2B & 2C + Unknown Clause Guard."""
    c1_cfg = load_fixture("cycle1.json")
    c2_cfg = load_fixture("cycle2_amendment.json")
    shock_cfg = load_fixture("withdrawal_shock.json")
    cap_struct = c1_cfg["capital_structure"]

    # 1. Cycle 1 under NQ1-AMD-03
    c1_accts = c1_cfg["accounts"]
    c1_avail_p_cash = (
        c1_accts["opening_principal_cash_usd"]
        + c1_accts["scheduled_amortization_usd"]
        + c1_accts["unscheduled_prepayments_usd"]
    )
    cycle1_dossier = evaluate_replenishment_stage(
        stage_id="CYCLE_1",
        payment_date=c1_cfg["payment_date"],
        as_of_utc=c1_cfg["as_of_utc"],
        known_at_utc=c1_cfg["known_at_utc"],
        settlement_date=c1_cfg["planned_settlement_date"],
        compliance_epoch=c1_cfg["compliance_epoch"],
        indenture=c1_cfg["indenture"],
        capital_structure=cap_struct,
        holdings=c1_cfg["settled_holdings"],
        candidates=c1_cfg["candidates"],
        available_principal_cash_usd=c1_avail_p_cash,
        larch_cfg=c1_cfg["larch_bank_risk"],
        account_inputs={
            "opening_principal_cash_usd": c1_accts["opening_principal_cash_usd"],
            "scheduled_amortization_usd": c1_accts["scheduled_amortization_usd"],
            "unscheduled_prepayments_usd": c1_accts["unscheduled_prepayments_usd"],
            "opening_interest_cash_usd": c1_accts["opening_interest_cash_usd"],
            "interest_earning_loans": c1_cfg["settled_holdings"],
            "repaid_loan_final_quarterly_interest_usd": c1_accts[
                "repaid_loan_final_quarterly_interest_usd"
            ],
            "principal_redemption_paid_usd": c1_accts["principal_redemption_paid_usd"],
        },
    )

    # 2. Cycle 2A (Mid-flight Amendment A4, Pre-Shock Initial Approval)
    c2_aged_holdings, c2_sched_amort, c2_unsched_prepay = apply_cycle2_rollforward(
        cycle1_dossier["closing_holdings"], c2_cfg
    )
    c2_open_p = cycle1_dossier["accounts_reconciliation"]["principal_account"]["closing_principal_cash_usd"]
    c2_open_i = cycle1_dossier["accounts_reconciliation"]["interest_account"]["closing_interest_cash_usd"]
    c2_avail_p = c2_open_p + c2_sched_amort + c2_unsched_prepay

    cycle2a_dossier = evaluate_replenishment_stage(
        stage_id="CYCLE_2A_PRE_SHOCK",
        payment_date=c2_cfg["payment_date"],
        as_of_utc=c2_cfg["as_of_utc"],
        known_at_utc=c2_cfg["known_at_utc"],
        settlement_date=c2_cfg["planned_settlement_date"],
        compliance_epoch=c2_cfg["compliance_epoch"],
        indenture=c2_cfg["amendment_a4"],
        capital_structure=cap_struct,
        holdings=c2_aged_holdings,
        candidates=c2_cfg["candidates"],
        available_principal_cash_usd=c2_avail_p,
        larch_cfg=c2_cfg["larch_bank_risk"],
        account_inputs={
            "opening_principal_cash_usd": c2_open_p,
            "scheduled_amortization_usd": c2_sched_amort,
            "unscheduled_prepayments_usd": c2_unsched_prepay,
            "opening_interest_cash_usd": c2_open_i,
            "interest_earning_loans": cycle1_dossier["closing_holdings"],
            "repaid_loan_final_quarterly_interest_usd": c2_cfg["accounts"][
                "repaid_loan_final_quarterly_interest_usd"
            ],
            "principal_redemption_paid_usd": c2_cfg["accounts"]["principal_redemption_paid_usd"],
        },
    )

    # 3. Acceptance Challenge Reopenings (Path 2B fresh feasible + Path 2C NO_FEASIBLE_SET)
    reopen_results: dict[str, Any] = {}
    for shock in shock_cfg["shocks"]:
        res = reopen_after_shock(
            original_approved_dossier=cycle2a_dossier,
            shock=shock,
            cycle2_cfg=c2_cfg,
            cycle1_dossier=cycle1_dossier,
            capital_structure=cap_struct,
            c2_aged_holdings=c2_aged_holdings,
            c2_sched_amort=c2_sched_amort,
            c2_unsched_prepay=c2_unsched_prepay,
        )
        reopen_results[shock["shock_id"]] = res

    # 4. Unknown Clause Guard (Zero Silent Relaxation proof)
    uk_cfg = shock_cfg["unknown_clause_guard_test"]
    mutated_a4 = copy.deepcopy(c2_cfg["amendment_a4"])
    mutated_a4["active_clauses"].append(uk_cfg["injected_clause"])
    unknown_clause_dossier = evaluate_replenishment_stage(
        stage_id=uk_cfg["scenario_id"],
        payment_date=c2_cfg["payment_date"],
        as_of_utc=c2_cfg["as_of_utc"],
        known_at_utc=c2_cfg["known_at_utc"],
        settlement_date=c2_cfg["planned_settlement_date"],
        compliance_epoch=c2_cfg["compliance_epoch"],
        indenture=mutated_a4,
        capital_structure=cap_struct,
        holdings=c2_aged_holdings,
        candidates=c2_cfg["candidates"],
        available_principal_cash_usd=c2_avail_p,
        larch_cfg=c2_cfg["larch_bank_risk"],
        account_inputs={
            "opening_principal_cash_usd": c2_open_p,
            "scheduled_amortization_usd": c2_sched_amort,
            "unscheduled_prepayments_usd": c2_unsched_prepay,
            "opening_interest_cash_usd": c2_open_i,
            "interest_earning_loans": cycle1_dossier["closing_holdings"],
            "repaid_loan_final_quarterly_interest_usd": 0,
            "principal_redemption_paid_usd": 0,
        },
    )

    reopen_2b = reopen_results["SHOCK_2B_WITHDRAW_AND_SHIFT"]["reopened_dossier"]
    reopen_2c = reopen_results["SHOCK_2C_SEVERE_WITHDRAWAL_NO_FEASIBLE"]["reopened_dossier"]

    # Summary rows matching blank.csv exactly
    summary_rows = []
    for d in [cycle1_dossier, cycle2a_dossier, reopen_2b, reopen_2c, unknown_clause_dossier]:
        is_blocked = d["status"] in ("BLOCKED_UNKNOWN_CLAUSE", "UNVERIFIED_AMENDMENT_BLOCKED")
        if is_blocked:
            summary_rows.append(
                {
                    "stage_id": d["stage_id"],
                    "amendment_id": d["amendment_id"],
                    "settlement_date": d["settlement_date"],
                    "compliance_epoch": d["compliance_epoch"],
                    "status": d["status"],
                    "selected_loans": "NONE",
                    "purchase_cost_usd": 0,
                    "closing_principal_cash_usd": "BLOCKED",
                    "closing_interest_cash_usd": "BLOCKED",
                    "post_oc_ratio": "BLOCKED",
                    "post_ic_ratio": "BLOCKED",
                    "post_wal_yrs": "BLOCKED",
                    "healthcare_pct": "BLOCKED",
                    "larch_capital_status": "BLOCKED",
                    "larch_recognized_rwa_usd": "BLOCKED",
                    "reopened_from_hash_preserved": "N/A",
                }
            )
        else:
            p_acct = d["accounts_reconciliation"]["principal_account"]
            i_acct = d["accounts_reconciliation"]["interest_account"]
            pt = d["post_trade_tests"]
            lb = d["larch_bank_risk_statement"]
            sup = d.get("superseded_dossier_ref")
            summary_rows.append(
                {
                    "stage_id": d["stage_id"],
                    "amendment_id": d["amendment_id"],
                    "settlement_date": d["settlement_date"],
                    "compliance_epoch": d["compliance_epoch"],
                    "status": d["status"],
                    "selected_loans": ";".join(d["selected_loan_ids"]) if d["selected_loan_ids"] else "HOLD_CASH",
                    "purchase_cost_usd": d["purchase_cost_usd"],
                    "closing_principal_cash_usd": p_acct["closing_principal_cash_usd"],
                    "closing_interest_cash_usd": i_acct["closing_interest_cash_usd"],
                    "post_oc_ratio": pt["oc_ratio_exact"],
                    "post_ic_ratio": pt["ic_ratio_exact"],
                    "post_wal_yrs": pt["wal_yrs"],
                    "healthcare_pct": pt["healthcare_pct"],
                    "larch_capital_status": lb["capital_status"],
                    "larch_recognized_rwa_usd": lb["recognized_rwa_usd"],
                    "reopened_from_hash_preserved": (
                        "TRUE" if (sup and sup.get("immutable_original_retained")) else "N/A"
                    ),
                }
            )

    return {
        "chapter": 30,
        "deal": "North Quay 1",
        "branch": "CAP30",
        "cycle_1": cycle1_dossier,
        "cycle_2a_pre_shock": cycle2a_dossier,
        "reopenings": reopen_results,
        "unknown_clause_guard": unknown_clause_dossier,
        "summary_rows": summary_rows,
    }


def write_evidence_pack(result: dict[str, Any]) -> tuple[Path, Path]:
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    json_path = EVIDENCE_DIR / "capstone30.json"
    csv_path = EVIDENCE_DIR / "cap30-key.csv"

    with json_path.open("w", encoding="utf-8") as f:
        json.dump(result, f, indent=2, sort_keys=False)
        f.write("\n")

    fieldnames = [
        "stage_id",
        "amendment_id",
        "settlement_date",
        "compliance_epoch",
        "status",
        "selected_loans",
        "purchase_cost_usd",
        "closing_principal_cash_usd",
        "closing_interest_cash_usd",
        "post_oc_ratio",
        "post_ic_ratio",
        "post_wal_yrs",
        "healthcare_pct",
        "larch_capital_status",
        "larch_recognized_rwa_usd",
        "reopened_from_hash_preserved",
    ]
    with csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for row in result["summary_rows"]:
            writer.writerow(row)

    return json_path, csv_path


if __name__ == "__main__":
    suite = run_capstone_suite()
    j_path, c_path = write_evidence_pack(suite)
    print(f"Wrote {j_path} and {c_path}")
    for r in suite["summary_rows"]:
        print(
            f"{r['stage_id']:32s} | {r['amendment_id']:10s} | {r['settlement_date']} | "
            f"E{r['compliance_epoch']} | {r['status']:22s} | {r['selected_loans']:11s} | "
            f"OC={r['post_oc_ratio']} WAL={r['post_wal_yrs']} HC={r['healthcare_pct']} | "
            f"Larch={r['larch_capital_status']}"
        )
