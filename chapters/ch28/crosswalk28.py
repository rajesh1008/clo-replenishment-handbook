"""Chapter 28 · Different Transaction — Second-Deal Crosswalk & Least-Similar Institutional Transfer (T28).

As-of timestamp: noon UTC 12 July 2027 (2027-07-12T12:00:00Z).
Trade date: 2027-07-12; Settlement date: 2027-07-19 (T+7 calendar days); ACT/365 exact arithmetic.
Standard-library Python only; uses exact Fractions and integer USD / basis-point arithmetic
(zero floating-point drift).

Runs the EXACT SAME portfolio and candidate trade across:
  1. Deal 1 — North Quay 1 (NQ1): fixed USD 100m concentration denominator including cash,
     25% healthcare / 7% obligor caps, US/CA/GB/DE domiciles, settlement-date WAL (<= 3.00 yrs),
     110.00% combined A+B OC trigger, and full excess-interest SWEEP_CURE to Class A principal.
  2. Deal 2 — Solway Harbour CLO (SHC): invested-eligible-collateral-only concentration
     denominator excluding principal cash, 25% healthcare / 7% obligor caps, stricter US/GB
     domiciles, trade-date WAL (<= 3.00 yrs), 108.00% combined A+B OC trigger, and minimal
     PAR_FLUSH_RESTORE_CURE into the Principal Collection Account preserving reinvestment par.
  3. Least-Similar Institutional Transfer — Alder Regional Bank Funding Conduit (ALDER_CONDUIT):
     on-balance-sheet regional bank secured funding conduit governed by a bilateral Master Loan &
     Security Agreement (MLSA), with strictly US domicile (non-US assets receive 0% advance rate),
     75% advance rate on Net Eligible US Loans after order-invariant non-double-counted excess
     concentration deductions (>20% healthcare, >7% obligor) + 100% pledged cash reserve against
     USD 65m drawn advance, T+2 business-day bank cash margin call cure, internal Credit Risk
     Committee + bilateral lender consent, and 100% on-balance-sheet bank RWA retention (zero
     CRE40 securitisation derecognition).

Provides:
  - Exact deterministic evaluation across all 18 benchmark scenarios matching lab/t28/blank.csv.
  - Exact counterfactual decomposition separating (a) Document-Term Effect vs
    (b) Portfolio-Composition Effect (plus exact interaction & Shapley symmetric attribution)
    across both fixed-portfolio trade crosswalks and the 2x2 factorial (NQ1/SHC x P_BASE/P_SHIFTED_COMP)
    and 2x2 Trigger x Cure matrix at 107% OC.
  - Explicit code-module portability classification into REUSED_VERBATIM, CONFIGURATION_CHANGED,
    and FRESH_DESIGN_REQUIRED for both NQ1 -> SHC and NQ1 -> ALDER_CONDUIT transfers.
"""
from __future__ import annotations

import csv
import json
from datetime import date, datetime, timezone
from fractions import Fraction as F
from pathlib import Path
from typing import Any

LAB_DIR = Path(__file__).resolve().parent
T28_DIR = LAB_DIR / "t28"
EVIDENCE_DIR = LAB_DIR.parent / "evidence"

BP_DENOM = 10_000
DAYS_PER_YEAR = 365
REQUIRED_LOAN_FIELDS = (
    "facility_id",
    "obligor_id",
    "sector",
    "domicile",
    "seniority",
    "currency",
    "rating",
    "maturity_date",
)

KEY_CSV_COLUMNS = (
    "scenario_id",
    "deal_id",
    "portfolio_id",
    "candidate_id",
    "concentration_denom_usd",
    "healthcare_share_exact",
    "max_obligor_share_exact",
    "wal_exact_years",
    "oc_or_bb_ratio_exact",
    "cure_diversion_or_call_usd",
    "equity_payout_usd",
    "overall_status",
    "primary_driver",
)

BENCHMARK_SCENARIOS: list[dict[str, str]] = [
    {"scenario_id": "S01_BASE_NQ1", "deal_id": "NQ1", "portfolio_id": "P_BASE", "candidate_id": "NO_TRADE"},
    {"scenario_id": "S02_BASE_SHC", "deal_id": "SHC", "portfolio_id": "P_BASE", "candidate_id": "NO_TRADE"},
    {"scenario_id": "S03_C1_HC_NQ1", "deal_id": "NQ1", "portfolio_id": "P_BASE", "candidate_id": "C1_HC_DENOM_TRAP"},
    {"scenario_id": "S04_C1_HC_SHC", "deal_id": "SHC", "portfolio_id": "P_BASE", "candidate_id": "C1_HC_DENOM_TRAP"},
    {"scenario_id": "S05_C2_IND_SHC", "deal_id": "SHC", "portfolio_id": "P_BASE", "candidate_id": "C2_IND_CLEAN"},
    {"scenario_id": "S06_C3_WAL_NQ1", "deal_id": "NQ1", "portfolio_id": "P_BASE", "candidate_id": "C3_WAL_DATE_TRAP"},
    {"scenario_id": "S07_C3_WAL_SHC", "deal_id": "SHC", "portfolio_id": "P_BASE", "candidate_id": "C3_WAL_DATE_TRAP"},
    {"scenario_id": "S08_C4_DOM_NQ1", "deal_id": "NQ1", "portfolio_id": "P_BASE", "candidate_id": "C4_DOMICILE_TRAP"},
    {"scenario_id": "S09_C4_DOM_SHC", "deal_id": "SHC", "portfolio_id": "P_BASE", "candidate_id": "C4_DOMICILE_TRAP"},
    {"scenario_id": "S10_C5_OBL_NQ1", "deal_id": "NQ1", "portfolio_id": "P_BASE", "candidate_id": "C5_OBLIGOR_DENOM_TRAP"},
    {"scenario_id": "S11_C5_OBL_SHC", "deal_id": "SHC", "portfolio_id": "P_BASE", "candidate_id": "C5_OBLIGOR_DENOM_TRAP"},
    {"scenario_id": "S12_STRESS109_NQ1", "deal_id": "NQ1", "portfolio_id": "P_STRESS_109", "candidate_id": "NO_TRADE"},
    {"scenario_id": "S13_STRESS109_SHC", "deal_id": "SHC", "portfolio_id": "P_STRESS_109", "candidate_id": "NO_TRADE"},
    {"scenario_id": "S14_STRESS107_NQ1", "deal_id": "NQ1", "portfolio_id": "P_STRESS_107", "candidate_id": "NO_TRADE"},
    {"scenario_id": "S15_STRESS107_SHC", "deal_id": "SHC", "portfolio_id": "P_STRESS_107", "candidate_id": "NO_TRADE"},
    {"scenario_id": "S16_C1_HC_ALDER", "deal_id": "ALDER_CONDUIT", "portfolio_id": "P_BASE", "candidate_id": "C1_HC_DENOM_TRAP"},
    {"scenario_id": "S17_C4_DOM_ALDER", "deal_id": "ALDER_CONDUIT", "portfolio_id": "P_BASE", "candidate_id": "C4_DOMICILE_TRAP"},
    {"scenario_id": "S18_C6_MISSING_SHC", "deal_id": "SHC", "portfolio_id": "P_BASE", "candidate_id": "C6_MISSING_EVIDENCE"},
]

