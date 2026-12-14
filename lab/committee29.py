"""Chapter 29 · Investment Committee Defence — Three-Perspective Pack Generator (North Quay 1, C29).

As-of timestamp: noon UTC 19 July 2027 (2027-07-19T12:00:00Z).
Standard-library only; uses exact Fractions and integer USD / basis-point arithmetic
(zero floating-point drift).

Produces strictly separated Investment Committee views across three distinct institutional
perimeters for every replenishment proposal in North Quay 1:
  1. Haven (Trustee Contractual Compliance Certificate):
     Evaluates ONLY binding North Quay 1 Indenture clauses (14 rules across eligibility,
     cash budget, concentration, collateral quality, and OC/IC coverage). Strictly forbids
     discretionary credit opinions, expected-loss hurdles, or bank capital determinations.
  2. Cedar Bridge (Collateral Manager Economic Preference & Risk-Adjusted Spread Analysis):
     Evaluates discretionary credit economics (Expected Loss, Risk-Adjusted Spread vs 250 bp
     hurdle, All-In Risk-Adjusted Yield vs CLO weighted-average debt cost, downside stress loss,
     single-asset default OC shock, sector headroom, affiliate pricing governance, and tranche
     attribution of who gains vs who bears risk). Strictly separated from binding rules and
     cannot override a Haven contractual block.
  3. Larch (Originating Bank Retained-Risk & Basel CRE40 Non-Inference Statement):
     Maps Larch's bank-level retained perimeter (USD 5m 5% vertical strip + USD 4m revolving
     liquidity facility + USD 2m unfunded rep-and-warranty contingency = USD 11m retained, of
     which USD 6m is off-tranche contingent absent from Haven's OC/IC) and issues an explicit
     Basel CRE40.24 non-inference statement refusing to infer bank RWA relief from a passing
     CLO compliance certificate, while flagging originator-affiliated implicit-support risks.

Demonstrates both sides of the Chapter 29 acceptance challenge:
  (a) Economically strong loans rejected on binding contractual rules (P02_ALPINE_ROBOTICS on
      domicile CH; P04_MERCY_HEALTHCARE on 25% healthcare sector concentration cap).
  (b) A 100%-compliant loan declined on discretionary expected-loss and tail-risk grounds
      (P03_CRESTVIEW_TAIL: passes 14/14 binding rules, creates +USD 200k par build and +USD 350k
      Day-1 equity carry, yet delivers 120 bp RAS < 250 bp hurdle, -52.22 bp spread vs debt cost,
      1575 bp stress loss, and 107.17% OC breach on stressed single-asset default).

Teaching disclaimer: All fixtures, clauses, and Basel CRE40 capital figures are synthetic and
do not constitute legal advice, fiduciary advice, or supervisory approval.
"""
import argparse
import csv
import hashlib
import json
from datetime import date, datetime, timezone
from fractions import Fraction as F
from pathlib import Path
from typing import Any

LAB_DIR = Path(__file__).resolve().parent
C29_DIR = LAB_DIR / "c29"
EVIDENCE_DIR = LAB_DIR.parent / "evidence"

BP_DENOM = 10_000

CRE40_NON_INFERENCE_ATTESTATION = (
    "NON-INFERENCE ATTESTATION (BCBS CRE40.24): A passing Haven trustee compliance certificate "
    "verifies SPV indenture covenants only and NEVER establishes legal true sale, significant risk "
    "transfer (SRT), absence of implicit support, or bank-level RWA relief for Larch Bank. "
    "Recognized capital relief inferred from CLO replenishment tests alone is strictly USD 0."
)

HAVEN_FORBIDDEN_CONSIDERATIONS = (
    "discretionary_expected_loss",
    "manager_ras_hurdle",
    "tail_risk_appetite",
    "tranche_agency_preference",
    "bank_basel_cre40_capital_relief",
)

KEY_CSV_COLUMNS = (
    "proposal_id",
    "post_oc_ratio",
    "post_ic_ratio",
    "haven_verdict",
    "binding_breaches",
    "expected_loss_bp",
    "risk_adjusted_spread_bp",
    "stress_loss_bp",
    "day1_equity_carry_delta_usd",
    "cedar_bridge_verdict",
    "discretionary_objections",
    "larch_retained_usd",
    "larch_can_infer_relief",
    "larch_capital_status",
    "committee_disposition",
)


# ---------------------------------------------------------------------------
# Strict deterministic parsers and exact formatting helpers
# ---------------------------------------------------------------------------

def parse_nonneg_int(val: Any, field: str) -> int:
    if isinstance(val, bool) or not isinstance(val, int):
        raise ValueError(f"{field}: expected non-negative int, got {val!r}")
    if val < 0:
        raise ValueError(f"{field}: must be >= 0, got {val}")
    return val


def parse_pos_int(val: Any, field: str) -> int:
    n = parse_nonneg_int(val, field)
    if n <= 0:
        raise ValueError(f"{field}: must be > 0, got {val}")
    return n


def parse_bool(val: Any, field: str) -> bool:
    if not isinstance(val, bool):
        raise ValueError(f"{field}: expected bool, got {val!r}")
    return val


def parse_iso_date(val: Any, field: str) -> date:
    if not isinstance(val, str):
        raise ValueError(f"{field}: expected ISO date string, got {val!r}")
    try:
        return date.fromisoformat(val)
    except ValueError as exc:
        raise ValueError(f"{field}: invalid ISO date {val!r}") from exc


def parse_utc(val: Any, field: str) -> datetime:
    if not isinstance(val, str) or not val.endswith("Z"):
        raise ValueError(f"{field}: expected UTC timestamp ending with 'Z', got {val!r}")
    try:
        dt = datetime.fromisoformat(val[:-1] + "+00:00")
    except ValueError as exc:
        raise ValueError(f"{field}: invalid UTC timestamp {val!r}") from exc
    return dt.astimezone(timezone.utc)


def fmt_frac(x: F) -> str:
    return f"{x.numerator}/{x.denominator}" if x.denominator != 1 else str(x.numerator)


def fmt_dec(x: F, places: int = 2) -> str:
    scale = 10 ** places
    neg = x < 0
    ax = -x if neg else x
    scaled = ax * scale
    # Round half up deterministically using exact Fraction arithmetic
    q = (scaled.numerator * 2 + scaled.denominator) // (2 * scaled.denominator)
    whole, frac = divmod(q, scale)
    sign = "-" if neg and q != 0 else ""
    if places == 0:
        return f"{sign}{whole}"
    return f"{sign}{whole}.{frac:0{places}d}"


def fmt_pct_from_ratio(ratio: F, places: int = 2) -> str:
    return f"{fmt_dec(ratio * 100, places)}%"


def exact_int_usd(x: F, field: str) -> int:
    if x.denominator != 1:
        raise ValueError(f"{field}: expected exact integer USD, got {x}")
    return int(x.numerator)


def canonical_sha256(obj: Any) -> str:
    payload = json.dumps(obj, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


# ---------------------------------------------------------------------------
# Pack loader and validator
# ---------------------------------------------------------------------------

def load_pack(path: Path | None = None) -> dict[str, Any]:
    src = path or (C29_DIR / "pack.json")
    raw = json.loads(src.read_text(encoding="utf-8"))

    meta = raw["metadata"]
    parse_utc(meta["as_of_utc"], "metadata.as_of_utc")
    td = parse_iso_date(meta["trade_date"], "metadata.trade_date")
    sd = parse_iso_date(meta["settlement_date"], "metadata.settlement_date")
    if sd < td:
        raise ValueError("metadata.settlement_date must be >= trade_date")

    base = raw["baseline"]
    ex_par = parse_pos_int(base["existing_performing_par_usd"], "baseline.existing_performing_par_usd")
    parse_nonneg_int(base["cleared_principal_cash_usd"], "baseline.cleared_principal_cash_usd")
    parse_pos_int(base["fixed_concentration_denominator_usd"], "baseline.fixed_concentration_denominator_usd")
    parse_pos_int(base["class_a_par_usd"], "baseline.class_a_par_usd")
    parse_pos_int(base["class_b_par_usd"], "baseline.class_b_par_usd")
    parse_nonneg_int(base["equity_par_usd"], "baseline.equity_par_usd")
    parse_pos_int(base["existing_wal_years_den"], "baseline.existing_wal_years_den")

    sector_sum = sum(parse_nonneg_int(v, f"sector.{k}") for k, v in base["existing_sector_par_usd"].items())
    if sector_sum != ex_par:
        raise ValueError(f"baseline sector par sum {sector_sum} != existing_performing_par_usd {ex_par}")

    rules = raw["binding_indenture_rules"]
    parse_iso_date(rules["max_maturity_date"], "binding_indenture_rules.max_maturity_date")
    parse_pos_int(rules["max_wal_years_den"], "binding_indenture_rules.max_wal_years_den")

    orig = raw["originator_capital_perimeter"]
    if (
        parse_nonneg_int(orig["funded_vertical_strip_usd"], "orig.funded")
        + parse_nonneg_int(orig["off_tranche_liquidity_facility_usd"], "orig.liq")
        + parse_nonneg_int(orig["off_tranche_rep_warranty_usd"], "orig.rep")
        != parse_nonneg_int(orig["total_retained_economic_usd"], "orig.total")
    ):
        raise ValueError("originator_capital_perimeter retained USD conservation failed")
    if (
        orig["off_tranche_liquidity_facility_usd"] + orig["off_tranche_rep_warranty_usd"]
        != parse_nonneg_int(orig["off_tranche_absent_from_trustee_usd"], "orig.off_tranche")
    ):
        raise ValueError("originator_capital_perimeter off-tranche sum conservation failed")

    seen_ids: set[str] = set()
    for p in raw["proposals"]:
        pid = p["proposal_id"]
        if pid in seen_ids:
            raise ValueError(f"Duplicate proposal_id: {pid}")
        seen_ids.add(pid)
        parse_bool(p["is_hold_cash"], f"{pid}.is_hold_cash")
        parse_nonneg_int(p["par_usd"], f"{pid}.par_usd")
        parse_pos_int(p["purchase_price_bp"], f"{pid}.purchase_price_bp")
        parse_pos_int(p["fair_value_price_bp"], f"{pid}.fair_value_price_bp")
        parse_iso_date(p["maturity_date"], f"{pid}.maturity_date")
        parse_pos_int(p["wal_years_den"], f"{pid}.wal_years_den")
        parse_nonneg_int(p["wal_years_num"], f"{pid}.wal_years_num")
        parse_nonneg_int(p["spread_bp"], f"{pid}.spread_bp")
        parse_nonneg_int(p["warf"], f"{pid}.warf")
        rec = parse_nonneg_int(p["recovery_bp"], f"{pid}.recovery_bp")
        if rec > BP_DENOM:
            raise ValueError(f"{pid}.recovery_bp must be <= 10000")
        pd_bp = parse_nonneg_int(p["annual_pd_bp"], f"{pid}.annual_pd_bp")
        if pd_bp > BP_DENOM:
            raise ValueError(f"{pid}.annual_pd_bp must be <= 10000")
        parse_bool(p["evidence_verified"], f"{pid}.evidence_verified")
        parse_bool(p["originator_affiliated_source"], f"{pid}.originator_affiliated_source")
        parse_bool(p["implicit_support_flag"], f"{pid}.implicit_support_flag")
        parse_bool(p["arms_length_price_verified"], f"{pid}.arms_length_price_verified")

    return raw


# ---------------------------------------------------------------------------
# Core exact pro-forma portfolio & cash-flow mechanics (shared neutral math)
# ---------------------------------------------------------------------------

def compute_baseline_metrics(pack: dict[str, Any]) -> dict[str, Any]:
    b = pack["baseline"]
    ex_par = b["existing_performing_par_usd"]
    cash = b["cleared_principal_cash_usd"]
    debt_ab = b["class_a_par_usd"] + b["class_b_par_usd"]
    sched_int = (
        exact_int_usd(F(b["class_a_par_usd"] * b["class_a_coupon_bp"], BP_DENOM), "class_a_int")
        + exact_int_usd(F(b["class_b_par_usd"] * b["class_b_coupon_bp"], BP_DENOM), "class_b_int")
    )
    wacd_bp = F(sched_int * BP_DENOM, debt_ab)

    ex_yield_bp = b["sofr_bp"] + b["existing_was_bp"]
    ex_gross_int = exact_int_usd(F(ex_par * ex_yield_bp, BP_DENOM), "ex_gross_int")
    cash_int = exact_int_usd(F(cash * b["cash_yield_bp"], BP_DENOM), "cash_int")
    net_int = ex_gross_int + cash_int - b["annual_senior_fees_usd"]
    equity_excess_int = net_int - sched_int

    adj_coll = ex_par + cash
    oc_ratio = F(adj_coll, debt_ab)
    ic_ratio = F(net_int, sched_int)
    wal_years = F(b["existing_wal_years_num"], b["existing_wal_years_den"])

    return {
        "existing_performing_par_usd": ex_par,
        "cleared_principal_cash_usd": cash,
        "adjusted_collateral_usd": adj_coll,
        "covered_debt_ab_usd": debt_ab,
        "scheduled_interest_ab_usd": sched_int,
        "weighted_avg_debt_cost_bp": wacd_bp,
        "existing_gross_interest_usd": ex_gross_int,
        "baseline_cash_interest_usd": cash_int,
        "baseline_net_interest_usd": net_int,
        "baseline_equity_excess_interest_usd": equity_excess_int,
        "baseline_oc_ratio": oc_ratio,
        "baseline_ic_ratio": ic_ratio,
        "baseline_was_bp": F(b["existing_was_bp"]),
        "baseline_wal_years": wal_years,
        "baseline_warf": F(b["existing_warf"]),
        "baseline_warr_bp": F(b["existing_warr_bp"]),
    }


def compute_pro_forma_mechanics(
    pack: dict[str, Any],
    base_m: dict[str, Any],
    proposal: dict[str, Any],
) -> dict[str, Any]:
    b = pack["baseline"]
    rules = pack["binding_indenture_rules"]
    pid = proposal["proposal_id"]
    is_hold = proposal["is_hold_cash"]

    par = proposal["par_usd"]
    price_bp = proposal["purchase_price_bp"]
    cost_f = F(par * price_bp, BP_DENOM)
    cost_usd = exact_int_usd(cost_f, f"{pid}.cost_usd")
    unspent_cash_usd = b["cleared_principal_cash_usd"] - cost_usd

    is_discount_obligation = (not is_hold) and (price_bp < rules["discount_obligation_price_threshold_bp"])
    if is_hold:
        oc_carry_usd = 0
        par_build_usd = 0
    elif is_discount_obligation:
        oc_carry_usd = cost_usd
        par_build_usd = 0
    else:
        oc_carry_usd = par
        par_build_usd = par - cost_usd

    ex_par = b["existing_performing_par_usd"]
    post_invested_par = ex_par + par
    post_adj_coll = ex_par + oc_carry_usd + unspent_cash_usd
    debt_ab = base_m["covered_debt_ab_usd"]
    post_oc_ratio = F(post_adj_coll, debt_ab)

    loan_int_usd = exact_int_usd(F(par * (b["sofr_bp"] + proposal["spread_bp"]), BP_DENOM), f"{pid}.loan_int")
    unspent_cash_int_usd = exact_int_usd(F(unspent_cash_usd * b["cash_yield_bp"], BP_DENOM), f"{pid}.cash_int")
    post_gross_int = base_m["existing_gross_interest_usd"] + loan_int_usd + unspent_cash_int_usd
    post_net_int = post_gross_int - b["annual_senior_fees_usd"]
    post_ic_ratio = F(post_net_int, base_m["scheduled_interest_ab_usd"])
    post_equity_excess_int = post_net_int - base_m["scheduled_interest_ab_usd"]
    day1_equity_carry_delta_usd = post_equity_excess_int - base_m["baseline_equity_excess_interest_usd"]

    if is_hold:
        post_was_bp = base_m["baseline_was_bp"]
        post_wal_years = base_m["baseline_wal_years"]
        post_warf = base_m["baseline_warf"]
        post_warr_bp = base_m["baseline_warr_bp"]
        post_sector_par = max(b["existing_sector_par_usd"].values())
        post_sector_name = max(b["existing_sector_par_usd"], key=b["existing_sector_par_usd"].get)
        post_obligor_par = max(b["existing_obligor_par_usd"].values())
    else:
        cand_wal = F(proposal["wal_years_num"], proposal["wal_years_den"])
        post_was_bp = F(ex_par * b["existing_was_bp"] + par * proposal["spread_bp"], post_invested_par)
        post_wal_years = (ex_par * base_m["baseline_wal_years"] + par * cand_wal) / post_invested_par
        post_warf = F(ex_par * b["existing_warf"] + par * proposal["warf"], post_invested_par)
        post_warr_bp = F(ex_par * b["existing_warr_bp"] + par * proposal["recovery_bp"], post_invested_par)
        post_sector_name = proposal["sector"]
        post_sector_par = b["existing_sector_par_usd"].get(post_sector_name, 0) + par
        post_obligor_par = b["existing_obligor_par_usd"].get(proposal["obligor_id"], 0) + par

    denom = b["fixed_concentration_denominator_usd"]
    post_sector_bp = F(post_sector_par * BP_DENOM, denom)
    post_obligor_bp = F(post_obligor_par * BP_DENOM, denom)

    return {
        "par_usd": par,
        "purchase_cost_usd": cost_usd,
        "unspent_cash_usd": unspent_cash_usd,
        "is_discount_obligation": is_discount_obligation,
        "asset_oc_carry_usd": oc_carry_usd,
        "par_build_usd": par_build_usd,
        "post_invested_par_usd": post_invested_par,
        "post_adjusted_collateral_usd": post_adj_coll,
        "post_oc_ratio": post_oc_ratio,
        "post_net_interest_usd": post_net_int,
        "post_ic_ratio": post_ic_ratio,
        "post_equity_excess_interest_usd": post_equity_excess_int,
        "day1_equity_carry_delta_usd": day1_equity_carry_delta_usd,
        "post_was_bp": post_was_bp,
        "post_wal_years": post_wal_years,
        "post_warf": post_warf,
        "post_warr_bp": post_warr_bp,
        "post_sector_name": post_sector_name,
        "post_sector_par_usd": post_sector_par,
        "post_sector_bp": post_sector_bp,
        "post_obligor_par_usd": post_obligor_par,
        "post_obligor_bp": post_obligor_bp,
    }


# ---------------------------------------------------------------------------
# Perspective 1: HAVEN — Trustee Contractual Compliance Certificate (Binding ONLY)
# ---------------------------------------------------------------------------

def build_haven_trustee_view(
    pack: dict[str, Any],
    base_m: dict[str, Any],
    proposal: dict[str, Any],
    pf: dict[str, Any],
) -> dict[str, Any]:
    rules = pack["binding_indenture_rules"]
    clauses = rules["clauses"]
    is_hold = proposal["is_hold_cash"]

    max_mat = parse_iso_date(rules["max_maturity_date"], "max_maturity_date")
    prop_mat = parse_iso_date(proposal["maturity_date"], "proposal.maturity_date")
    max_wal = F(rules["max_wal_years_num"], rules["max_wal_years_den"])
    min_oc = F(rules["min_oc_bp"], BP_DENOM)
    min_ic = F(rules["min_ic_bp"], BP_DENOM)

    checks: dict[str, dict[str, Any]] = {}

    def record(cid: str, cat: str, passed: bool, actual: str, limit: str, slack: str) -> None:
        checks[cid] = {
            "clause_id": cid,
            "clause_text": clauses[cid],
            "category": cat,
            "pass": passed,
            "actual": actual,
            "limit": limit,
            "slack": slack,
        }

    # Asset-level Eligibility Criteria (auto-satisfied for Hold Cash)
    elig_sen = True if is_hold else (proposal["seniority"] in rules["approved_seniorities"])
    record("NQ1-ELIG-SENIORITY", "eligibility", elig_sen, proposal["seniority"], "/".join(rules["approved_seniorities"]), "N/A")

    elig_ccy = True if is_hold else (proposal["currency"] in rules["approved_currencies"])
    record("NQ1-ELIG-CCY", "eligibility", elig_ccy, proposal["currency"], "/".join(rules["approved_currencies"]), "N/A")

    elig_dom = True if is_hold else (proposal["domicile"] in rules["approved_domiciles"])
    record("NQ1-ELIG-DOMICILE", "eligibility", elig_dom, proposal["domicile"], "/".join(rules["approved_domiciles"]), "N/A")

    elig_rat = True if is_hold else (proposal["evidence_verified"] and proposal["rating"] in rules["approved_ratings"])
    record(
        "NQ1-ELIG-RATING",
        "eligibility",
        elig_rat,
        f"{proposal['rating']} (verified={proposal['evidence_verified']})",
        "/".join(rules["approved_ratings"]) + " & verified=True",
        "N/A",
    )

    elig_mat = True if is_hold else (prop_mat <= max_mat)
    record("NQ1-ELIG-MATURITY", "eligibility", elig_mat, proposal["maturity_date"], f"<= {rules['max_maturity_date']}", f"{(max_mat - prop_mat).days} days")

    cash_ok = pf["unspent_cash_usd"] >= 0
    record(
        "NQ1-CASH-BUDGET",
        "cash_budget",
        cash_ok,
        f"USD {pf['purchase_cost_usd']:,}",
        f"<= USD {pack['baseline']['cleared_principal_cash_usd']:,}",
        f"USD {pf['unspent_cash_usd']:,}",
    )

    # Concentration Limitations
    sec_cap = F(rules["single_sector_cap_bp"])
    sec_ok = pf["post_sector_bp"] <= sec_cap
    record(
        "NQ1-CONC-SECTOR",
        "concentration",
        sec_ok,
        f"{pf['post_sector_name']} {fmt_dec(pf['post_sector_bp'])} bp",
        f"<= {rules['single_sector_cap_bp']} bp",
        f"{fmt_dec(sec_cap - pf['post_sector_bp'])} bp",
    )

    obl_cap = F(rules["single_obligor_cap_bp"])
    obl_ok = pf["post_obligor_bp"] <= obl_cap
    record(
        "NQ1-CONC-OBLIGOR",
        "concentration",
        obl_ok,
        f"{fmt_dec(pf['post_obligor_bp'])} bp",
        f"<= {rules['single_obligor_cap_bp']} bp",
        f"{fmt_dec(obl_cap - pf['post_obligor_bp'])} bp",
    )

    # Collateral Quality Tests
    was_ok = pf["post_was_bp"] >= F(rules["min_was_bp"])
    record(
        "NQ1-QUAL-WAS",
        "collateral_quality",
        was_ok,
        f"{fmt_dec(pf['post_was_bp'])} bp",
        f">= {rules['min_was_bp']} bp",
        f"{fmt_dec(pf['post_was_bp'] - rules['min_was_bp'])} bp",
    )

    wal_ok = pf["post_wal_years"] <= max_wal
    record(
        "NQ1-QUAL-WAL",
        "collateral_quality",
        wal_ok,
        f"{fmt_dec(pf['post_wal_years'], 4)} yrs",
        f"<= {fmt_dec(max_wal, 2)} yrs",
        f"{fmt_dec(max_wal - pf['post_wal_years'], 4)} yrs",
    )

    warf_ok = pf["post_warf"] <= F(rules["max_warf"])
    record(
        "NQ1-QUAL-WARF",
        "collateral_quality",
        warf_ok,
        fmt_dec(pf["post_warf"]),
        f"<= {rules['max_warf']}",
        fmt_dec(F(rules["max_warf"]) - pf["post_warf"]),
    )

    warr_ok = pf["post_warr_bp"] >= F(rules["min_warr_bp"])
    record(
        "NQ1-QUAL-WARR",
        "collateral_quality",
        warr_ok,
        f"{fmt_dec(pf['post_warr_bp'])} bp",
        f">= {rules['min_warr_bp']} bp",
        f"{fmt_dec(pf['post_warr_bp'] - rules['min_warr_bp'])} bp",
    )

    # Coverage Tests (OC & IC)
    oc_ok = pf["post_oc_ratio"] >= min_oc
    oc_cushion_usd = exact_int_usd(pf["post_adjusted_collateral_usd"] - min_oc * base_m["covered_debt_ab_usd"], "oc_cushion")
    record(
        "NQ1-COV-OC",
        "coverage",
        oc_ok,
        f"{fmt_pct_from_ratio(pf['post_oc_ratio'])} ({fmt_frac(pf['post_oc_ratio'])})",
        f">= {fmt_pct_from_ratio(min_oc)}",
        f"{fmt_dec((pf['post_oc_ratio'] - min_oc) * BP_DENOM)} bp (USD {oc_cushion_usd:,})",
    )

    ic_ok = pf["post_ic_ratio"] >= min_ic
    ic_cushion_usd = exact_int_usd(pf["post_net_interest_usd"] - min_ic * base_m["scheduled_interest_ab_usd"], "ic_cushion")
    record(
        "NQ1-COV-IC",
        "coverage",
        ic_ok,
        f"{fmt_pct_from_ratio(pf['post_ic_ratio'])} ({fmt_frac(pf['post_ic_ratio'])})",
        f">= {fmt_pct_from_ratio(min_ic)}",
        f"{fmt_dec((pf['post_ic_ratio'] - min_ic) * BP_DENOM)} bp (USD {ic_cushion_usd:,})",
    )

    breached = [cid for cid, res in checks.items() if not res["pass"]]
    verdict = "CONTRACTUALLY_COMPLIANT" if not breached else "CONTRACTUALLY_INELIGIBLE"

    if verdict == "CONTRACTUALLY_COMPLIANT":
        cert_stmt = (
            f"HAVEN TRUSTEE CERTIFICATE: Proposal {proposal['proposal_id']} satisfies all "
            f"{len(checks)}/{len(checks)} binding North Quay 1 Indenture rules "
            f"(OC {fmt_pct_from_ratio(pf['post_oc_ratio'])}, IC {fmt_pct_from_ratio(pf['post_ic_ratio'])}). "
            "This certificate confirms contractual permissibility only; Haven expresses no opinion on "
            "manager economic desirability or originating-bank regulatory capital."
        )
    else:
        cert_stmt = (
            f"HAVEN TRUSTEE REFUSAL: Proposal {proposal['proposal_id']} breaches binding indenture "
            f"clause(s) {', '.join(breached)}. Settlement is contractually blocked regardless of "
            "economic attractiveness unless an executed, noteholder-consented amendment takes effect."
        )

    return {
        "perspective_role": "TRUSTEE_CONTRACTUAL_COMPLIANCE",
        "entity": pack["entities"]["trustee"]["name"],
        "authority_scope": "BINDING_CONTRACTUAL_ONLY",
        "governing_document": rules["governing_document"],
        "forbidden_considerations": list(HAVEN_FORBIDDEN_CONSIDERATIONS),
        "discount_obligation_haircut_applied": pf["is_discount_obligation"],
        "post_adjusted_collateral_usd": pf["post_adjusted_collateral_usd"],
        "post_oc_ratio_exact": fmt_frac(pf["post_oc_ratio"]),
        "post_oc_ratio_pct": fmt_pct_from_ratio(pf["post_oc_ratio"]),
        "post_oc_cushion_usd": oc_cushion_usd,
        "post_ic_ratio_exact": fmt_frac(pf["post_ic_ratio"]),
        "post_ic_ratio_pct": fmt_pct_from_ratio(pf["post_ic_ratio"]),
        "post_ic_cushion_usd": ic_cushion_usd,
        "post_was_bp": fmt_dec(pf["post_was_bp"]),
        "post_wal_years": fmt_dec(pf["post_wal_years"], 4),
        "post_warf": fmt_dec(pf["post_warf"]),
        "post_warr_bp": fmt_dec(pf["post_warr_bp"]),
        "binding_clause_count": len(checks),
        "binding_clauses_passed": len(checks) - len(breached),
        "binding_clause_results": checks,
        "breached_binding_clauses": breached,
        "verdict": verdict,
        "certificate_statement": cert_stmt,
    }


# ---------------------------------------------------------------------------
# Perspective 2: CEDAR BRIDGE — Collateral Manager Discretionary Judgement
# ---------------------------------------------------------------------------

def build_cedar_bridge_manager_view(
    pack: dict[str, Any],
    base_m: dict[str, Any],
    proposal: dict[str, Any],
    pf: dict[str, Any],
    haven_view: dict[str, Any],
) -> dict[str, Any]:
    pol = pack["manager_discretionary_policy"]
    b = pack["baseline"]
    rules = pack["binding_indenture_rules"]
    is_hold = proposal["is_hold_cash"]
    wacd_bp = base_m["weighted_avg_debt_cost_bp"]

    par = proposal["par_usd"]
    spread_bp = F(proposal["spread_bp"])
    pd_bp = F(proposal["annual_pd_bp"])
    rec_bp = F(proposal["recovery_bp"])
    lgd_bp = F(BP_DENOM) - rec_bp

    el_bp = (pd_bp * lgd_bp) / BP_DENOM
    ras_bp = F(0) if is_hold else (spread_bp - el_bp)
    all_in_ra_yield_bp = F(b["cash_yield_bp"]) if is_hold else (F(b["sofr_bp"]) + ras_bp)
    spread_over_debt_cost_bp = F(0) if is_hold else (all_in_ra_yield_bp - wacd_bp)

    stress_pd_bp = min(F(BP_DENOM), pd_bp * pol["stress_pd_multiplier"])
    stress_lgd_bp = min(F(BP_DENOM), lgd_bp + pol["stress_lgd_addon_bp"])
    stress_loss_bp = F(0) if is_hold else (stress_pd_bp * stress_lgd_bp) / BP_DENOM

    annual_el_usd_f = (F(par) * el_bp) / BP_DENOM
    net_ra_carry_delta_usd_f = F(pf["day1_equity_carry_delta_usd"]) - annual_el_usd_f

    # Single-asset stressed default OC impact
    stress_rec_bp = F(BP_DENOM) - stress_lgd_bp
    if is_hold:
        stressed_default_loss_usd_f = F(0)
    else:
        stressed_default_carry = (F(par) * stress_rec_bp) / BP_DENOM
        stressed_default_loss_usd_f = max(F(0), F(pf["asset_oc_carry_usd"]) - stressed_default_carry)
    stressed_adj_coll = F(pf["post_adjusted_collateral_usd"]) - stressed_default_loss_usd_f
    stressed_oc_ratio = stressed_adj_coll / base_m["covered_debt_ab_usd"]
    min_oc = F(rules["min_oc_bp"], BP_DENOM)
    stressed_oc_breach = stressed_oc_ratio < min_oc

    # Affiliate pricing transfer (positive means CLO overpays vs fair value)
    overprice_bp = proposal["purchase_price_bp"] - proposal["fair_value_price_bp"]
    affiliate_overpayment_usd = exact_int_usd(F(par * max(0, overprice_bp), BP_DENOM), "affiliate_overpayment_usd")

    sector_headroom_bp = F(rules["single_sector_cap_bp"]) - pf["post_sector_bp"]

    # Discretionary checks (explicitly separated from Haven's binding checks!)
    disc_checks: dict[str, dict[str, Any]] = {}
    if not is_hold:
        ras_ok = ras_bp >= F(pol["min_risk_adjusted_spread_bp"])
        disc_checks["CB-DISC-RAS"] = {
            "rule_id": "CB-DISC-RAS",
            "rule_text": pol["rules"]["CB-DISC-RAS"],
            "authority": "DISCRETIONARY_MANAGER_POLICY",
            "pass": ras_ok,
            "actual": f"{fmt_dec(ras_bp)} bp",
            "hurdle": f">= {pol['min_risk_adjusted_spread_bp']} bp",
            "slack": f"{fmt_dec(ras_bp - pol['min_risk_adjusted_spread_bp'])} bp",
        }

        debt_spread_ok = spread_over_debt_cost_bp >= F(pol["min_spread_over_debt_cost_bp"])
        disc_checks["CB-DISC-DEBT-SPREAD"] = {
            "rule_id": "CB-DISC-DEBT-SPREAD",
            "rule_text": pol["rules"]["CB-DISC-DEBT-SPREAD"],
            "authority": "DISCRETIONARY_MANAGER_POLICY",
            "pass": debt_spread_ok,
            "actual": f"{fmt_dec(spread_over_debt_cost_bp)} bp (all-in RA yield {fmt_dec(all_in_ra_yield_bp)} bp vs WACD {fmt_dec(wacd_bp)} bp)",
            "hurdle": f">= {pol['min_spread_over_debt_cost_bp']} bp",
            "slack": f"{fmt_dec(spread_over_debt_cost_bp)} bp",
        }

        tail_ok = stress_loss_bp <= F(pol["max_stress_loss_bp"])
        disc_checks["CB-DISC-TAIL"] = {
            "rule_id": "CB-DISC-TAIL",
            "rule_text": pol["rules"]["CB-DISC-TAIL"],
            "authority": "DISCRETIONARY_MANAGER_POLICY",
            "pass": tail_ok,
            "actual": f"{fmt_dec(stress_loss_bp)} bp (stressed default OC {fmt_pct_from_ratio(stressed_oc_ratio)})",
            "hurdle": f"<= {pol['max_stress_loss_bp']} bp",
            "slack": f"{fmt_dec(F(pol['max_stress_loss_bp']) - stress_loss_bp)} bp",
        }

        # Note: negative sector_headroom_bp is ALREADY a binding indenture breach (NQ1-CONC-SECTOR).
        # CB-DISC-HEADROOM strictly flags compliant trades that pin a sector cap with < 100 bp buffer.
        headroom_ok = (sector_headroom_bp < 0) or (sector_headroom_bp >= F(pol["min_sector_headroom_bp"]))
        disc_checks["CB-DISC-HEADROOM"] = {
            "rule_id": "CB-DISC-HEADROOM",
            "rule_text": pol["rules"]["CB-DISC-HEADROOM"],
            "authority": "DISCRETIONARY_MANAGER_POLICY",
            "pass": headroom_ok,
            "actual": (
                f"{fmt_dec(sector_headroom_bp)} bp (binding cap breach handled by Haven NQ1-CONC-SECTOR)"
                if sector_headroom_bp < 0
                else f"{fmt_dec(sector_headroom_bp)} bp"
            ),
            "hurdle": f">= {pol['min_sector_headroom_bp']} bp (when compliant)",
            "slack": f"{fmt_dec(sector_headroom_bp - pol['min_sector_headroom_bp'])} bp" if sector_headroom_bp >= 0 else "N/A_BINDING_BREACH",
        }

        aff_ok = (
            proposal["arms_length_price_verified"]
            and (overprice_bp <= pol["max_affiliate_overprice_bp"])
            and (not proposal["implicit_support_flag"])
        )
        disc_checks["CB-DISC-AFFILIATE-GOVERNANCE"] = {
            "rule_id": "CB-DISC-AFFILIATE-GOVERNANCE",
            "rule_text": pol["rules"]["CB-DISC-AFFILIATE-GOVERNANCE"],
            "authority": "DISCRETIONARY_MANAGER_POLICY",
            "pass": aff_ok,
            "actual": f"overprice={overprice_bp} bp (USD {affiliate_overpayment_usd:,}), arms_length={proposal['arms_length_price_verified']}, implicit_support={proposal['implicit_support_flag']}",
            "hurdle": "overprice <= 0 bp & arms_length=True & implicit_support=False",
            "slack": f"{-overprice_bp} bp",
        }

    objections = [rid for rid, res in disc_checks.items() if not res["pass"]]
    haven_compliant = haven_view["verdict"] == "CONTRACTUALLY_COMPLIANT"

    if is_hold:
        verdict = "HOLD_CASH_BENCHMARK"
    elif haven_compliant and not objections:
        verdict = "RECOMMEND_APPROVE"
    elif (not haven_compliant) and not objections:
        verdict = "ECONOMICALLY_ATTRACTIVE_BUT_CONTRACTUALLY_BLOCKED"
    elif haven_compliant and objections:
        verdict = "DECLINE_DISCRETIONARY"
    else:
        verdict = "DECLINE_BOTH"

    # Tranche attribution: who gains vs who bears risk
    agency_conflict_flag = (
        (not is_hold)
        and (pf["day1_equity_carry_delta_usd"] > 0)
        and (spread_over_debt_cost_bp < 0 or not disc_checks["CB-DISC-TAIL"]["pass"] or affiliate_overpayment_usd > 0)
    )
    if is_hold:
        who_gains = "Senior Class A & B (preserves USD 5.0m risk-free principal cash cushion)"
        who_bears_risk = "Subordinated Equity (bears cash-drag opportunity cost at 250 bp)"
    elif agency_conflict_flag and affiliate_overpayment_usd > 0:
        who_gains = f"Larch Originating Desk (captures USD {affiliate_overpayment_usd:,} off-market price transfer) & Day-1 Equity headline coupon"
        who_bears_risk = "CLO Subordinated Equity (immediate fair-value loss), Class B/A (zero industrials cap buffer), and Larch Capital Desk (CRE40 implicit-support clawback)"
    elif agency_conflict_flag:
        who_gains = f"Day-1 Subordinated Equity cash distributions (+USD {pf['day1_equity_carry_delta_usd']:,}/yr headline carry, +USD {pf['par_build_usd']:,} par build)"
        who_bears_risk = f"Class B & Class A Debt Holders + Long-Run Equity (absorbs {fmt_dec(el_bp)} bp/yr EL, {fmt_dec(spread_over_debt_cost_bp)} bp negative spread vs debt cost, and stressed default OC breach to {fmt_pct_from_ratio(stressed_oc_ratio)})"
    else:
        who_gains = f"Aligned across Equity (+USD {fmt_dec(net_ra_carry_delta_usd_f)}/yr net risk-adjusted carry) and Class A/B (WARF {fmt_dec(pf['post_warf'])}, high RAS {fmt_dec(ras_bp)} bp)"
        who_bears_risk = "Standard diversified first-lien credit risk within Cedar Bridge tail-loss budget"

    return {
        "perspective_role": "COLLATERAL_MANAGER_ECONOMIC_JUDGEMENT",
        "entity": pack["entities"]["manager"]["name"],
        "authority_scope": "DISCRETIONARY_JUDGEMENT_SEPARATED_FROM_BINDING",
        "policy_id": pol["policy_id"],
        "binding_override_permitted": False,
        "haven_binding_verdict_observed": haven_view["verdict"],
        "economics": {
            "gross_spread_bp": fmt_dec(spread_bp),
            "annual_pd_bp": fmt_dec(pd_bp),
            "lgd_bp": fmt_dec(lgd_bp),
            "expected_loss_bp_exact": fmt_frac(el_bp),
            "expected_loss_bp": fmt_dec(el_bp),
            "risk_adjusted_spread_bp_exact": fmt_frac(ras_bp),
            "risk_adjusted_spread_bp": fmt_dec(ras_bp),
            "all_in_risk_adjusted_yield_bp": fmt_dec(all_in_ra_yield_bp),
            "clo_weighted_avg_debt_cost_bp": fmt_dec(wacd_bp),
            "spread_over_debt_cost_bp": fmt_dec(spread_over_debt_cost_bp),
            "stress_loss_bp_exact": fmt_frac(stress_loss_bp),
            "stress_loss_bp": fmt_dec(stress_loss_bp),
            "stressed_single_default_loss_usd": fmt_dec(stressed_default_loss_usd_f),
            "stressed_single_default_oc_ratio_exact": fmt_frac(stressed_oc_ratio),
            "stressed_single_default_oc_pct": fmt_pct_from_ratio(stressed_oc_ratio),
            "stressed_single_default_oc_breach": stressed_oc_breach,
            "day1_equity_carry_delta_usd": pf["day1_equity_carry_delta_usd"],
            "annual_expected_loss_usd": fmt_dec(annual_el_usd_f),
            "net_risk_adjusted_carry_delta_usd": fmt_dec(net_ra_carry_delta_usd_f),
            "par_build_usd": pf["par_build_usd"],
            "affiliate_overpayment_usd": affiliate_overpayment_usd,
        },
        "tranche_attribution": {
            "who_gains": who_gains,
            "who_bears_risk": who_bears_risk,
            "agency_conflict_flag": agency_conflict_flag,
        },
        "discretionary_policy_results": disc_checks,
        "discretionary_objections": objections,
        "verdict": verdict,
    }


# ---------------------------------------------------------------------------
# Perspective 3: LARCH — Originating Bank Retained-Risk & CRE40 Non-Inference
# ---------------------------------------------------------------------------

def build_larch_originator_view(
    pack: dict[str, Any],
    proposal: dict[str, Any],
    haven_view: dict[str, Any],
    manager_view: dict[str, Any],
) -> dict[str, Any]:
    orig = pack["originator_capital_perimeter"]
    el_bp = F(manager_view["economics"]["expected_loss_bp_exact"])
    par = proposal["par_usd"]

    # Larch's 5% vertical strip directly shares 5% of pool credit expected loss
    vert_share = F(orig["vertical_retention_bp"], BP_DENOM)
    larch_5pct_el_usd_f = (F(par) * el_bp * vert_share) / BP_DENOM

    cre40_flags: list[str] = []
    if proposal["implicit_support_flag"]:
        cre40_flags.append("CRE40.24_IMPLICIT_SUPPORT_RISK")
    if proposal["originator_affiliated_source"] and not proposal["arms_length_price_verified"]:
        cre40_flags.append("CRE40.24_ARMS_LENGTH_BREACH")

    if cre40_flags:
        capital_status = "CAPITAL_RELIEF_COMPROMISED_IMPLICIT_SUPPORT"
        capital_warning = (
            f"CRITICAL CRE40.24 WARNING: Proposal {proposal['proposal_id']} triggers "
            f"{', '.join(cre40_flags)}. Even though Haven's trustee verdict is "
            f"{haven_view['verdict']}, executing an off-market originator-affiliated transfer "
            "or implicit repurchase arrangement risks disqualifying Basel CRE40.24 risk transfer "
            f"and reverting Larch's North Quay 1 RWA to USD {orig['pre_securitisation_rwa_usd']:,} "
            f"(forfeiting USD {orig['illustrative_cre40_relief_usd']:,} of illustrative RWA relief)."
        )
    else:
        capital_status = "NON_INFERENCE_CONFIRMED"
        capital_warning = (
            f"Proposal {proposal['proposal_id']} introduces no originator implicit-support flag "
            f"(Haven verdict: {haven_view['verdict']}). However, Larch strictly refuses to infer "
            "any bank-level Basel CRE40.24 capital relief from Haven's trustee compliance certificate; "
            "independent legal true-sale, quantitative SRT, and supervisory reviews remain mandatory."
        )

    return {
        "perspective_role": "ORIGINATING_BANK_CAPITAL_AND_RETAINED_RISK",
        "entity": pack["entities"]["originator"]["name"],
        "authority_scope": "BANK_REGULATORY_PERIMETER_CRE40",
        "structure_id": orig["structure_id"],
        "reporting_ccy": orig["reporting_ccy"],
        "can_infer_capital_relief_from_trustee_pass": False,
        "recognized_relief_from_trustee_certificate_usd": 0,
        "retained_perimeter": {
            "funded_vertical_strip_usd": orig["funded_vertical_strip_usd"],
            "off_tranche_liquidity_facility_usd": orig["off_tranche_liquidity_facility_usd"],
            "off_tranche_rep_warranty_usd": orig["off_tranche_rep_warranty_usd"],
            "total_retained_economic_usd": orig["total_retained_economic_usd"],
            "off_tranche_absent_from_trustee_usd": orig["off_tranche_absent_from_trustee_usd"],
        },
        "rwa_boundary": {
            "unsecuritised_fallback_rwa_usd": orig["pre_securitisation_rwa_usd"],
            "illustrative_cre40_proven_rwa_usd": orig["illustrative_cre40_proven_rwa_usd"],
            "illustrative_rwa_relief_at_risk_usd": orig["illustrative_cre40_relief_usd"],
            "rwa_relief_proven_by_deal_tests_alone_usd": 0,
        },
        "larch_vertical_5pct_el_share_usd": fmt_dec(larch_5pct_el_usd_f),
        "originator_affiliated_source": proposal["originator_affiliated_source"],
        "implicit_support_flag": proposal["implicit_support_flag"],
        "cre40_flags": cre40_flags,
        "capital_status": capital_status,
        "cre40_non_inference_statement": CRE40_NON_INFERENCE_ATTESTATION,
        "capital_assessment_note": capital_warning,
        "basel_citations": list(orig["basel_citations"]),
    }


# ---------------------------------------------------------------------------
# Committee synthesis & perspective-separation invariant validator
# ---------------------------------------------------------------------------

def synthesize_committee_disposition(
    proposal: dict[str, Any],
    haven_view: dict[str, Any],
    manager_view: dict[str, Any],
    larch_view: dict[str, Any],
) -> tuple[str, str]:
    if proposal["is_hold_cash"]:
        return (
            "BENCHMARK_HOLD_CASH",
            "Zero-trade baseline preserving USD 5,000,000 cleared principal cash at 250 bp.",
        )

    haven_ok = haven_view["verdict"] == "CONTRACTUALLY_COMPLIANT"
    mgr_ok = len(manager_view["discretionary_objections"]) == 0
    larch_ok = larch_view["capital_status"] == "NON_INFERENCE_CONFIRMED"

    if not haven_ok and mgr_ok:
        return (
            "REJECTED_BINDING_INELIGIBLE",
            "Economically strong under Cedar Bridge metrics, but strictly blocked by Haven binding indenture clause(s): "
            + ", ".join(haven_view["breached_binding_clauses"])
            + ". Discretionary preference cannot override binding contract rules.",
        )
    if not haven_ok and not mgr_ok:
        return (
            "REJECTED_BINDING_AND_DISCRETIONARY",
            "Fails both Haven binding clauses ("
            + ", ".join(haven_view["breached_binding_clauses"])
            + ") and Cedar Bridge discretionary thresholds ("
            + ", ".join(manager_view["discretionary_objections"])
            + ").",
        )
    if haven_ok and not larch_ok:
        return (
            "BLOCKED_ORIGINATOR_CAPITAL_AND_GOVERNANCE",
            "Passes Haven SPV indenture tests, but blocked by Larch Basel CRE40.24 implicit-support/arm's-length flags ("
            + ", ".join(larch_view["cre40_flags"])
            + ") and Cedar Bridge governance/headroom objections ("
            + ", ".join(manager_view["discretionary_objections"])
            + ").",
        )
    if haven_ok and not mgr_ok:
        return (
            "DECLINED_DISCRETIONARY_RISK",
            "100% contractually compliant under Haven's certificate, but declined by Cedar Bridge on discretionary "
            "expected-loss and tail-risk grounds ("
            + ", ".join(manager_view["discretionary_objections"])
            + "). Compliance is necessary but never sufficient.",
        )
    return (
        "APPROVED_FOR_EXECUTION",
        "Passes all 14 Haven binding indenture clauses, meets every Cedar Bridge risk-adjusted spread and tail-risk "
        "hurdle, and triggers no Larch CRE40 implicit-support flag (with explicit Basel CRE40 non-inference retained).",
    )


def verify_perspective_separation(entry: dict[str, Any]) -> None:
    """Enforce strict architectural separation across Haven, Cedar Bridge, and Larch views."""
    hv = entry["haven_trustee_view"]
    cb = entry["cedar_bridge_manager_view"]
    la = entry["larch_originator_view"]
    disp = entry["committee_disposition"]

    # 1. Haven must ONLY evaluate binding NQ1-* rules — zero CB-DISC-* or CRE40-* leakage
    if hv["authority_scope"] != "BINDING_CONTRACTUAL_ONLY":
        raise AssertionError("Haven authority_scope corrupted")
    for cid in hv["binding_clause_results"]:
        if not cid.startswith("NQ1-"):
            raise AssertionError(f"Non-binding clause leaked into Haven view: {cid}")
    if any(k in hv for k in ("expected_loss_bp", "risk_adjusted_spread_bp", "cre40_flags", "discretionary_objections")):
        raise AssertionError("Discretionary or bank-capital field leaked into Haven view")

    # 2. Cedar Bridge must ONLY list CB-DISC-* rules in discretionary_objections and never override Haven
    if cb["binding_override_permitted"] is not False:
        raise AssertionError("Cedar Bridge must never be permitted to override binding clauses")
    for rid in cb["discretionary_objections"]:
        if not rid.startswith("CB-DISC-"):
            raise AssertionError(f"Non-discretionary code leaked into Cedar Bridge objections: {rid}")

    # 3. Larch must ALWAYS enforce Basel CRE40 non-inference from trustee pass
    if la["can_infer_capital_relief_from_trustee_pass"] is not False:
        raise AssertionError("Larch must NEVER infer capital relief from a passing trustee certificate")
    if la["recognized_relief_from_trustee_certificate_usd"] != 0:
        raise AssertionError("Larch recognized_relief_from_trustee_certificate_usd must always be 0")
    if la["rwa_boundary"]["rwa_relief_proven_by_deal_tests_alone_usd"] != 0:
        raise AssertionError("Larch rwa_relief_proven_by_deal_tests_alone_usd must always be 0")

    # 4. Committee governance guardrails
    if hv["verdict"] == "CONTRACTUALLY_INELIGIBLE" and disp == "APPROVED_FOR_EXECUTION":
        raise AssertionError("Committee illegally approved a contractually ineligible proposal")
    if la["capital_status"] == "CAPITAL_RELIEF_COMPROMISED_IMPLICIT_SUPPORT" and disp == "APPROVED_FOR_EXECUTION":
        raise AssertionError("Committee illegally approved a proposal with CRE40 implicit-support flag")
    if cb["verdict"] in ("DECLINE_DISCRETIONARY", "DECLINE_BOTH") and disp == "APPROVED_FOR_EXECUTION":
        raise AssertionError("Committee illegally approved a manager-declined proposal")


# ---------------------------------------------------------------------------
# Full Investment Committee Pack generator & evidence writers
# ---------------------------------------------------------------------------

def evaluate_proposal(pack: dict[str, Any], base_m: dict[str, Any], proposal: dict[str, Any]) -> dict[str, Any]:
    pf = compute_pro_forma_mechanics(pack, base_m, proposal)
    haven_view = build_haven_trustee_view(pack, base_m, proposal, pf)
    manager_view = build_cedar_bridge_manager_view(pack, base_m, proposal, pf, haven_view)
    larch_view = build_larch_originator_view(pack, proposal, haven_view, manager_view)
    disposition, summary = synthesize_committee_disposition(proposal, haven_view, manager_view, larch_view)

    entry = {
        "proposal_id": proposal["proposal_id"],
        "label": proposal["label"],
        "is_hold_cash": proposal["is_hold_cash"],
        "obligor_name": proposal["obligor_name"],
        "sector": proposal["sector"],
        "par_usd": proposal["par_usd"],
        "purchase_price_bp": proposal["purchase_price_bp"],
        "purchase_cost_usd": pf["purchase_cost_usd"],
        "haven_trustee_view": haven_view,
        "cedar_bridge_manager_view": manager_view,
        "larch_originator_view": larch_view,
        "committee_disposition": disposition,
        "committee_summary": summary,
    }
    verify_perspective_separation(entry)
    return entry


def generate_committee_pack(pack_path: Path | None = None) -> dict[str, Any]:
    pack = load_pack(pack_path)
    base_m = compute_baseline_metrics(pack)

    evaluations = [evaluate_proposal(pack, base_m, p) for p in pack["proposals"]]

    # Verify both sides of the Chapter 29 acceptance challenge are explicitly demonstrated
    challenge_a_ids = [
        e["proposal_id"]
        for e in evaluations
        if e["haven_trustee_view"]["verdict"] == "CONTRACTUALLY_INELIGIBLE"
        and e["cedar_bridge_manager_view"]["verdict"] == "ECONOMICALLY_ATTRACTIVE_BUT_CONTRACTUALLY_BLOCKED"
    ]
    challenge_b_ids = [
        e["proposal_id"]
        for e in evaluations
        if e["haven_trustee_view"]["verdict"] == "CONTRACTUALLY_COMPLIANT"
        and e["committee_disposition"] == "DECLINED_DISCRETIONARY_RISK"
    ]
    approved_ids = [e["proposal_id"] for e in evaluations if e["committee_disposition"] == "APPROVED_FOR_EXECUTION"]
    cre40_blocked_ids = [
        e["proposal_id"]
        for e in evaluations
        if e["larch_originator_view"]["capital_status"] == "CAPITAL_RELIEF_COMPROMISED_IMPLICIT_SUPPORT"
    ]

    result: dict[str, Any] = {
        "metadata": pack["metadata"],
        "entities": pack["entities"],
        "baseline_summary": {
            "existing_performing_par_usd": base_m["existing_performing_par_usd"],
            "cleared_principal_cash_usd": base_m["cleared_principal_cash_usd"],
            "adjusted_collateral_usd": base_m["adjusted_collateral_usd"],
            "covered_debt_ab_usd": base_m["covered_debt_ab_usd"],
            "scheduled_interest_ab_usd": base_m["scheduled_interest_ab_usd"],
            "weighted_avg_debt_cost_bp_exact": fmt_frac(base_m["weighted_avg_debt_cost_bp"]),
            "weighted_avg_debt_cost_bp": fmt_dec(base_m["weighted_avg_debt_cost_bp"]),
            "baseline_oc_ratio_exact": fmt_frac(base_m["baseline_oc_ratio"]),
            "baseline_oc_ratio_pct": fmt_pct_from_ratio(base_m["baseline_oc_ratio"]),
            "baseline_ic_ratio_exact": fmt_frac(base_m["baseline_ic_ratio"]),
            "baseline_ic_ratio_pct": fmt_pct_from_ratio(base_m["baseline_ic_ratio"]),
            "baseline_equity_excess_interest_usd": base_m["baseline_equity_excess_interest_usd"],
        },
        "acceptance_challenge_matrix": {
            "approved_for_execution": approved_ids,
            "challenge_a_strong_economics_rejected_binding": challenge_a_ids,
            "challenge_b_compliant_declined_discretionary": challenge_b_ids,
            "originator_cre40_implicit_support_blocked": cre40_blocked_ids,
            "all_larch_views_enforce_cre40_non_inference": all(
                e["larch_originator_view"]["can_infer_capital_relief_from_trustee_pass"] is False
                for e in evaluations
            ),
            "all_views_strictly_separated": True,
        },
        "proposals": evaluations,
    }
    result["pack_hash"] = canonical_sha256(result)
    return result


def build_key_rows(pack_result: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for e in pack_result["proposals"]:
        hv = e["haven_trustee_view"]
        cb = e["cedar_bridge_manager_view"]
        la = e["larch_originator_view"]
        rows.append(
            {
                "proposal_id": e["proposal_id"],
                "post_oc_ratio": hv["post_oc_ratio_exact"],
                "post_ic_ratio": hv["post_ic_ratio_exact"],
                "haven_verdict": hv["verdict"],
                "binding_breaches": ";".join(hv["breached_binding_clauses"]) if hv["breached_binding_clauses"] else "NONE",
                "expected_loss_bp": cb["economics"]["expected_loss_bp"],
                "risk_adjusted_spread_bp": cb["economics"]["risk_adjusted_spread_bp"],
                "stress_loss_bp": cb["economics"]["stress_loss_bp"],
                "day1_equity_carry_delta_usd": cb["economics"]["day1_equity_carry_delta_usd"],
                "cedar_bridge_verdict": cb["verdict"],
                "discretionary_objections": (
                    ";".join(cb["discretionary_objections"]) if cb["discretionary_objections"] else "NONE"
                ),
                "larch_retained_usd": la["retained_perimeter"]["total_retained_economic_usd"],
                "larch_can_infer_relief": str(la["can_infer_capital_relief_from_trustee_pass"]).lower(),
                "larch_capital_status": la["capital_status"],
                "committee_disposition": e["committee_disposition"],
            }
        )
    return rows


def write_evidence(pack_result: dict[str, Any], evidence_dir: Path | None = None) -> tuple[Path, Path]:
    out_dir = evidence_dir or EVIDENCE_DIR
    out_dir.mkdir(parents=True, exist_ok=True)

    json_path = out_dir / "committee29.json"
    json_path.write_text(json.dumps(pack_result, indent=2) + "\n", encoding="utf-8")

    csv_path = out_dir / "c29-key.csv"
    rows = build_key_rows(pack_result)
    with csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(KEY_CSV_COLUMNS))
        writer.writeheader()
        writer.writerows(rows)

    return json_path, csv_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Chapter 29 Investment Committee Three-Perspective Pack Generator")
    parser.add_argument("--pack", type=Path, default=C29_DIR / "pack.json", help="Path to pack.json fixture")
    parser.add_argument("--write-evidence", action="store_true", help="Write evidence/committee29.json and c29-key.csv")
    args = parser.parse_args()

    res = generate_committee_pack(args.pack)
    if args.write_evidence:
        jp, cp = write_evidence(res)
        print(f"Wrote {jp} and {cp}")
    print(f"Chapter 29 Pack Hash: {res['pack_hash']}")
    print(f"Approved            : {res['acceptance_challenge_matrix']['approved_for_execution']}")
    print(f"Challenge A (Bind)  : {res['acceptance_challenge_matrix']['challenge_a_strong_economics_rejected_binding']}")
    print(f"Challenge B (Disc)  : {res['acceptance_challenge_matrix']['challenge_b_compliant_declined_discretionary']}")
    print(f"Larch CRE40 Blocked : {res['acceptance_challenge_matrix']['originator_cre40_implicit_support_blocked']}")


if __name__ == "__main__":
    main()