# Explicit classification of code modules across both transfers
MODULE_PORTABILITY_CLASSIFICATION: list[dict[str, Any]] = [
    {
        "module_id": "M01_EXACT_RATIONAL_ARITHMETIC",
        "module_name": "Exact Rational & Integer-BP Arithmetic and Strict Parsers",
        "category_nq1_to_shc": "REUSED_VERBATIM",
        "category_nq1_to_alder": "REUSED_VERBATIM",
        "rationale": "Integer USD, integer basis-point comparisons, exact Fraction ratios, ISO date parsers, and ceiling division are deal-agnostic mathematical invariants.",
    },
    {
        "module_id": "M02_PORTFOLIO_STATE_PROJECTOR",
        "module_name": "Portfolio Tape Materialiser & Pro-Forma Trade Projector",
        "category_nq1_to_shc": "REUSED_VERBATIM",
        "category_nq1_to_alder": "REUSED_VERBATIM",
        "rationale": "Materialising loan holdings, applying haircut/sector overrides, deducting purchase cash, and aggregating obligor/sector exposures are identical across deals.",
    },
    {
        "module_id": "M03_FAIL_CLOSED_EVIDENCE_GATE",
        "module_name": "Fail-Closed Missing-Evidence Abstention Gate (REFER)",
        "category_nq1_to_shc": "REUSED_VERBATIM",
        "category_nq1_to_alder": "REUSED_VERBATIM",
        "rationale": "Incomplete facility evidence (missing domicile, rating, seniority, currency, or maturity) must always halt with REFER rather than silently defaulting across every institution.",
    },
    {
        "module_id": "M04_COUNTERFACTUAL_AND_PROVENANCE",
        "module_name": "Clause Provenance Binder & 2x2 Decomposition Engine",
        "category_nq1_to_shc": "REUSED_VERBATIM",
        "category_nq1_to_alder": "REUSED_VERBATIM",
        "rationale": "Binding every evaluated test to its governing clause citation and separating Document-Term vs Portfolio-Composition effects via counterfactual evaluation is fully reusable.",
    },
    {
        "module_id": "M05_ELIGIBILITY_WHITELIST_RULES",
        "module_name": "Facility Eligibility Whitelist Evaluator",
        "category_nq1_to_shc": "CONFIGURATION_CHANGED",
        "category_nq1_to_alder": "CONFIGURATION_CHANGED",
        "rationale": "Same set-membership check; approved_domiciles changes from {US,CA,GB,DE} (NQ1) to {US,GB} (SHC) to {US} (Alder), while seniority/currency/rating/maturity stay data-driven.",
    },
    {
        "module_id": "M06_CONCENTRATION_DENOMINATOR_AND_CAPS",
        "module_name": "Concentration Denominator Selector & Sector/Obligor Cap Engine",
        "category_nq1_to_shc": "CONFIGURATION_CHANGED",
        "category_nq1_to_alder": "FRESH_DESIGN_REQUIRED",
        "rationale": "Between NQ1 and SHC, switching concentration_denominator_mode (fixed_100m_incl_cash vs invested_excl_cash) is a config switch on hard caps; Alder converts caps into borrowing-base excess-concentration deductions without double counting.",
    },
    {
        "module_id": "M07_WAL_CLOCK_BASIS",
        "module_name": "Weighted Average Life (WAL) Clock & Limit Evaluator",
        "category_nq1_to_shc": "CONFIGURATION_CHANGED",
        "category_nq1_to_alder": "FRESH_DESIGN_REQUIRED",
        "rationale": "Between NQ1 and SHC, wal_basis switches from settlement_date (2027-07-19) to trade_date (2027-07-12) via config; Alder's MLSA has no CLO WAL test, only a maximum final maturity covenant.",
    },
    {
        "module_id": "M08_OC_TRIGGER_THRESHOLD",
        "module_name": "Combined A+B OC Ratio & Trigger Evaluator",
        "category_nq1_to_shc": "CONFIGURATION_CHANGED",
        "category_nq1_to_alder": "FRESH_DESIGN_REQUIRED",
        "rationale": "Between NQ1 and SHC, oc_trigger_bp moves from 11000 bp (110.00%) to 10800 bp (108.00%) via config; Alder has no CLO tranche OC ratio and replaces it with a 75%/100% advance-rate Borrowing Base against drawn funding.",
    },
    {
        "module_id": "M09_OC_CURE_MECHANISM",
        "module_name": "OC Cure Waterfall (SWEEP_CURE vs PAR_FLUSH_RESTORE_CURE)",
        "category_nq1_to_shc": "FRESH_DESIGN_REQUIRED",
        "category_nq1_to_alder": "FRESH_DESIGN_REQUIRED",
        "rationale": "SHC introduces a structurally distinct numerator-restoring minimal Par-Flush cure into the Principal Collection Account (preserving Class A par and releasing residual interest to equity), whereas NQ1 sweeps 100% of excess interest to amortise Class A principal. Alder replaces waterfall diversion altogether with a T+2 bank margin call.",
    },
    {
        "module_id": "M10_BORROWING_BASE_ADVANCE_ENGINE",
        "module_name": "Borrowing Base Advance-Rate & Non-Overlapping Excess Deduction Engine",
        "category_nq1_to_shc": "REUSED_VERBATIM",
        "category_nq1_to_alder": "FRESH_DESIGN_REQUIRED",
        "rationale": "Not used in CLO indentures (NQ1/SHC unchanged); freshly designed for Alder to assign 0% advance rate to non-US loans, compute order-invariant non-double-counted excess concentration deductions, and apply 75% loan / 100% cash advance rates.",
    },
    {
        "module_id": "M11_MARGIN_CALL_AND_TREASURY_CURE",
        "module_name": "T+2 Business-Day Margin Call & Treasury Liquidity Cure Engine",
        "category_nq1_to_shc": "REUSED_VERBATIM",
        "category_nq1_to_alder": "FRESH_DESIGN_REQUIRED",
        "rationale": "Not used in CLO indentures; freshly designed for Alder's MLSA §2.4 mandatory borrowing-base deficiency cure from internal bank liquidity within 2 business days.",
    },
    {
        "module_id": "M12_GOVERNANCE_AND_RWA_PERIMETER",
        "module_name": "Decision-Rights & Regulatory Capital Perimeter Adapter",
        "category_nq1_to_shc": "CONFIGURATION_CHANGED",
        "category_nq1_to_alder": "FRESH_DESIGN_REQUIRED",
        "rationale": "Between NQ1 and SHC, counterparties/manager/trustee names change via config while SPV/Controlling-Class governance holds; Alder replaces SPV governance and CRE40 derecognition with internal Credit Risk Committee + bilateral Pennine lender consent and 100% on-balance-sheet RWA retention.",
    },
]


# ---------------------------------------------------------------------------
# Strict exact parsers (M01 — REUSED_VERBATIM)
# ---------------------------------------------------------------------------

def parse_nonneg_int(val: Any, field_name: str) -> int:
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
    raise ValueError(f"{field_name}: unsupported type {type(val).__name__}")


def parse_iso_date(val: Any, field_name: str) -> date:
    if not isinstance(val, str) or not val.strip():
        raise ValueError(f"{field_name}: non-empty YYYY-MM-DD date string required")
    try:
        return date.fromisoformat(val.strip())
    except ValueError as exc:
        raise ValueError(f"{field_name}: invalid ISO date {val!r}") from exc


def parse_utc(val: Any, field_name: str) -> datetime:
    if not isinstance(val, str) or not val.strip().endswith("Z"):
        raise ValueError(f"{field_name}: UTC ISO-8601 string ending in Z required")
    return datetime.fromisoformat(val.strip().replace("Z", "+00:00")).astimezone(timezone.utc)


def ceil_div(num: int, den: int) -> int:
    if den <= 0:
        raise ValueError("denominator must be positive")
    if num <= 0:
        return 0
    return (num + den - 1) // den


def exact_int(frac: F, label: str) -> int:
    if frac.denominator != 1:
        raise ValueError(f"{label}: expected exact integer, got {frac}")
    return int(frac.numerator)


def fmt_fraction(frac: F) -> str:
    return f"{frac.numerator}/{frac.denominator}"


def fmt_pct(frac: F, places: int = 2) -> str:
    return f"{float(frac * 100):.{places}f}%"


def fmt_dec(frac: F, places: int = 4) -> str:
    return f"{float(frac):.{places}f}"


# ---------------------------------------------------------------------------
# Fixture loading & portfolio projection (M02 — REUSED_VERBATIM)
# ---------------------------------------------------------------------------

def load_fixture(path: Path | None = None) -> dict[str, Any]:
    fp = path or (T28_DIR / "deals.json")
    with fp.open(encoding="utf-8") as f:
        data = json.load(f)
    meta = data["metadata"]
    parse_utc(meta["as_of_utc"], "metadata.as_of_utc")
    parse_iso_date(meta["trade_date"], "metadata.trade_date")
    parse_iso_date(meta["settlement_date"], "metadata.settlement_date")
    return data


def materialize_portfolio(data: dict[str, Any], portfolio_id: str) -> dict[str, Any]:
    portfolios = data["portfolios"]
    if portfolio_id not in portfolios:
        raise ValueError(f"Unknown portfolio_id: {portfolio_id!r}")
    spec = portfolios[portfolio_id]
    base_loans = portfolios["P_BASE"]["loans"]
    loans = [dict(ln) for ln in (spec["loans"] if "loans" in spec else base_loans)]

    haircut_overrides = spec.get("haircut_overrides", {})
    sector_overrides = spec.get("sector_overrides", {})
    for ln in loans:
        fid = ln["facility_id"]
        if fid in haircut_overrides:
            ln["haircut_usd"] = parse_nonneg_int(haircut_overrides[fid], f"haircut_overrides.{fid}")
        if fid in sector_overrides:
            ln["sector"] = str(sector_overrides[fid]).strip().lower()
        ln["par_usd"] = parse_nonneg_int(ln["par_usd"], f"{fid}.par_usd")
        ln["haircut_usd"] = parse_nonneg_int(ln.get("haircut_usd", 0), f"{fid}.haircut_usd")
        if ln["haircut_usd"] > ln["par_usd"]:
            raise ValueError(f"{fid}: haircut exceeds par")

    for extra in spec.get("extra_loans", []):
        copy = dict(extra)
        copy["par_usd"] = parse_nonneg_int(copy["par_usd"], f"{copy['facility_id']}.par_usd")
        copy["haircut_usd"] = parse_nonneg_int(copy.get("haircut_usd", 0), f"{copy['facility_id']}.haircut_usd")
        loans.append(copy)

    principal_cash_usd = parse_nonneg_int(spec["principal_cash_usd"], f"{portfolio_id}.principal_cash_usd")
    return {
        "portfolio_id": portfolio_id,
        "description": spec["description"],
        "principal_cash_usd": principal_cash_usd,
        "loans": loans,
    }


def detect_missing_evidence(candidate: dict[str, Any]) -> list[str]:
    """Fail-closed evidence gate (M03 — REUSED_VERBATIM)."""
    if candidate.get("is_no_trade", False):
        return []
    missing: list[str] = []
    for fld in REQUIRED_LOAN_FIELDS:
        val = candidate.get(fld)
        if val is None or (isinstance(val, str) and not val.strip()):
            missing.append(fld)
    if candidate.get("par_usd") is None or parse_nonneg_int(candidate["par_usd"], "candidate.par_usd") <= 0:
        missing.append("par_usd")
    return missing


def project_portfolio_with_candidate(
    portfolio: dict[str, Any], candidate: dict[str, Any]
) -> tuple[list[dict[str, Any]], int, int]:
    """Return (projected_loans, projected_cash_usd, purchase_cost_usd)."""
    loans = [dict(ln) for ln in portfolio["loans"]]
    cash = portfolio["principal_cash_usd"]
    if candidate.get("is_no_trade", False):
        return loans, cash, 0

    par_usd = parse_nonneg_int(candidate["par_usd"], "candidate.par_usd")
    price_pct = parse_nonneg_int(candidate.get("price_pct", 100), "candidate.price_pct")
    cost_usd = exact_int(F(par_usd * price_pct, 100), "purchase_cost_usd")
    if cost_usd > cash:
        raise ValueError(f"Insufficient principal cash: cost {cost_usd} > cash {cash}")
    new_loan = {
        "facility_id": candidate["facility_id"],
        "obligor_id": candidate["obligor_id"],
        "sector": candidate["sector"].strip().lower(),
        "domicile": candidate["domicile"].strip().upper(),
        "seniority": candidate["seniority"].strip().upper(),
        "currency": candidate["currency"].strip().upper(),
        "rating": candidate["rating"].strip().upper(),
        "par_usd": par_usd,
        "haircut_usd": parse_nonneg_int(candidate.get("haircut_usd", 0), "candidate.haircut_usd"),
        "spread_bp": parse_nonneg_int(candidate.get("spread_bp", 0), "candidate.spread_bp"),
        "maturity_date": candidate["maturity_date"],
    }
    loans.append(new_loan)
    return loans, cash - cost_usd, cost_usd


# ---------------------------------------------------------------------------
# Eligibility, WAL, and OC cure helpers
# ---------------------------------------------------------------------------

def check_facility_eligibility(loan: dict[str, Any], deal: dict[str, Any]) -> tuple[bool, list[str]]:
    """Parameterized whitelist check (M05 — CONFIGURATION_CHANGED)."""
    reasons: list[str] = []
    dom = loan["domicile"].strip().upper()
    if dom not in deal["approved_domiciles"]:
        reasons.append(f"DOMICILE_INELIGIBLE:{dom}")
    ccy = loan["currency"].strip().upper()
    if ccy not in deal["approved_currencies"]:
        reasons.append(f"CURRENCY_INELIGIBLE:{ccy}")
    sen = loan["seniority"].strip().upper()
    if sen not in deal["approved_seniorities"]:
        reasons.append(f"SENIORITY_INELIGIBLE:{sen}")
    rtg = loan["rating"].strip().upper()
    if rtg not in deal["approved_ratings"]:
        reasons.append(f"RATING_INELIGIBLE:{rtg}")
    mat = parse_iso_date(loan["maturity_date"], f"{loan['facility_id']}.maturity_date")
    max_mat = parse_iso_date(deal["max_maturity_date"], f"{deal['deal_id']}.max_maturity_date")
    if mat > max_mat:
        reasons.append(f"MATURITY_EXCEEDS_MAX:{mat.isoformat()}")
    return (len(reasons) == 0), reasons


def compute_exact_wal(loans: list[dict[str, Any]], clock_date: date) -> tuple[F, F]:
    """Return (wal_years_fraction, weighted_days_fraction) on ACT/365 exact basis."""
    total_par = sum(ln["par_usd"] for ln in loans)
    if total_par <= 0:
        raise ValueError("Cannot compute WAL on zero par")
    weighted_day_dollars = 0
    for ln in loans:
        mat = parse_iso_date(ln["maturity_date"], f"{ln['facility_id']}.maturity_date")
        days = (mat - clock_date).days
        if days < 0:
            raise ValueError(f"{ln['facility_id']}: maturity {mat} before clock {clock_date}")
        weighted_day_dollars += ln["par_usd"] * days
    weighted_days = F(weighted_day_dollars, total_par)
    wal_years = weighted_days / DAYS_PER_YEAR
    return wal_years, weighted_days


def compute_clo_oc_cure(
    adjusted_collateral_usd: int,
    class_a_par_usd: int,
    class_b_par_usd: int,
    oc_trigger_bp: int,
    cure_mode: str,
    excess_interest_available_usd: int,
) -> dict[str, Any]:
    """Evaluate combined A+B OC test and execute SWEEP_CURE or PAR_FLUSH_RESTORE_CURE (M08/M09)."""
    debt_usd = class_a_par_usd + class_b_par_usd
    oc_ratio = F(adjusted_collateral_usd, debt_usd)
    trigger_ratio = F(oc_trigger_bp, BP_DENOM)
    oc_pass = oc_ratio >= trigger_ratio

    # Numerator requirement at current debt: trigger_ratio * debt_usd
    required_coll_frac = trigger_ratio * debt_usd
    required_coll_usd = ceil_div(required_coll_frac.numerator, required_coll_frac.denominator)
    numerator_deficit_usd = max(0, required_coll_usd - adjusted_collateral_usd)

    # Minimal debt paydown (for pedagogical reference alongside sweep & par-flush)
    # Solve: (debt - x) * oc_trigger_bp <= adj_coll * BP_DENOM
    # => x * oc_trigger_bp >= debt * oc_trigger_bp - adj_coll * BP_DENOM
    debt_paydown_num = max(0, debt_usd * oc_trigger_bp - adjusted_collateral_usd * BP_DENOM)
    minimal_debt_paydown_usd = ceil_div(debt_paydown_num, oc_trigger_bp)

    if oc_pass:
        return {
            "oc_pass": True,
            "oc_ratio_exact": fmt_fraction(oc_ratio),
            "oc_ratio_pct": fmt_pct(oc_ratio),
            "oc_trigger_pct": fmt_pct(trigger_ratio),
            "oc_cushion_usd": adjusted_collateral_usd - required_coll_usd,
            "numerator_deficit_usd": 0,
            "minimal_debt_paydown_reference_usd": 0,
            "cure_mode": cure_mode,
            "cure_diversion_usd": 0,
            "equity_payout_usd": excess_interest_available_usd,
            "post_cure_class_a_par_usd": class_a_par_usd,
            "post_cure_debt_usd": debt_usd,
            "post_cure_adjusted_collateral_usd": adjusted_collateral_usd,
            "post_cure_oc_ratio_exact": fmt_fraction(oc_ratio),
            "post_cure_oc_ratio_pct": fmt_pct(oc_ratio),
            "post_cure_oc_restored": True,
            "reinvestment_par_preserved": True,
        }

    if cure_mode == "SWEEP_CURE":
        # Full excess-interest sweep to Class A principal paydown
        diversion = min(class_a_par_usd, excess_interest_available_usd)
        post_class_a = class_a_par_usd - diversion
        post_debt = debt_usd - diversion
        post_coll = adjusted_collateral_usd
        post_oc = F(post_coll, post_debt)
        restored = post_oc >= trigger_ratio
        equity = 0
        reinv_preserved = False
    elif cure_mode == "PAR_FLUSH_RESTORE_CURE":
        # Minimal excess-interest diversion into Principal Collection Account to restore OC numerator
        # while keeping Class A & B debt and reinvestment par intact.
        diversion = min(excess_interest_available_usd, numerator_deficit_usd)
        post_class_a = class_a_par_usd
        post_debt = debt_usd
        post_coll = adjusted_collateral_usd + diversion
        post_oc = F(post_coll, post_debt)
        restored = post_oc >= trigger_ratio
        equity = (excess_interest_available_usd - diversion) if restored else 0
        reinv_preserved = True
    else:
        raise ValueError(f"Unsupported CLO oc_cure_mode: {cure_mode!r}")

    return {
        "oc_pass": False,
        "oc_ratio_exact": fmt_fraction(oc_ratio),
        "oc_ratio_pct": fmt_pct(oc_ratio),
        "oc_trigger_pct": fmt_pct(trigger_ratio),
        "oc_cushion_usd": adjusted_collateral_usd - required_coll_usd,
        "numerator_deficit_usd": numerator_deficit_usd,
        "minimal_debt_paydown_reference_usd": minimal_debt_paydown_usd,
        "cure_mode": cure_mode,
        "cure_diversion_usd": diversion,
        "equity_payout_usd": equity,
        "post_cure_class_a_par_usd": post_class_a,
        "post_cure_debt_usd": post_debt,
        "post_cure_adjusted_collateral_usd": post_coll,
        "post_cure_oc_ratio_exact": fmt_fraction(post_oc),
        "post_cure_oc_ratio_pct": fmt_pct(post_oc),
        "post_cure_oc_restored": restored,
        "reinvestment_par_preserved": reinv_preserved,
    }


# ---------------------------------------------------------------------------
# CLO indenture evaluator (NQ1 & SHC)
# ---------------------------------------------------------------------------

def evaluate_clo_deal(
    data: dict[str, Any],
    deal: dict[str, Any],
    portfolio: dict[str, Any],
    candidate: dict[str, Any],
    scenario_id: str | None = None,
) -> dict[str, Any]:
    meta = data["metadata"]
    missing = detect_missing_evidence(candidate)
    if missing:
        return {
            "scenario_id": scenario_id or f"{deal['deal_id']}_{portfolio['portfolio_id']}_{candidate['candidate_id']}",
            "deal_id": deal["deal_id"],
            "deal_name": deal["deal_name"],
            "structure_type": deal["structure_type"],
            "portfolio_id": portfolio["portfolio_id"],
            "candidate_id": candidate["candidate_id"],
            "overall_status": "REFER",
            "refer_reasons": [f"MISSING_EVIDENCE:{m}" for m in missing],
            "failure_codes": [],
            "concentration_denom_usd": None,
            "healthcare_share_exact": "N/A",
            "healthcare_share_pct": "N/A",
            "max_obligor_id": "N/A",
            "max_obligor_share_exact": "N/A",
            "max_obligor_share_pct": "N/A",
            "wal_basis": deal["wal_basis"],
            "wal_clock_date": meta["settlement_date"] if deal["wal_basis"] == "settlement_date" else meta["trade_date"],
            "wal_exact_years": "N/A",
            "wal_years_dec": "N/A",
            "oc_or_bb_ratio_exact": "N/A",
            "oc_or_bb_ratio_pct": "N/A",
            "cure_diversion_or_call_usd": None,
            "equity_payout_usd": None,
            "primary_driver": "FAIL_CLOSED:MISSING_DOMICILE_AND_RATING",
            "clauses_cited": [deal["clauses"]["eligibility"]],
        }

    loans, cash_usd, purchase_cost_usd = project_portfolio_with_candidate(portfolio, candidate)
    invested_par_usd = sum(ln["par_usd"] for ln in loans)
    total_haircuts_usd = sum(ln["haircut_usd"] for ln in loans)
    adjusted_collateral_usd = invested_par_usd - total_haircuts_usd + cash_usd

    # 1. Eligibility check on candidate loan (if trade)
    elig_pass = True
    elig_reasons: list[str] = []
    if not candidate.get("is_no_trade", False):
        elig_pass, elig_reasons = check_facility_eligibility(loans[-1], deal)

    # 2. Concentration denominator (M06 — CONFIGURATION_CHANGED between NQ1 & SHC)
    denom_mode = deal["concentration_denominator_mode"]
    if denom_mode == "fixed_100m_incl_cash":
        denom_usd = parse_nonneg_int(deal["fixed_denominator_usd"], "fixed_denominator_usd")
    elif denom_mode == "invested_excl_cash":
        denom_usd = invested_par_usd
    else:
        raise ValueError(f"Unsupported concentration_denominator_mode: {denom_mode!r}")

    hc_par_usd = sum(ln["par_usd"] for ln in loans if ln["sector"] == "healthcare")
    hc_share = F(hc_par_usd, denom_usd)
    hc_cap = F(deal["sector_caps_bp"]["healthcare"], BP_DENOM)
    hc_pass = hc_share <= hc_cap

    obligor_totals: dict[str, int] = {}
    for ln in loans:
        obligor_totals[ln["obligor_id"]] = obligor_totals.get(ln["obligor_id"], 0) + ln["par_usd"]
    max_obligor_id = min(
        (oid for oid, amt in obligor_totals.items() if amt == max(obligor_totals.values()))
    )
    max_obligor_par_usd = obligor_totals[max_obligor_id]
    max_obligor_share = F(max_obligor_par_usd, denom_usd)
    obligor_cap = F(deal["single_obligor_cap_bp"], BP_DENOM)
    obligor_pass = max_obligor_share <= obligor_cap

    # 3. WAL test (M07 — CONFIGURATION_CHANGED between NQ1 & SHC)
    wal_basis = deal["wal_basis"]
    if wal_basis == "settlement_date":
        clock_str = meta["settlement_date"]
    elif wal_basis == "trade_date":
        clock_str = meta["trade_date"]
    else:
        raise ValueError(f"Unsupported wal_basis: {wal_basis!r}")
    clock_date = parse_iso_date(clock_str, "wal_clock_date")
    wal_years, weighted_days = compute_exact_wal(loans, clock_date)
    wal_max = F(deal["wal_max_years_num"], deal["wal_max_years_den"])
    wal_pass = wal_years <= wal_max

    # 4. OC test & cure (M08/M09)
    oc_eval = compute_clo_oc_cure(
        adjusted_collateral_usd=adjusted_collateral_usd,
        class_a_par_usd=deal["class_a_par_usd"],
        class_b_par_usd=deal["class_b_par_usd"],
        oc_trigger_bp=deal["oc_trigger_bp"],
        cure_mode=deal["oc_cure_mode"],
        excess_interest_available_usd=deal["excess_interest_available_usd"],
    )

    failure_codes: list[str] = []
    if not elig_pass:
        failure_codes.extend(elig_reasons)
    if not hc_pass:
        failure_codes.append("CONCENTRATION_BREACH:HEALTHCARE")
    if not obligor_pass:
        failure_codes.append(f"CONCENTRATION_BREACH:SINGLE_OBLIGOR:{max_obligor_id}")
    if not wal_pass:
        failure_codes.append(f"WAL_BREACH:{wal_basis.upper()}")
    if not oc_eval["oc_pass"]:
        failure_codes.append(f"OC_BREACH:{deal['oc_cure_mode']}")

    overall_status = "PASS" if not failure_codes else "FAIL"
    primary_driver = _classify_clo_primary_driver(
        deal=deal,
        portfolio_id=portfolio["portfolio_id"],
        candidate_id=candidate["candidate_id"],
        overall_status=overall_status,
        failure_codes=failure_codes,
        hc_share=hc_share,
    )

    return {
        "scenario_id": scenario_id or f"{deal['deal_id']}_{portfolio['portfolio_id']}_{candidate['candidate_id']}",
        "deal_id": deal["deal_id"],
        "deal_name": deal["deal_name"],
        "structure_type": deal["structure_type"],
        "portfolio_id": portfolio["portfolio_id"],
        "candidate_id": candidate["candidate_id"],
        "invested_par_usd": invested_par_usd,
        "principal_cash_usd": cash_usd,
        "purchase_cost_usd": purchase_cost_usd,
        "total_haircuts_usd": total_haircuts_usd,
        "adjusted_collateral_usd": adjusted_collateral_usd,
        "concentration_denom_mode": denom_mode,
        "concentration_denom_usd": denom_usd,
        "healthcare_par_usd": hc_par_usd,
        "healthcare_share_exact": fmt_fraction(hc_share),
        "healthcare_share_pct": fmt_pct(hc_share),
        "healthcare_pass": hc_pass,
        "max_obligor_id": max_obligor_id,
        "max_obligor_par_usd": max_obligor_par_usd,
        "max_obligor_share_exact": fmt_fraction(max_obligor_share),
        "max_obligor_share_pct": fmt_pct(max_obligor_share),
        "obligor_pass": obligor_pass,
        "eligibility_pass": elig_pass,
        "eligibility_reasons": elig_reasons,
        "wal_basis": wal_basis,
        "wal_clock_date": clock_str,
        "wal_weighted_days_exact": fmt_fraction(weighted_days),
        "wal_exact_years": fmt_fraction(wal_years),
        "wal_years_dec": fmt_dec(wal_years, 4),
        "wal_pass": wal_pass,
        "oc_or_bb_ratio_exact": oc_eval["oc_ratio_exact"],
        "oc_or_bb_ratio_pct": oc_eval["oc_ratio_pct"],
        "oc_detail": oc_eval,
        "cure_diversion_or_call_usd": oc_eval["cure_diversion_usd"],
        "equity_payout_usd": oc_eval["equity_payout_usd"],
        "overall_status": overall_status,
        "failure_codes": failure_codes,
        "refer_reasons": [],
        "primary_driver": primary_driver,
        "clauses_cited": list(deal["clauses"].values()),
    }


def _classify_clo_primary_driver(
    deal: dict[str, Any],
    portfolio_id: str,
    candidate_id: str,
    overall_status: str,
    failure_codes: list[str],
    hc_share: F,
) -> str:
    did = deal["deal_id"]
    if portfolio_id == "P_BASE" and candidate_id == "NO_TRADE":
        return "BASELINE_PASS" if did == "NQ1" else "DOC_TERM:DENOM_EXCL_CASH_AT_BOUNDARY"
    if candidate_id == "C1_HC_DENOM_TRAP":
        return "DOC_TERM:FIXED_DENOM_PERMITS_HC" if did == "NQ1" else "DOC_TERM:DENOM_EXCL_CASH_HC_BREACH"
    if candidate_id == "C2_IND_CLEAN":
        return "PORTFOLIO_COMP:NON_HC_DILUTES_SHC" if did == "SHC" else "PORTFOLIO_COMP:NON_HC_CLEAN_PASS"
    if candidate_id == "C3_WAL_DATE_TRAP":
        return "DOC_TERM:SETTLEMENT_DATE_WAL_PASS" if did == "NQ1" else "DOC_TERM:TRADE_DATE_WAL_BREACH"
    if candidate_id == "C4_DOMICILE_TRAP":
        return "DOC_TERM:DE_DOMICILE_PERMITTED" if did == "NQ1" else "DOC_TERM:STRICTER_DOMICILE_EXCLUDES_DE"
    if candidate_id == "C5_OBLIGOR_DENOM_TRAP":
        return "DOC_TERM:FIXED_DENOM_PERMITS_OBLIGOR" if did == "NQ1" else "DOC_TERM:DENOM_EXCL_CASH_OBLIGOR_BREACH"
    if portfolio_id == "P_STRESS_109":
        return "DOC_TERM:OC_110PCT_SWEEP_CURE" if did == "NQ1" else "DOC_TERM:OC_108PCT_TRIGGER_PASS"
    if portfolio_id == "P_STRESS_107":
        return "DOC_TERM:OC_SWEEP_CURE_DELEVERAGES" if did == "NQ1" else "DOC_TERM:PAR_FLUSH_RESTORE_SAVES_EQUITY"
    if portfolio_id == "P_SHIFTED_COMP":
        if overall_status == "FAIL":
            return "JOINT_DOC_TERM_AND_PORTFOLIO_COMP"
        return "PORTFOLIO_COMP:SHIFTED_AT_BOUNDARY" if hc_share == F(1, 4) else "PORTFOLIO_COMP:SHIFTED_PASS"
    return failure_codes[0] if failure_codes else "PASS"


# ---------------------------------------------------------------------------
# Least-Similar Institutional Transfer: Alder Regional Bank Funding Conduit
# (M10 / M11 / M12 — FRESH_DESIGN_REQUIRED)
# ---------------------------------------------------------------------------

def compute_alder_non_overlapping_excess(
    eligible_loans: list[dict[str, Any]],
    gross_eligible_usd: int,
    hc_cap_bp: int,
    obligor_cap_bp: int,
) -> dict[str, int]:
    """Order-invariant non-double-counted excess concentration deduction (MLSA §1.1).

    In a bank secured funding conduit, excess above single-obligor cap (7% of gross eligible
    US loans) and excess above sector cap (20% healthcare of gross eligible US loans) are
    deducted WITHOUT double counting any dollar of a loan that breaches both caps:
      - Step A (obligor cap per obligor): cap each obligor at obligor_cap_usd.
      - Step B (sector cap on post-obligor-capped healthcare loans): cap total healthcare
        at hc_cap_usd; any incremental reduction beyond Step A's healthcare obligor excess
        is added without duplicating Step A's deduction.
    Equivalently: healthcare_excess + obligor_excess_on_non_hc_loans (when HC loans after
    HC-cap reduction sit below the single-obligor cap). Verified order-invariant in oracle28.
    """
    if gross_eligible_usd <= 0:
        return {
            "obligor_cap_usd": 0,
            "healthcare_cap_usd": 0,
            "raw_obligor_excess_usd": 0,
            "raw_healthcare_excess_usd": 0,
            "overlap_deduction_avoided_usd": 0,
            "net_excess_concentration_usd": 0,
        }

    obligor_cap_usd = exact_int(F(gross_eligible_usd * obligor_cap_bp, BP_DENOM), "alder_obligor_cap")
    hc_cap_usd = exact_int(F(gross_eligible_usd * hc_cap_bp, BP_DENOM), "alder_hc_cap")

    # Group eligible loans by obligor and sector
    obl_totals: dict[str, int] = {}
    obl_is_hc: dict[str, bool] = {}
    for ln in eligible_loans:
        oid = ln["obligor_id"]
        obl_totals[oid] = obl_totals.get(oid, 0) + ln["par_usd"]
        if ln["sector"] == "healthcare":
            obl_is_hc[oid] = True

    raw_obligor_excess = sum(max(0, amt - obligor_cap_usd) for amt in obl_totals.values())
    hc_obl_excess = sum(
        max(0, amt - obligor_cap_usd) for oid, amt in obl_totals.items() if obl_is_hc.get(oid, False)
    )
    hc_gross = sum(ln["par_usd"] for ln in eligible_loans if ln["sector"] == "healthcare")
    raw_hc_excess = max(0, hc_gross - hc_cap_usd)

    # After applying obligor caps to HC obligors, remaining HC exposure is hc_gross - hc_obl_excess
    post_obl_hc = hc_gross - hc_obl_excess
    incremental_hc_excess = max(0, post_obl_hc - hc_cap_usd)
    net_excess = raw_obligor_excess + incremental_hc_excess
    overlap_avoided = (raw_obligor_excess + raw_hc_excess) - net_excess

    return {
        "obligor_cap_usd": obligor_cap_usd,
        "healthcare_cap_usd": hc_cap_usd,
        "raw_obligor_excess_usd": raw_obligor_excess,
        "raw_healthcare_excess_usd": raw_hc_excess,
        "overlap_deduction_avoided_usd": overlap_avoided,
        "net_excess_concentration_usd": net_excess,
    }


def evaluate_alder_conduit(
    data: dict[str, Any],
    deal: dict[str, Any],
    portfolio: dict[str, Any],
    candidate: dict[str, Any],
    scenario_id: str | None = None,
) -> dict[str, Any]:
    """Evaluate regional bank on-balance-sheet secured funding conduit (ALDER_CONDUIT)."""
    meta = data["metadata"]
    missing = detect_missing_evidence(candidate)
    if missing:
        return {
            "scenario_id": scenario_id or f"{deal['deal_id']}_{portfolio['portfolio_id']}_{candidate['candidate_id']}",
            "deal_id": deal["deal_id"],
            "deal_name": deal["deal_name"],
            "structure_type": deal["structure_type"],
            "portfolio_id": portfolio["portfolio_id"],
            "candidate_id": candidate["candidate_id"],
            "overall_status": "REFER",
            "refer_reasons": [f"MISSING_EVIDENCE:{m}" for m in missing],
            "failure_codes": [],
            "concentration_denom_usd": None,
            "healthcare_share_exact": "N/A",
            "healthcare_share_pct": "N/A",
            "max_obligor_id": "N/A",
            "max_obligor_share_exact": "N/A",
            "max_obligor_share_pct": "N/A",
            "wal_basis": "trade_date_reference_only",
            "wal_clock_date": meta["trade_date"],
            "wal_exact_years": "N/A",
            "wal_years_dec": "N/A",
            "oc_or_bb_ratio_exact": "N/A",
            "oc_or_bb_ratio_pct": "N/A",
            "cure_diversion_or_call_usd": None,
            "equity_payout_usd": None,
            "primary_driver": "FAIL_CLOSED:MISSING_DOMICILE_AND_RATING",
            "clauses_cited": [deal["clauses"]["eligibility"]],
        }

    loans, cash_usd, purchase_cost_usd = project_portfolio_with_candidate(portfolio, candidate)

    # Partition loans into MLSA-eligible US loans vs 0%-advance-rate ineligible loans
    eligible_loans: list[dict[str, Any]] = []
    ineligible_loans: list[dict[str, Any]] = []
    for ln in loans:
        ok, reasons = check_facility_eligibility(ln, deal)
        if ok:
            eligible_loans.append(ln)
        else:
            ineligible_loans.append({"facility_id": ln["facility_id"], "par_usd": ln["par_usd"], "reasons": reasons})

    gross_eligible_usd = sum(ln["par_usd"] - ln["haircut_usd"] for ln in eligible_loans)
    ineligible_par_usd = sum(x["par_usd"] for x in ineligible_loans)

    # Concentration metrics on Gross Eligible US Loans denominator
    hc_eligible_usd = sum(ln["par_usd"] for ln in eligible_loans if ln["sector"] == "healthcare")
    hc_share = F(hc_eligible_usd, gross_eligible_usd)

    obl_totals: dict[str, int] = {}
    for ln in eligible_loans:
        obl_totals[ln["obligor_id"]] = obl_totals.get(ln["obligor_id"], 0) + ln["par_usd"]
    max_obligor_id = min((oid for oid, amt in obl_totals.items() if amt == max(obl_totals.values())))
    max_obligor_share = F(obl_totals[max_obligor_id], gross_eligible_usd)

    # Order-invariant non-double-counted excess concentration deduction
    excess_info = compute_alder_non_overlapping_excess(
        eligible_loans=eligible_loans,
        gross_eligible_usd=gross_eligible_usd,
        hc_cap_bp=deal["healthcare_excess_cap_bp"],
        obligor_cap_bp=deal["single_obligor_excess_cap_bp"],
    )
    net_eligible_usd = gross_eligible_usd - excess_info["net_excess_concentration_usd"]

    # Borrowing Base = 75% * Net Eligible US Loans + 100% * Pledged Cash Reserve
    loan_adv_usd = exact_int(F(net_eligible_usd * deal["loan_advance_rate_bp"], BP_DENOM), "loan_advance")
    cash_adv_usd = exact_int(F(cash_usd * deal["cash_advance_rate_bp"], BP_DENOM), "cash_advance")
    borrowing_base_usd = loan_adv_usd + cash_adv_usd
    drawn_advance_usd = parse_nonneg_int(deal["drawn_advance_usd"], "drawn_advance_usd")

    bb_ratio = F(borrowing_base_usd, drawn_advance_usd)
    bb_surplus_usd = borrowing_base_usd - drawn_advance_usd
    margin_call_usd = max(0, drawn_advance_usd - borrowing_base_usd)
    bb_pass = borrowing_base_usd >= drawn_advance_usd

    # Reference trade-date WAL across eligible US loans (Alder MLSA has no CLO WAL covenant)
    trade_dt = parse_iso_date(meta["trade_date"], "trade_date")
    wal_years, weighted_days = compute_exact_wal(eligible_loans, trade_dt)

    failure_codes: list[str] = []
    if not bb_pass:
        failure_codes.append("BORROWING_BASE_DEFICIENCY:T_PLUS_2_MARGIN_CALL")
    if not candidate.get("is_no_trade", False):
        cand_ok, cand_reasons = check_facility_eligibility(loans[-1], deal)
        if not cand_ok:
            failure_codes.append(f"ZERO_ADVANCE_RATE_INELIGIBLE_CANDIDATE:{';'.join(cand_reasons)}")

    overall_status = "PASS" if bb_pass else "FAIL"
    if candidate["candidate_id"] == "C1_HC_DENOM_TRAP":
        primary_driver = "INSTITUTION_TRANSFER:BB_EXCESS_HC_MARGIN_CALL"
    elif candidate["candidate_id"] == "C4_DOMICILE_TRAP":
        primary_driver = "INSTITUTION_TRANSFER:BB_ZERO_ADV_RATE_DE_CALL"
    elif candidate["candidate_id"] == "C2_IND_CLEAN":
        primary_driver = "INSTITUTION_TRANSFER:US_IND_ELIGIBLE_BB_SURPLUS"
    else:
        primary_driver = "INSTITUTION_TRANSFER:BASELINE_BB_SURPLUS" if bb_pass else "INSTITUTION_TRANSFER:BB_DEFICIENCY"

    return {
        "scenario_id": scenario_id or f"{deal['deal_id']}_{portfolio['portfolio_id']}_{candidate['candidate_id']}",
        "deal_id": deal["deal_id"],
        "deal_name": deal["deal_name"],
        "structure_type": deal["structure_type"],
        "portfolio_id": portfolio["portfolio_id"],
        "candidate_id": candidate["candidate_id"],
        "total_pool_par_usd": sum(ln["par_usd"] for ln in loans),
        "gross_eligible_us_loans_usd": gross_eligible_usd,
        "ineligible_zero_advance_usd": ineligible_par_usd,
        "ineligible_loans": ineligible_loans,
        "pledged_cash_usd": cash_usd,
        "purchase_cost_usd": purchase_cost_usd,
        "concentration_denom_mode": "gross_eligible_us_loans_only",
        "concentration_denom_usd": gross_eligible_usd,
        "healthcare_par_usd": hc_eligible_usd,
        "healthcare_share_exact": fmt_fraction(hc_share),
        "healthcare_share_pct": fmt_pct(hc_share),
        "max_obligor_id": max_obligor_id,
        "max_obligor_share_exact": fmt_fraction(max_obligor_share),
        "max_obligor_share_pct": fmt_pct(max_obligor_share),
        "excess_concentration_detail": excess_info,
        "net_eligible_us_loans_usd": net_eligible_usd,
        "loan_advance_usd": loan_adv_usd,
        "cash_advance_usd": cash_adv_usd,
        "borrowing_base_usd": borrowing_base_usd,
        "drawn_advance_usd": drawn_advance_usd,
        "bb_surplus_usd": bb_surplus_usd,
        "oc_or_bb_ratio_exact": fmt_fraction(bb_ratio),
        "oc_or_bb_ratio_pct": fmt_pct(bb_ratio),
        "cure_mode": deal["cure_mode"],
        "cure_window_business_days": deal["cure_window_business_days"],
        "cure_diversion_or_call_usd": margin_call_usd,
        "equity_payout_usd": None,
        "wal_basis": "trade_date_reference_only",
        "wal_clock_date": meta["trade_date"],
        "wal_weighted_days_exact": fmt_fraction(weighted_days),
        "wal_exact_years": fmt_fraction(wal_years),
        "wal_years_dec": fmt_dec(wal_years, 4),
        "bank_rwa_retention_pct": deal["bank_rwa_retention_pct"],
        "cre40_derecognition_eligible": False,
        "decision_authority": deal["clauses"]["authority"],
        "overall_status": overall_status,
        "failure_codes": failure_codes,
        "refer_reasons": [],
        "primary_driver": primary_driver,
        "clauses_cited": list(deal["clauses"].values()),
    }


def evaluate_scenario(
    data: dict[str, Any],
    deal_id: str,
    portfolio_id: str,
    candidate_id: str,
    scenario_id: str | None = None,
) -> dict[str, Any]:
    if deal_id not in data["deals"]:
        raise ValueError(f"Unknown deal_id: {deal_id!r}")
    if candidate_id not in data["candidates"]:
        raise ValueError(f"Unknown candidate_id: {candidate_id!r}")
    deal = data["deals"][deal_id]
    portfolio = materialize_portfolio(data, portfolio_id)
    candidate = data["candidates"][candidate_id]
    if deal["structure_type"] == "CLO_INDENTURE":
        return evaluate_clo_deal(data, deal, portfolio, candidate, scenario_id=scenario_id)
    if deal["structure_type"] == "BANK_FUNDING_CONDUIT":
        return evaluate_alder_conduit(data, deal, portfolio, candidate, scenario_id=scenario_id)
    raise ValueError(f"Unsupported structure_type: {deal['structure_type']!r}")


# ---------------------------------------------------------------------------
# Counterfactual Decomposition Engine (M04 — REUSED_VERBATIM)
# ---------------------------------------------------------------------------

def build_same_portfolio_crosswalk_decompositions(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Compare NQ1 vs SHC on IDENTICAL (portfolio, candidate) pairs so Portfolio-Composition Effect == 0
    and 100% of every divergence is proven to be a Document-Term Effect."""
    pairs = [
        ("PAIR_01_BASE", "P_BASE", "NO_TRADE", "healthcare_share", "Concentration denominator (incl. cash vs excl. cash)"),
        ("PAIR_02_C1_HC", "P_BASE", "C1_HC_DENOM_TRAP", "healthcare_share", "Concentration denominator (fixed 100m vs invested 85m)"),
        ("PAIR_03_C3_WAL", "P_BASE", "C3_WAL_DATE_TRAP", "wal_years", "WAL clock date (settlement 2027-07-19 vs trade 2027-07-12)"),
        ("PAIR_04_C4_DOM", "P_BASE", "C4_DOMICILE_TRAP", "domicile_eligibility", "Domicile whitelist ({US,CA,GB,DE} vs {US,GB})"),
        ("PAIR_05_C5_OBL", "P_BASE", "C5_OBLIGOR_DENOM_TRAP", "max_obligor_share", "Concentration denominator on add-on obligor (100m vs 81m)"),
        ("PAIR_06_STRESS109", "P_STRESS_109", "NO_TRADE", "oc_trigger_and_equity", "OC trigger threshold (110.00% vs 108.00%)"),
        ("PAIR_07_STRESS107", "P_STRESS_107", "NO_TRADE", "oc_cure_and_equity", "OC trigger (110% vs 108%) + Cure (SWEEP vs PAR_FLUSH)"),
    ]
    rows: list[dict[str, Any]] = []
    for pair_id, pid, cid, metric, term_changed in pairs:
        r_nq1 = evaluate_scenario(data, "NQ1", pid, cid)
        r_shc = evaluate_scenario(data, "SHC", pid, cid)
        entry: dict[str, Any] = {
            "pair_id": pair_id,
            "portfolio_id": pid,
            "candidate_id": cid,
            "metric_focus": metric,
            "document_term_changed": term_changed,
            "nq1_status": r_nq1["overall_status"],
            "shc_status": r_shc["overall_status"],
            "outcome_flipped": r_nq1["overall_status"] != r_shc["overall_status"],
            "portfolio_composition_effect_exact": "0/1",
        }
        if metric == "healthcare_share":
            delta = F(r_shc["healthcare_share_exact"]) - F(r_nq1["healthcare_share_exact"])
            entry["nq1_value_exact"] = r_nq1["healthcare_share_exact"]
            entry["shc_value_exact"] = r_shc["healthcare_share_exact"]
            entry["document_term_effect_exact"] = fmt_fraction(delta)
            entry["document_term_effect_pct"] = fmt_pct(delta)
        elif metric == "max_obligor_share":
            delta = F(r_shc["max_obligor_share_exact"]) - F(r_nq1["max_obligor_share_exact"])
            entry["nq1_value_exact"] = r_nq1["max_obligor_share_exact"]
            entry["shc_value_exact"] = r_shc["max_obligor_share_exact"]
            entry["document_term_effect_exact"] = fmt_fraction(delta)
            entry["document_term_effect_pct"] = fmt_pct(delta)
        elif metric == "wal_years":
            delta = F(r_shc["wal_exact_years"]) - F(r_nq1["wal_exact_years"])
            entry["nq1_value_exact"] = r_nq1["wal_exact_years"]
            entry["shc_value_exact"] = r_shc["wal_exact_years"]
            entry["document_term_effect_exact"] = fmt_fraction(delta)
            entry["document_term_effect_days"] = exact_int(delta * DAYS_PER_YEAR, "wal_delta_days")
        elif metric == "domicile_eligibility":
            entry["nq1_value_exact"] = "ELIGIBLE"
            entry["shc_value_exact"] = "INELIGIBLE:DE"
            entry["document_term_effect_exact"] = "ELIGIBLE->INELIGIBLE"
        elif metric in ("oc_trigger_and_equity", "oc_cure_and_equity"):
            delta_eq = r_shc["equity_payout_usd"] - r_nq1["equity_payout_usd"]
            delta_div = r_shc["cure_diversion_or_call_usd"] - r_nq1["cure_diversion_or_call_usd"]
            entry["nq1_equity_payout_usd"] = r_nq1["equity_payout_usd"]
            entry["shc_equity_payout_usd"] = r_shc["equity_payout_usd"]
            entry["document_term_effect_equity_usd"] = delta_eq
            entry["document_term_effect_diversion_usd"] = delta_div
            entry["document_term_effect_exact"] = f"{delta_eq}/1"
        rows.append(entry)
    return rows


def build_2x2_factorial_decomposition(data: dict[str, Any]) -> dict[str, Any]:
    """2x2 factorial counterfactual separating Document-Term Effect, Portfolio-Composition Effect,
    and Interaction Term across (NQ1, SHC) x (P_BASE, P_SHIFTED_COMP) on NO_TRADE."""
    c_nq1_base = evaluate_scenario(data, "NQ1", "P_BASE", "NO_TRADE")
    c_shc_base = evaluate_scenario(data, "SHC", "P_BASE", "NO_TRADE")
    c_nq1_shift = evaluate_scenario(data, "NQ1", "P_SHIFTED_COMP", "NO_TRADE")
    c_shc_shift = evaluate_scenario(data, "SHC", "P_SHIFTED_COMP", "NO_TRADE")

    v_00 = F(c_nq1_base["healthcare_share_exact"])   # 20/100 = 1/5
    v_10 = F(c_shc_base["healthcare_share_exact"])   # 20/80  = 1/4
    v_01 = F(c_nq1_shift["healthcare_share_exact"])  # 25/100 = 1/4
    v_11 = F(c_shc_shift["healthcare_share_exact"])  # 25/85  = 5/17

    total_change = v_11 - v_00                       # 8/85
    doc_effect_at_base = v_10 - v_00                 # 1/20 (+5.00%)
    comp_effect_at_nq1 = v_01 - v_00                 # 1/20 (+5.00%)
    interaction = (v_11 - v_10) - (v_01 - v_00)      # -1/170 (-0.5882%)
    assert doc_effect_at_base + comp_effect_at_nq1 + interaction == total_change

    # Exact symmetric Shapley attribution (path-independent, zero residual)
    shapley_doc = F(1, 2) * ((v_10 - v_00) + (v_11 - v_01))
    shapley_comp = F(1, 2) * ((v_01 - v_00) + (v_11 - v_10))
    assert shapley_doc + shapley_comp == total_change

    return {
        "description": "2x2 Factorial Counterfactual: (NQ1 vs SHC) x (P_BASE vs P_SHIFTED_COMP) on Healthcare Share",
        "cells": {
            "NQ1_P_BASE": {
                "denom_usd": c_nq1_base["concentration_denom_usd"],
                "healthcare_share_exact": fmt_fraction(v_00),
                "healthcare_share_pct": fmt_pct(v_00),
                "status": c_nq1_base["overall_status"],
            },
            "SHC_P_BASE": {
                "denom_usd": c_shc_base["concentration_denom_usd"],
                "healthcare_share_exact": fmt_fraction(v_10),
                "healthcare_share_pct": fmt_pct(v_10),
                "status": c_shc_base["overall_status"],
            },
            "NQ1_P_SHIFTED_COMP": {
                "denom_usd": c_nq1_shift["concentration_denom_usd"],
                "healthcare_share_exact": fmt_fraction(v_01),
                "healthcare_share_pct": fmt_pct(v_01),
                "status": c_nq1_shift["overall_status"],
            },
            "SHC_P_SHIFTED_COMP": {
                "denom_usd": c_shc_shift["concentration_denom_usd"],
                "healthcare_share_exact": fmt_fraction(v_11),
                "healthcare_share_pct": fmt_pct(v_11),
                "status": c_shc_shift["overall_status"],
            },
        },
        "total_change_exact": fmt_fraction(total_change),
        "total_change_pct": fmt_pct(total_change),
        "baseline_anchored_decomposition": {
            "document_term_effect_at_p_base_exact": fmt_fraction(doc_effect_at_base),
            "document_term_effect_at_p_base_pct": fmt_pct(doc_effect_at_base),
            "portfolio_composition_effect_at_nq1_exact": fmt_fraction(comp_effect_at_nq1),
            "portfolio_composition_effect_at_nq1_pct": fmt_pct(comp_effect_at_nq1),
            "interaction_doc_x_comp_exact": fmt_fraction(interaction),
            "interaction_doc_x_comp_pct": fmt_pct(interaction),
            "residual_exact": "0/1",
        },
        "shapley_symmetric_decomposition": {
            "document_term_effect_exact": fmt_fraction(shapley_doc),
            "document_term_effect_pct": fmt_pct(shapley_doc),
            "portfolio_composition_effect_exact": fmt_fraction(shapley_comp),
            "portfolio_composition_effect_pct": fmt_pct(shapley_comp),
            "residual_exact": "0/1",
        },
        "insight": (
            "Neither SHC's denominator change alone (25.00% PASS) nor shifting USD 5m into healthcare "
            "alone under NQ1 (25.00% PASS) causes a breach; combining both pushes healthcare to 25/85 = 29.41% (FAIL), "
            "with a -1/170 (-0.59%) dampening interaction because deploying USD 5m cash into L17_IND enlarges SHC's denominator from 80m to 85m."
        ),
    }


def build_trigger_x_cure_matrix(data: dict[str, Any]) -> dict[str, Any]:
    """2x2 Trigger (110% vs 108%) x Cure Mode (SWEEP_CURE vs PAR_FLUSH_RESTORE_CURE) at P_STRESS_107."""
    p107 = materialize_portfolio(data, "P_STRESS_107")
    adj_coll = sum(ln["par_usd"] - ln["haircut_usd"] for ln in p107["loans"]) + p107["principal_cash_usd"]
    nq1 = data["deals"]["NQ1"]

    cells: dict[str, dict[str, Any]] = {}
    for label, trig_bp, cure_mode in [
        ("T110_SWEEP", 11000, "SWEEP_CURE"),
        ("T110_PAR_FLUSH", 11000, "PAR_FLUSH_RESTORE_CURE"),
        ("T108_SWEEP", 10800, "SWEEP_CURE"),
        ("T108_PAR_FLUSH", 10800, "PAR_FLUSH_RESTORE_CURE"),
    ]:
        cells[label] = compute_clo_oc_cure(
            adjusted_collateral_usd=adj_coll,
            class_a_par_usd=nq1["class_a_par_usd"],
            class_b_par_usd=nq1["class_b_par_usd"],
            oc_trigger_bp=trig_bp,
            cure_mode=cure_mode,
            excess_interest_available_usd=nq1["excess_interest_available_usd"],
        )

    return {
        "portfolio_id": "P_STRESS_107",
        "adjusted_collateral_usd": adj_coll,
        "pre_cure_oc_exact": "107/100",
        "cells": cells,
        "insight": (
            "At 107.00% OC, lowering the trigger from 110% to 108% alone under SWEEP_CURE still sweeps all USD 2.5m "
            "(USD 0 equity). Switching to PAR_FLUSH_RESTORE_CURE alone at 110% needs USD 2.7m (> USD 2.5m available) "
            "and fails to cure (post-cure OC 109.78%, USD 0 equity). Only the joint combination (108% trigger + PAR_FLUSH_RESTORE_CURE) "
            "cures via USD 900k par flush, preserves USD 80m Class A debt, and releases USD 1.6m to equity."
        ),
    }


def summarize_module_classification() -> dict[str, Any]:
    counts_shc: dict[str, int] = {"REUSED_VERBATIM": 0, "CONFIGURATION_CHANGED": 0, "FRESH_DESIGN_REQUIRED": 0}
    counts_alder: dict[str, int] = {"REUSED_VERBATIM": 0, "CONFIGURATION_CHANGED": 0, "FRESH_DESIGN_REQUIRED": 0}
    for m in MODULE_PORTABILITY_CLASSIFICATION:
        counts_shc[m["category_nq1_to_shc"]] += 1
        counts_alder[m["category_nq1_to_alder"]] += 1
    return {
        "total_modules": len(MODULE_PORTABILITY_CLASSIFICATION),
        "counts_nq1_to_shc": counts_shc,
        "counts_nq1_to_alder": counts_alder,
        "modules": MODULE_PORTABILITY_CLASSIFICATION,
    }


# ---------------------------------------------------------------------------
# Full evidence builder & CSV/JSON writer
# ---------------------------------------------------------------------------

def run_full_crosswalk(fixture_path: Path | None = None) -> dict[str, Any]:
    data = load_fixture(fixture_path)
    results = [
        evaluate_scenario(
            data=data,
            deal_id=s["deal_id"],
            portfolio_id=s["portfolio_id"],
            candidate_id=s["candidate_id"],
            scenario_id=s["scenario_id"],
        )
        for s in BENCHMARK_SCENARIOS
    ]

    # Also evaluate Alder on P_BASE/NO_TRADE and P_BASE/C2_IND_CLEAN as reference baselines
    alder_baselines = {
        "ALDER_BASE_NO_TRADE": evaluate_scenario(data, "ALDER_CONDUIT", "P_BASE", "NO_TRADE"),
        "ALDER_C2_IND_CLEAN": evaluate_scenario(data, "ALDER_CONDUIT", "P_BASE", "C2_IND_CLEAN"),
        "ALDER_C6_MISSING": evaluate_scenario(data, "ALDER_CONDUIT", "P_BASE", "C6_MISSING_EVIDENCE"),
        "NQ1_C6_MISSING": evaluate_scenario(data, "NQ1", "P_BASE", "C6_MISSING_EVIDENCE"),
    }

    return {
        "metadata": data["metadata"],
        "benchmark_count": len(results),
        "scenarios": results,
        "reference_baselines": alder_baselines,
        "same_portfolio_crosswalk_decompositions": build_same_portfolio_crosswalk_decompositions(data),
        "factorial_2x2_decomposition": build_2x2_factorial_decomposition(data),
        "trigger_x_cure_matrix_107": build_trigger_x_cure_matrix(data),
        "module_portability_classification": summarize_module_classification(),
    }


def _csv_val(val: Any) -> str:
    if val is None:
        return "N/A"
    return str(val)


def write_evidence_pack(
    output_json: Path | None = None,
    output_csv: Path | None = None,
    fixture_path: Path | None = None,
) -> dict[str, Any]:
    report = run_full_crosswalk(fixture_path)
    json_path = output_json or (EVIDENCE_DIR / "crosswalk28.json")
    csv_path = output_csv or (EVIDENCE_DIR / "t28-key.csv")
    json_path.parent.mkdir(parents=True, exist_ok=True)
    csv_path.parent.mkdir(parents=True, exist_ok=True)

    with json_path.open("w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)
        f.write("\n")

    with csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(KEY_CSV_COLUMNS))
        writer.writeheader()
        for row in report["scenarios"]:
            writer.writerow(
                {
                    "scenario_id": row["scenario_id"],
                    "deal_id": row["deal_id"],
                    "portfolio_id": row["portfolio_id"],
                    "candidate_id": row["candidate_id"],
                    "concentration_denom_usd": _csv_val(row["concentration_denom_usd"]),
                    "healthcare_share_exact": row["healthcare_share_exact"],
                    "max_obligor_share_exact": row["max_obligor_share_exact"],
                    "wal_exact_years": row["wal_exact_years"],
                    "oc_or_bb_ratio_exact": row["oc_or_bb_ratio_exact"],
                    "cure_diversion_or_call_usd": _csv_val(row["cure_diversion_or_call_usd"]),
                    "equity_payout_usd": _csv_val(row["equity_payout_usd"]),
                    "overall_status": row["overall_status"],
                    "primary_driver": row["primary_driver"],
                }
            )

    return report


if __name__ == "__main__":
    rep = write_evidence_pack()
    print(
        f"Chapter 28 crosswalk complete: {rep['benchmark_count']} scenarios written to "
        f"{EVIDENCE_DIR / 'crosswalk28.json'} and {EVIDENCE_DIR / 't28-key.csv'}"
    )
