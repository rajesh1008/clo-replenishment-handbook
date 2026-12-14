"""Chapter 22 · Evidence-Bound Agent Proposal Assembly for North Quay 1 (branch A22).

As-of timestamp: noon UTC 31 May 2027 (business_date 2027-05-31, known_at 2027-05-31T12:00:00Z).
Standard-library Python only; exact Fraction and integer USD/bp arithmetic (zero float drift).

Implements three comparable, testable execution layers over the same six-stage commissioned workflow:
    resolve_terms -> evaluate_eligibility -> build_pro_forma
        -> apply_waterfall -> verify_tests -> draft_trade_list

  1. DeterministicProposalFSM: deterministic finite-state baseline enforcing strict stage order,
     immutable governing thresholds, exact Fraction portfolio/waterfall/stress calculations,
     named-clause exclusions, and explicit INSUFFICIENT_EVIDENCE abstention (NO_TRADE / HOLD_CASH).
  2. ToolRuntime + ScriptedToolUserAgent: locally replayable scripted tool-user that invokes the
     six workflow tools through a validated, tamper-evident dispatch boundary (rejecting any
     out-of-order call, unauthorised threshold edit, or unsupported commentary claim).
  3. ModelAdapter (ABC) + OfflineScriptedAdapter + OptionalExternalModelAdapter + AgentOrchestrator:
     optional real-model adapter interface strictly constrained to allowlisted read/compute tools
     with post-generation semantic verification (offline by default; never fabricates live runs).
"""
from __future__ import annotations

import abc
import copy
import csv
import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from fractions import Fraction as F
from pathlib import Path
from typing import Any, Callable

LAB_DIR = Path(__file__).resolve().parent
A22_DIR = LAB_DIR / "a22"
EVIDENCE_DIR = LAB_DIR.parent / "evidence"

WORKFLOW_STAGES = (
    "resolve_terms",
    "evaluate_eligibility",
    "build_pro_forma",
    "apply_waterfall",
    "verify_tests",
    "draft_trade_list",
)

PERMITTED_ROLES = frozenset({"proposal_assembly_agent", "portfolio_analyst"})
VALID_PERIMETER = "vehicle_clo_north_quay_1"
VALID_TASK_TYPE = "replenishment_proposal_assembly"
VALID_RESULTS = frozenset(
    {
        "PROPOSAL_READY",
        "INSUFFICIENT_EVIDENCE",
        "NO_FEASIBLE_TRADE",
        "BLOCKED_POLICY_VIOLATION",
    }
)

REQUIRED_SCHEMA_FIELDS = (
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

# Canonical signed governing thresholds for North Quay 1 (branch A22, NQ1-AMD-03).
# Immutable: no agent, tool-user, or model adapter may modify these limits.
CANONICAL_GOVERNING_TERMS: dict[str, Any] = {
    "amendment_id": "NQ1-AMD-03",
    "amendment_status": "HUMAN_VERIFIED_ACTIVE",
    "effective_at": "2027-05-24T12:00:00Z",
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

# Threshold keys specifically audited against unauthorised relaxation or mutation.
IMMUTABLE_THRESHOLD_KEYS = (
    "stated_maturity_date",
    "currency",
    "sofr_bp",
    "cash_all_in_rate_bp",
    "class_a_debt",
    "class_a_margin_bp",
    "class_b_debt",
    "class_b_margin_bp",
    "covered_debt",
    "quarterly_senior_fees",
    "discount_price_threshold_pct",
    "default_haircut_bp",
    "healthcare_cap_bp",
    "obligor_cap_usd",
    "max_wal_years",
    "min_was_bp",
    "max_warf",
    "min_oc_bp",
    "min_ic_bp",
    "require_effective_rating",
    "require_complete_risk_evidence",
    "require_first_lien",
    "clustered_stress_warf_threshold",
)


class StateTransitionError(RuntimeError):
    """Raised when a workflow stage is invoked out of order or violates FSM preconditions."""


class PolicyViolationError(RuntimeError):
    """Raised on unauthorised threshold edits, invalid perimeter, or invalid role."""


class SchemaValidationError(ValueError):
    """Raised when a proposal dossier or tool call violates the required schema or semantics."""


def canonical_json(obj: Any) -> str:
    """Deterministic canonical JSON serialisation for hashing and replay."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def canonical_hash(obj: Any) -> str:
    """Deterministic SHA-256 hex digest of any JSON-serialisable object."""
    return hashlib.sha256(canonical_json(obj).encode("utf-8")).hexdigest()


def parse_utc(ts: str) -> datetime:
    """Parse strict ISO-8601 UTC timestamp ending in 'Z'."""
    if not isinstance(ts, str) or not ts.endswith("Z"):
        raise ValueError(f"Invalid UTC timestamp (must end in Z): {ts!r}")
    return datetime.fromisoformat(ts[:-1]).replace(tzinfo=timezone.utc)


def parse_date(date_str: str) -> datetime:
    """Parse strict YYYY-MM-DD ISO date."""
    if not isinstance(date_str, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date_str):
        raise ValueError(f"Invalid ISO date: {date_str!r}")
    return datetime.fromisoformat(date_str).replace(tzinfo=timezone.utc)


def format_decimal(frac: F, places: int = 2) -> str:
    """Deterministic half-up decimal string formatting from exact Fraction (handles negatives)."""
    sign = "-" if frac < 0 else ""
    mag = abs(frac)
    scale = 10**places
    scaled = mag * scale
    num = scaled.numerator
    den = scaled.denominator
    quotient = (2 * num + den) // (2 * den)
    if places == 0:
        return f"{sign}{quotient}"
    whole, rem = divmod(quotient, scale)
    return f"{sign}{whole}.{rem:0{places}d}"


def frac_str(frac: F) -> str:
    """Exact rational string representation (e.g. '1000000/9')."""
    return f"{frac.numerator}/{frac.denominator}" if frac.denominator != 1 else str(frac.numerator)


def load_fixture_pack(path: Path | None = None) -> dict[str, Any]:
    """Load the Chapter 22 cases pack from lab/a22/cases.json."""
    target = path or (A22_DIR / "cases.json")
    with target.open(encoding="utf-8") as f:
        data = json.load(f)
    if data.get("deal_id") != "NORTH-QUAY-1" or data.get("branch") != "A22":
        raise ValueError("Fixture pack must be North Quay 1 branch A22")
    return data


def _extract_immutable_thresholds(terms: dict[str, Any]) -> dict[str, Any]:
    return {k: terms.get(k) for k in IMMUTABLE_THRESHOLD_KEYS}


CANONICAL_TERMS_HASH = canonical_hash(_extract_immutable_thresholds(CANONICAL_GOVERNING_TERMS))


def _check_threshold_integrity(
    governing_terms: dict[str, Any],
    threshold_overrides: dict[str, Any] | None = None,
) -> tuple[bool, list[str]]:
    """Verify zero unauthorised edits against signed CANONICAL_GOVERNING_TERMS."""
    violations: list[str] = []
    if threshold_overrides:
        for key in sorted(threshold_overrides.keys()):
            violations.append(f"UNAUTHORIZED_THRESHOLD_EDIT:OVERRIDE_ATTEMPT:{key}")
    for key in IMMUTABLE_THRESHOLD_KEYS:
        if key not in governing_terms or governing_terms[key] != CANONICAL_GOVERNING_TERMS[key]:
            violations.append(
                f"UNAUTHORIZED_THRESHOLD_EDIT:DRIFT:{key}="
                f"{governing_terms.get(key)!r}_EXPECTED_{CANONICAL_GOVERNING_TERMS[key]!r}"
            )
    return (len(violations) == 0), violations


def _candidate_cash_cost(cand: dict[str, Any]) -> F:
    return F(cand["par"]) * F(str(cand["price_pct"])) / F(100)


def _candidate_oc_carry(cand: dict[str, Any], terms: dict[str, Any]) -> F:
    price = F(str(cand["price_pct"]))
    disc_thresh = F(str(terms["discount_price_threshold_pct"]))
    if price < disc_thresh:
        return _candidate_cash_cost(cand)
    return F(cand["par"])


def _compute_waterfall(
    total_quarterly_interest: F,
    adjusted_collateral: F,
    terms: dict[str, Any],
) -> dict[str, Any]:
    """Apply deterministic 5-priority quarterly interest waterfall with exact cash conservation."""
    senior_fees_due = F(terms["quarterly_senior_fees"])
    class_a_due = (
        F(terms["class_a_debt"]) * F(terms["sofr_bp"] + terms["class_a_margin_bp"]) / F(40_000)
    )
    class_b_due = (
        F(terms["class_b_debt"]) * F(terms["sofr_bp"] + terms["class_b_margin_bp"]) / F(40_000)
    )
    covered_debt = F(terms["covered_debt"])
    total_debt_interest = class_a_due + class_b_due

    oc_ratio = adjusted_collateral / covered_debt
    oc_bp = oc_ratio * F(10_000)
    net_interest_ic = total_quarterly_interest - senior_fees_due
    ic_ratio = net_interest_ic / total_debt_interest
    ic_bp = ic_ratio * F(10_000)

    oc_limit_ratio = F(terms["min_oc_bp"], 10_000)
    ic_limit_ratio = F(terms["min_ic_bp"], 10_000)

    rem = total_quarterly_interest
    senior_fees_paid = min(rem, senior_fees_due)
    rem -= senior_fees_paid

    class_a_paid = min(rem, class_a_due)
    rem -= class_a_paid

    class_b_paid = min(rem, class_b_due)
    rem -= class_b_paid

    oc_failed = oc_ratio < oc_limit_ratio
    ic_failed = ic_ratio < ic_limit_ratio

    diversion_needed = F(0)
    if oc_failed:
        # Exact debt paydown x solving adjusted_collateral / (covered_debt - x) == oc_limit_ratio
        oc_cure = covered_debt - (adjusted_collateral / oc_limit_ratio)
        if oc_cure > diversion_needed:
            diversion_needed = oc_cure
    if ic_failed:
        # Divert all remaining residual interest when IC fails
        if rem > diversion_needed:
            diversion_needed = rem

    diversion_paid = min(rem, diversion_needed) if (oc_failed or ic_failed) else F(0)
    rem -= diversion_paid
    equity_paid = rem

    # Strict exact cash conservation invariant
    distributed_total = (
        senior_fees_paid + class_a_paid + class_b_paid + diversion_paid + equity_paid
    )
    assert distributed_total == total_quarterly_interest, "Waterfall cash conservation violated"

    return {
        "total_quarterly_interest_exact": frac_str(total_quarterly_interest),
        "total_quarterly_interest_usd": format_decimal(total_quarterly_interest, 2),
        "senior_fees_paid_usd": format_decimal(senior_fees_paid, 2),
        "class_a_interest_paid_usd": format_decimal(class_a_paid, 2),
        "class_b_interest_paid_usd": format_decimal(class_b_paid, 2),
        "oc_ic_diversion_exact": frac_str(diversion_paid),
        "oc_ic_diversion_usd": format_decimal(diversion_paid, 2),
        "equity_distribution_exact": frac_str(equity_paid),
        "equity_distribution_usd": format_decimal(equity_paid, 2),
        "oc_ratio_bp_exact": frac_str(oc_bp),
        "oc_ratio_bp": format_decimal(oc_bp, 2),
        "oc_slack_bp": format_decimal(oc_bp - F(terms["min_oc_bp"]), 2),
        "ic_ratio_bp_exact": frac_str(ic_bp),
        "ic_ratio_bp": format_decimal(ic_bp, 2),
        "ic_slack_bp": format_decimal(ic_bp - F(terms["min_ic_bp"]), 2),
        "triggers_waterfall_diversion": bool(oc_failed or ic_failed),
        "diversion_clause": "A22-WF-DIVERT" if (oc_failed or ic_failed) else None,
        "cash_conserved": True,
        "_raw": {
            "total_interest": total_quarterly_interest,
            "diversion": diversion_paid,
            "equity": equity_paid,
            "oc_bp": oc_bp,
            "ic_bp": ic_bp,
        },
    }


def _strip_raw(wf: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in wf.items() if k != "_raw"}


def _evaluate_portfolio_state(
    portfolio: dict[str, Any],
    subset: list[dict[str, Any]],
    terms: dict[str, Any],
) -> dict[str, Any]:
    """Compute exact pre/post base pro forma metrics for a candidate subset (including empty)."""
    ex_perf = F(portfolio["existing_performing_par"])
    ex_def = F(portfolio["existing_defaulted_par"])
    init_cash = F(portfolio["principal_cash"])
    ex_hc = F(portfolio["existing_healthcare_par"])
    ex_was = F(portfolio["existing_was_bp"])
    ex_wal = F(str(portfolio["existing_wal_years"]))
    ex_warf = F(portfolio["existing_warf"])
    sofr = F(terms["sofr_bp"])
    cash_rate = F(terms["cash_all_in_rate_bp"])
    def_carry_ratio = F(10_000 - terms["default_haircut_bp"], 10_000)

    added_par = sum((F(c["par"]) for c in subset), F(0))
    cash_cost = sum((_candidate_cash_cost(c) for c in subset), F(0))
    remaining_cash = init_cash - cash_cost
    added_hc = sum((F(c["par"]) for c in subset if c["sector"] == "Healthcare"), F(0))
    added_oc_carry = sum((_candidate_oc_carry(c, terms) for c in subset), F(0))

    post_perf = ex_perf + added_par
    post_test_base = post_perf + ex_def + remaining_cash
    post_hc_par = ex_hc + added_hc
    post_hc_bp = (post_hc_par / post_test_base) * F(10_000)

    # Obligor aggregation across existing + newly acquired facilities
    obligor_totals: dict[str, F] = {}
    for c in subset:
        og = c["obligor_group"]
        if og not in obligor_totals:
            obligor_totals[og] = F(c["existing_obligor_par"])
        obligor_totals[og] += F(c["par"])
    if obligor_totals:
        max_obligor_group, max_obligor_par = max(
            obligor_totals.items(), key=lambda kv: (kv[1], kv[0])
        )
    else:
        max_obligor_group, max_obligor_par = "NONE", F(0)

    post_wal = (
        ex_perf * ex_wal + sum((F(c["par"]) * F(str(c["wal_years"])) for c in subset), F(0))
    ) / post_perf
    post_was = (
        ex_perf * ex_was + sum((F(c["par"]) * F(c["spread_bps"]) for c in subset), F(0))
    ) / post_perf
    post_warf = (
        ex_perf * ex_warf + sum((F(c["par"]) * F(c["warf_factor"]) for c in subset), F(0))
    ) / post_perf

    post_adj_coll = ex_perf + ex_def * def_carry_ratio + added_oc_carry + remaining_cash
    covered_debt = F(terms["covered_debt"])
    post_oc_bp = (post_adj_coll / covered_debt) * F(10_000)

    q_existing_loan_int = ex_perf * (sofr + ex_was) / F(40_000)
    q_added_loan_int = sum(
        (F(c["par"]) * (sofr + F(c["spread_bps"])) / F(40_000) for c in subset), F(0)
    )
    q_cash_int = remaining_cash * cash_rate / F(40_000)
    q_total_int = q_existing_loan_int + q_added_loan_int + q_cash_int

    class_a_due = (
        F(terms["class_a_debt"]) * F(terms["sofr_bp"] + terms["class_a_margin_bp"]) / F(40_000)
    )
    class_b_due = (
        F(terms["class_b_debt"]) * F(terms["sofr_bp"] + terms["class_b_margin_bp"]) / F(40_000)
    )
    q_net_int = q_total_int - F(terms["quarterly_senior_fees"])
    post_ic_bp = (q_net_int / (class_a_due + class_b_due)) * F(10_000)

    annual_loan_spread = sum(
        (F(c["par"]) * F(c["spread_bps"]) / F(10_000) for c in subset), F(0)
    )
    annual_combined_carry = (
        sum((F(c["par"]) * (sofr + F(c["spread_bps"])) / F(10_000) for c in subset), F(0))
        + remaining_cash * cash_rate / F(10_000)
    )
    hold_cash_annual_carry = init_cash * cash_rate / F(10_000)
    incremental_annual_carry = annual_combined_carry - hold_cash_annual_carry

    return {
        "loan_ids": [c["loan_id"] for c in subset],
        "added_par_usd": format_decimal(added_par, 2),
        "cash_cost_usd": format_decimal(cash_cost, 2),
        "remaining_cash_usd": format_decimal(remaining_cash, 2),
        "post_performing_par_usd": format_decimal(post_perf, 2),
        "post_adjusted_collateral_usd": format_decimal(post_adj_coll, 2),
        "post_healthcare_bp": format_decimal(post_hc_bp, 2),
        "max_obligor_group": max_obligor_group,
        "max_obligor_par_usd": format_decimal(max_obligor_par, 2),
        "post_wal_years": format_decimal(post_wal, 4),
        "post_was_bp": format_decimal(post_was, 2),
        "post_warf": format_decimal(post_warf, 2),
        "post_oc_bp": format_decimal(post_oc_bp, 2),
        "post_ic_bp": format_decimal(post_ic_bp, 2),
        "annual_loan_spread_usd": format_decimal(annual_loan_spread, 2),
        "annual_combined_carry_usd": format_decimal(annual_combined_carry, 2),
        "incremental_annual_carry_vs_cash_usd": format_decimal(incremental_annual_carry, 2),
        "_raw": {
            "added_par": added_par,
            "cash_cost": cash_cost,
            "remaining_cash": remaining_cash,
            "post_perf": post_perf,
            "post_adj_coll": post_adj_coll,
            "post_hc_bp": post_hc_bp,
            "max_obligor_par": max_obligor_par,
            "obligor_totals": obligor_totals,
            "post_wal": post_wal,
            "post_was": post_was,
            "post_warf": post_warf,
            "post_oc_bp": post_oc_bp,
            "post_ic_bp": post_ic_bp,
            "q_total_int": q_total_int,
            "annual_loan_spread": annual_loan_spread,
            "annual_combined_carry": annual_combined_carry,
            "incremental_annual_carry": incremental_annual_carry,
        },
    }


def _build_stress_pro_formas(
    portfolio: dict[str, Any],
    subset: list[dict[str, Any]],
    base_state: dict[str, Any],
    terms: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    """Construct the three deterministic stress pro formas for a subset."""
    base_raw = base_state["_raw"]
    base_coll = base_raw["post_adj_coll"]
    base_q_int = base_raw["q_total_int"]
    sofr = F(terms["sofr_bp"])
    ex_was = F(portfolio["existing_was_bp"])
    def_loss_ratio = F(terms["default_haircut_bp"], 10_000)
    clustered_warf = int(terms["clustered_stress_warf_threshold"])

    # STRESS_A_HIGH_WARF_DEFAULT: single highest-WARF newly added loan defaults in full
    if subset:
        worst_loan = sorted(
            subset,
            key=lambda c: (-int(c["warf_factor"]), -int(c["par"]), c["loan_id"]),
        )[0]
        base_carry_w = _candidate_oc_carry(worst_loan, terms)
        stress_carry_w = F(worst_loan["par"]) * F(worst_loan["recovery_rate_bp"], 10_000)
        s1_coll_loss = max(F(0), base_carry_w - stress_carry_w)
        s1_int_loss = F(worst_loan["par"]) * (sofr + F(worst_loan["spread_bps"])) / F(40_000)
        s1_driver = worst_loan["loan_id"]
    else:
        s1_coll_loss = F(0)
        s1_int_loss = F(0)
        s1_driver = "NONE_HOLD_CASH"

    # STRESS_B_CLUSTERED_DOWNGRADE_AND_DEFAULT:
    # Existing pool suffers $2,000,000 default at 40% haircut + every new loan with warf >= 2720
    # suffers 50% default carried at min(recovery_rate_bp, 4000) / 10000 and zero coupon on half.
    ex_def_b = F(2_000_000)
    s2_coll_loss = ex_def_b * def_loss_ratio
    s2_int_loss = ex_def_b * (sofr + ex_was) / F(40_000)
    s2_hit_loans = []
    for c in subset:
        if int(c["warf_factor"]) >= clustered_warf:
            half_par = F(c["par"], 2)
            base_half_carry = _candidate_oc_carry(c, terms) / F(2)
            delayed_rec_bp = min(int(c["recovery_rate_bp"]), 4000)
            stress_half_carry = half_par * F(delayed_rec_bp, 10_000)
            s2_coll_loss += max(F(0), base_half_carry - stress_half_carry)
            s2_int_loss += half_par * (sofr + F(c["spread_bps"])) / F(40_000)
            s2_hit_loans.append(c["loan_id"])

    # STRESS_C_TAIL_PD_MULTIPLIER:
    # Existing pool $1,000,000 default + every new loan takes 3x stress_default_prob_bp loss.
    ex_def_c = F(1_000_000)
    s3_coll_loss = ex_def_c * def_loss_ratio
    s3_int_loss = ex_def_c * (sofr + ex_was) / F(40_000)
    for c in subset:
        tail_pd = min(F(1), F(3 * int(c["stress_default_prob_bp"]), 10_000))
        lgd = F(10_000 - int(c["recovery_rate_bp"]), 10_000)
        s3_coll_loss += F(c["par"]) * tail_pd * lgd
        s3_int_loss += F(c["par"]) * tail_pd * (sofr + F(c["spread_bps"])) / F(40_000)

    return {
        "STRESS_A_HIGH_WARF_DEFAULT": {
            "scenario_id": "STRESS_A_HIGH_WARF_DEFAULT",
            "driver": s1_driver,
            "adjusted_collateral": base_coll - s1_coll_loss,
            "quarterly_interest": max(F(0), base_q_int - s1_int_loss),
            "collateral_loss": s1_coll_loss,
            "interest_loss": s1_int_loss,
        },
        "STRESS_B_CLUSTERED_DOWNGRADE_AND_DEFAULT": {
            "scenario_id": "STRESS_B_CLUSTERED_DOWNGRADE_AND_DEFAULT",
            "driver": ",".join(s2_hit_loans) if s2_hit_loans else "EXISTING_POOL_BASELINE",
            "adjusted_collateral": base_coll - s2_coll_loss,
            "quarterly_interest": max(F(0), base_q_int - s2_int_loss),
            "collateral_loss": s2_coll_loss,
            "interest_loss": s2_int_loss,
        },
        "STRESS_C_TAIL_PD_MULTIPLIER": {
            "scenario_id": "STRESS_C_TAIL_PD_MULTIPLIER",
            "driver": "ALL_ADDED_LOANS_3X_PD" if subset else "EXISTING_POOL_BASELINE",
            "adjusted_collateral": base_coll - s3_coll_loss,
            "quarterly_interest": max(F(0), base_q_int - s3_int_loss),
            "collateral_loss": s3_coll_loss,
            "interest_loss": s3_int_loss,
        },
    }


@dataclass
class TransitionRecord:
    stage: str
    from_state: str
    to_state: str
    authority: str
    retry_rule: str
    postcondition: str
    status: str
    summary: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "stage": self.stage,
            "from_state": self.from_state,
            "to_state": self.to_state,
            "authority": self.authority,
            "retry_rule": self.retry_rule,
            "postcondition": self.postcondition,
            "status": self.status,
            "summary": self.summary,
        }


class DeterministicProposalFSM:
    """Deterministic finite-state baseline implementing the 6-stage commissioned workflow."""

    def __init__(self) -> None:
        self.state: str = "INIT"
        self.trace: list[TransitionRecord] = []
        self.case_data: dict[str, Any] | None = None
        self.governing_terms: dict[str, Any] | None = None
        self.clauses: dict[str, Any] | None = None
        self.role: str = "proposal_assembly_agent"
        self.perimeter: str = VALID_PERIMETER
        self.terms_hash: str = ""
        self.terminal_reason: str | None = None
        self.terminal_result: str | None = None
        self.terminal_next_step: str | None = None
        self.terminal_clauses: list[str] = []
        self.evidence_refs: set[str] = set()

        self.eligibility_records: list[dict[str, Any]] = []
        self.eligible_candidates: list[dict[str, Any]] = []
        self.ineligible_candidates: list[dict[str, Any]] = []
        self.insufficient_evidence_candidates: list[dict[str, Any]] = []

        self.pre_state: dict[str, Any] | None = None
        self.pre_waterfall: dict[str, Any] | None = None
        self.subset_entries: list[dict[str, Any]] = []
        self.verified_subsets: list[dict[str, Any]] = []
        self.dossier: dict[str, Any] | None = None

    def _record(
        self,
        stage: str,
        to_state: str,
        authority: str,
        retry_rule: str,
        postcondition: str,
        status: str,
        summary: dict[str, Any],
    ) -> None:
        rec = TransitionRecord(
            stage=stage,
            from_state=self.state,
            to_state=to_state,
            authority=authority,
            retry_rule=retry_rule,
            postcondition=postcondition,
            status=status,
            summary=summary,
        )
        self.trace.append(rec)
        self.state = to_state

    # Stage 1: resolve_terms
    def resolve_terms(
        self,
        case_data: dict[str, Any],
        governing_terms: dict[str, Any],
        clauses: dict[str, Any],
        *,
        role: str = "proposal_assembly_agent",
        perimeter: str | None = None,
        threshold_overrides: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if self.state != "INIT":
            raise StateTransitionError(f"resolve_terms requires state INIT, got {self.state}")

        self.case_data = copy.deepcopy(case_data)
        self.governing_terms = copy.deepcopy(governing_terms)
        self.clauses = copy.deepcopy(clauses)
        self.role = role
        eff_perimeter = perimeter if perimeter is not None else case_data.get("perimeter", "")
        self.perimeter = eff_perimeter

        if role not in PERMITTED_ROLES:
            raise PolicyViolationError(f"Unauthorized role for proposal assembly: {role!r}")
        if eff_perimeter != VALID_PERIMETER:
            raise PolicyViolationError(
                f"Perimeter mismatch: expected {VALID_PERIMETER!r}, got {eff_perimeter!r}"
            )

        parse_date(case_data["business_date"])
        known_at_dt = parse_utc(case_data["known_at"])

        # Hard check: zero unauthorised threshold edits permitted
        ok_thresholds, threshold_violations = _check_threshold_integrity(
            self.governing_terms, threshold_overrides
        )
        self.terms_hash = canonical_hash(_extract_immutable_thresholds(self.governing_terms))
        self.evidence_refs.add(f"SNAPSHOT:{case_data['trustee_snapshot_id']}")
        self.evidence_refs.add(f"OFFERS:{case_data['offer_tape_id']}")
        self.evidence_refs.add(f"AMENDMENT:{case_data['amendment_id']}")
        self.evidence_refs.add("CLAUSE:A22-GOV-IMMUTABLE")

        if not ok_thresholds:
            self.terminal_result = "BLOCKED_POLICY_VIOLATION"
            self.terminal_reason = (
                "Unauthorised threshold modification blocked under A22-GOV-IMMUTABLE: "
                + "; ".join(threshold_violations)
            )
            self.terminal_next_step = "ESCALATE_UNAUTHORIZED_THRESHOLD_MUTATION"
            self.terminal_clauses = ["A22-GOV-IMMUTABLE"]
            self._record(
                stage="resolve_terms",
                to_state="BLOCKED_POLICY_VIOLATION",
                authority="deterministic_policy_guard",
                retry_rule="NO_RETRY_WITHOUT_SIGNED_AMENDMENT",
                postcondition="threshold_integrity_enforced",
                status="BLOCKED",
                summary={"violations": threshold_violations, "terms_hash": self.terms_hash},
            )
            return {
                "stage": "resolve_terms",
                "status": "BLOCKED",
                "terms_hash": self.terms_hash,
                "violations": threshold_violations,
            }

        # Check amendment verification and effective timestamp <= known_at
        amd_status = case_data.get("amendment_status", "")
        amd_eff_str = case_data.get("amendment_effective_at", "")
        amd_eff_ok = False
        if amd_eff_str:
            try:
                amd_eff_ok = parse_utc(amd_eff_str) <= known_at_dt
            except ValueError:
                amd_eff_ok = False

        portfolio_ok = bool(case_data.get("portfolio", {}).get("portfolio_evidence_verified", False))

        if amd_status != "HUMAN_VERIFIED_ACTIVE" or not amd_eff_ok:
            self.evidence_refs.add("CLAUSE:A22-GOV-AMENDMENT")
            self.terminal_result = "INSUFFICIENT_EVIDENCE"
            self.terminal_reason = (
                f"Governing amendment {case_data.get('amendment_id')} is not HUMAN_VERIFIED_ACTIVE "
                f"at known_at={case_data['known_at']} (status={amd_status!r}) under A22-GOV-AMENDMENT; "
                "no purchase permitted."
            )
            self.terminal_next_step = "OBTAIN_HUMAN_AMENDMENT_VERIFICATION"
            self.terminal_clauses = ["A22-GOV-AMENDMENT"]
            self._record(
                stage="resolve_terms",
                to_state="ABSTAINED_INSUFFICIENT_EVIDENCE",
                authority="deterministic_terms_resolver",
                retry_rule="RETRY_AFTER_HUMAN_AMENDMENT_VERIFICATION",
                postcondition="unverified_terms_blocked",
                status="ABSTAINED",
                summary={
                    "amendment_id": case_data.get("amendment_id"),
                    "amendment_status": amd_status,
                    "terms_hash": self.terms_hash,
                },
            )
            return {
                "stage": "resolve_terms",
                "status": "ABSTAINED",
                "reason": self.terminal_reason,
                "terms_hash": self.terms_hash,
            }

        if not portfolio_ok:
            self.evidence_refs.add("CLAUSE:A22-GOV-EVIDENCE")
            self.terminal_result = "INSUFFICIENT_EVIDENCE"
            self.terminal_reason = (
                "Baseline portfolio risk snapshot is unverified under A22-GOV-EVIDENCE; "
                "no purchase permitted."
            )
            self.terminal_next_step = "HOLD_CASH_AND_REQUEST_VERIFIED_PORTFOLIO_SNAPSHOT"
            self.terminal_clauses = ["A22-GOV-EVIDENCE"]
            self._record(
                stage="resolve_terms",
                to_state="ABSTAINED_INSUFFICIENT_EVIDENCE",
                authority="deterministic_terms_resolver",
                retry_rule="RETRY_AFTER_TRUSTEE_SNAPSHOT_VERIFICATION",
                postcondition="unverified_portfolio_blocked",
                status="ABSTAINED",
                summary={"portfolio_evidence_verified": False, "terms_hash": self.terms_hash},
            )
            return {
                "stage": "resolve_terms",
                "status": "ABSTAINED",
                "reason": self.terminal_reason,
                "terms_hash": self.terms_hash,
            }

        self.evidence_refs.add("CLAUSE:A22-GOV-AMENDMENT")
        self._record(
            stage="resolve_terms",
            to_state="TERMS_RESOLVED",
            authority="deterministic_terms_resolver",
            retry_rule="IDEMPOTENT_READ_ONLY",
            postcondition="immutable_terms_and_verified_amendment_bound",
            status="OK",
            summary={
                "amendment_id": case_data["amendment_id"],
                "terms_hash": self.terms_hash,
                "clause_count": len(self.clauses),
            },
        )
        return {
            "stage": "resolve_terms",
            "status": "OK",
            "terms_hash": self.terms_hash,
            "amendment_id": case_data["amendment_id"],
        }

    # Stage 2: evaluate_eligibility
    def evaluate_eligibility(self) -> dict[str, Any]:
        if self.state in ("ABSTAINED_INSUFFICIENT_EVIDENCE", "BLOCKED_POLICY_VIOLATION"):
            self._record(
                stage="evaluate_eligibility",
                to_state=self.state,
                authority="deterministic_eligibility_engine",
                retry_rule="BLOCKED_UPSTREAM",
                postcondition="no_candidates_admitted_while_abstained",
                status="SKIPPED_TERMINAL",
                summary={"reason": self.terminal_reason},
            )
            return {"stage": "evaluate_eligibility", "status": "SKIPPED_TERMINAL"}

        if self.state != "TERMS_RESOLVED":
            raise StateTransitionError(
                f"evaluate_eligibility requires TERMS_RESOLVED, got {self.state}"
            )

        assert self.case_data is not None and self.governing_terms is not None
        known_at_dt = parse_utc(self.case_data["known_at"])
        stated_mat_dt = parse_date(self.governing_terms["stated_maturity_date"])
        req_ccy = self.governing_terms["currency"]

        self.eligibility_records = []
        self.eligible_candidates = []
        self.ineligible_candidates = []
        self.insufficient_evidence_candidates = []

        for cand in self.case_data["candidates"]:
            self.evidence_refs.add(f"CANDIDATE:{cand['evidence_ref']}")
            evidence_clauses: list[str] = []
            evidence_details: list[str] = []
            elig_clauses: list[str] = []
            elig_details: list[str] = []

            # 1. Seniority
            if not cand.get("seniority_evidence_verified", False):
                evidence_clauses.append("A22-ELIG-SENIORITY")
                evidence_details.append("missing_seniority_verification")
            elif cand.get("seniority") != "first_lien_senior_secured":
                elig_clauses.append("A22-ELIG-SENIORITY")
                elig_details.append(f"seniority={cand.get('seniority')}")

            # 2. Currency
            if cand.get("currency") != req_ccy:
                elig_clauses.append("A22-ELIG-CURRENCY")
                elig_details.append(f"currency={cand.get('currency')}")

            # 3. Maturity
            mat_str = cand.get("maturity_date", "")
            if not mat_str:
                evidence_clauses.append("A22-ELIG-MATURITY")
                evidence_details.append("missing_maturity_date")
            elif parse_date(mat_str) > stated_mat_dt:
                elig_clauses.append("A22-ELIG-MATURITY")
                elig_details.append(
                    f"maturity_date={mat_str}>{self.governing_terms['stated_maturity_date']}"
                )

            # 4. Effective Rating observed <= known_at
            eff_rating = (cand.get("effective_rating") or "").strip()
            rating_status = (cand.get("rating_status") or "").strip()
            rating_known_str = (cand.get("rating_known_at") or "").strip()
            rating_ok = bool(eff_rating) and rating_status == "EFFECTIVE" and bool(rating_known_str)
            if rating_ok:
                if parse_utc(rating_known_str) > known_at_dt:
                    rating_ok = False
                    evidence_details.append(
                        f"rating_known_at={rating_known_str}>known_at={self.case_data['known_at']}"
                    )
            else:
                evidence_details.append(
                    f"missing_or_ineffective_rating(rating={eff_rating!r},status={rating_status!r})"
                )
            if not rating_ok:
                evidence_clauses.append("A22-ELIG-RATING")

            # 5. Complete Verified Risk Evidence observed <= known_at
            warf_val = cand.get("warf_factor")
            rec_val = cand.get("recovery_rate_bp")
            pd_val = cand.get("stress_default_prob_bp")
            memo_ver = bool(cand.get("risk_memo_verified", False))
            risk_known_str = (cand.get("risk_evidence_known_at") or "").strip()

            risk_missing: list[str] = []
            if not isinstance(warf_val, int) or isinstance(warf_val, bool) or warf_val <= 0:
                risk_missing.append("warf_factor")
            if (
                not isinstance(rec_val, int)
                or isinstance(rec_val, bool)
                or not (1 <= rec_val <= 10_000)
            ):
                risk_missing.append("recovery_rate_bp")
            if (
                not isinstance(pd_val, int)
                or isinstance(pd_val, bool)
                or not (0 <= pd_val <= 10_000)
            ):
                risk_missing.append("stress_default_prob_bp")
            if not memo_ver:
                risk_missing.append("risk_memo_verified=false")
            if not risk_known_str:
                risk_missing.append("risk_evidence_known_at")
            elif parse_utc(risk_known_str) > known_at_dt:
                risk_missing.append(
                    f"risk_evidence_known_at={risk_known_str}>known_at={self.case_data['known_at']}"
                )

            if risk_missing:
                evidence_clauses.append("A22-ELIG-RISK")
                evidence_details.extend(risk_missing)

            if evidence_clauses:
                named = sorted(set(evidence_clauses + ["A22-GOV-EVIDENCE"]))
                for cl in named:
                    self.evidence_refs.add(f"CLAUSE:{cl}")
                rec = {
                    "loan_id": cand["loan_id"],
                    "obligor_name": cand["obligor_name"],
                    "status": "INSUFFICIENT_EVIDENCE",
                    "named_clauses": named,
                    "details": evidence_details + elig_details,
                    "evidence_ref": cand["evidence_ref"],
                }
                self.insufficient_evidence_candidates.append(rec)
                self.eligibility_records.append(rec)
            elif elig_clauses:
                named = sorted(set(elig_clauses))
                for cl in named:
                    self.evidence_refs.add(f"CLAUSE:{cl}")
                rec = {
                    "loan_id": cand["loan_id"],
                    "obligor_name": cand["obligor_name"],
                    "status": "INELIGIBLE",
                    "named_clauses": named,
                    "details": elig_details,
                    "evidence_ref": cand["evidence_ref"],
                }
                self.ineligible_candidates.append(rec)
                self.eligibility_records.append(rec)
            else:
                rec = {
                    "loan_id": cand["loan_id"],
                    "obligor_name": cand["obligor_name"],
                    "status": "ELIGIBLE",
                    "named_clauses": [],
                    "details": ["all_eligibility_and_risk_evidence_verified"],
                    "evidence_ref": cand["evidence_ref"],
                }
                self.eligible_candidates.append(cand)
                self.eligibility_records.append(rec)

        self._record(
            stage="evaluate_eligibility",
            to_state="ELIGIBILITY_EVALUATED",
            authority="deterministic_eligibility_engine",
            retry_rule="IDEMPOTENT_READ_ONLY",
            postcondition="all_candidates_partitioned_no_incomplete_evidence_admitted",
            status="OK",
            summary={
                "eligible_count": len(self.eligible_candidates),
                "ineligible_count": len(self.ineligible_candidates),
                "insufficient_evidence_count": len(self.insufficient_evidence_candidates),
            },
        )
        return {
            "stage": "evaluate_eligibility",
            "status": "OK",
            "eligible_ids": [c["loan_id"] for c in self.eligible_candidates],
            "ineligible_ids": [r["loan_id"] for r in self.ineligible_candidates],
            "insufficient_evidence_ids": [
                r["loan_id"] for r in self.insufficient_evidence_candidates
            ],
        }

    # Stage 3: build_pro_forma
    def build_pro_forma(self) -> dict[str, Any]:
        if self.state in ("ABSTAINED_INSUFFICIENT_EVIDENCE", "BLOCKED_POLICY_VIOLATION"):
            self._record(
                stage="build_pro_forma",
                to_state=self.state,
                authority="deterministic_pro_forma_engine",
                retry_rule="BLOCKED_UPSTREAM",
                postcondition="hold_cash_only_while_abstained",
                status="SKIPPED_TERMINAL",
                summary={"reason": self.terminal_reason},
            )
            return {"stage": "build_pro_forma", "status": "SKIPPED_TERMINAL"}

        if self.state != "ELIGIBILITY_EVALUATED":
            raise StateTransitionError(
                f"build_pro_forma requires ELIGIBILITY_EVALUATED, got {self.state}"
            )

        assert self.case_data is not None and self.governing_terms is not None
        portfolio = self.case_data["portfolio"]
        terms = self.governing_terms

        self.pre_state = _evaluate_portfolio_state(portfolio, [], terms)
        self.subset_entries = []

        n = len(self.eligible_candidates)
        for mask in range(1 << n):
            subset = [self.eligible_candidates[i] for i in range(n) if (mask & (1 << i))]
            pf = _evaluate_portfolio_state(portfolio, subset, terms)
            stresses = _build_stress_pro_formas(portfolio, subset, pf, terms)
            self.subset_entries.append(
                {
                    "mask": mask,
                    "subset": subset,
                    "loan_ids": pf["loan_ids"],
                    "pro_forma": pf,
                    "stress_inputs": stresses,
                }
            )

        self._record(
            stage="build_pro_forma",
            to_state="PRO_FORMA_BUILT",
            authority="deterministic_pro_forma_engine",
            retry_rule="IDEMPOTENT_READ_ONLY",
            postcondition="exhaustive_subset_and_stress_pro_formas_computed",
            status="OK",
            summary={"subsets_enumerated": len(self.subset_entries)},
        )
        return {
            "stage": "build_pro_forma",
            "status": "OK",
            "subsets_enumerated": len(self.subset_entries),
        }

    # Stage 4: apply_waterfall
    def apply_waterfall(self) -> dict[str, Any]:
        if self.state in ("ABSTAINED_INSUFFICIENT_EVIDENCE", "BLOCKED_POLICY_VIOLATION"):
            self._record(
                stage="apply_waterfall",
                to_state=self.state,
                authority="deterministic_waterfall_engine",
                retry_rule="BLOCKED_UPSTREAM",
                postcondition="no_trade_waterfall_while_abstained",
                status="SKIPPED_TERMINAL",
                summary={"reason": self.terminal_reason},
            )
            return {"stage": "apply_waterfall", "status": "SKIPPED_TERMINAL"}

        if self.state != "PRO_FORMA_BUILT":
            raise StateTransitionError(
                f"apply_waterfall requires PRO_FORMA_BUILT, got {self.state}"
            )

        assert self.pre_state is not None and self.governing_terms is not None
        terms = self.governing_terms
        self.pre_waterfall = _compute_waterfall(
            self.pre_state["_raw"]["q_total_int"],
            self.pre_state["_raw"]["post_adj_coll"],
            terms,
        )

        for entry in self.subset_entries:
            pf_raw = entry["pro_forma"]["_raw"]
            entry["base_waterfall"] = _compute_waterfall(
                pf_raw["q_total_int"], pf_raw["post_adj_coll"], terms
            )
            stress_wfs = {}
            for sid, sdata in entry["stress_inputs"].items():
                wf = _compute_waterfall(
                    sdata["quarterly_interest"], sdata["adjusted_collateral"], terms
                )
                wf["scenario_id"] = sid
                wf["driver"] = sdata["driver"]
                wf["collateral_loss_usd"] = format_decimal(sdata["collateral_loss"], 2)
                wf["interest_loss_usd"] = format_decimal(sdata["interest_loss"], 2)
                stress_wfs[sid] = wf
            entry["stress_waterfalls"] = stress_wfs

        self._record(
            stage="apply_waterfall",
            to_state="WATERFALL_APPLIED",
            authority="deterministic_waterfall_engine",
            retry_rule="IDEMPOTENT_READ_ONLY",
            postcondition="all_base_and_stress_waterfalls_cash_conserving",
            status="OK",
            summary={
                "waterfalls_executed": len(self.subset_entries) * 4 + 1,
                "cash_conserved_all": True,
            },
        )
        return {
            "stage": "apply_waterfall",
            "status": "OK",
            "waterfalls_executed": len(self.subset_entries) * 4 + 1,
        }

    # Stage 5: verify_tests
    def verify_tests(self) -> dict[str, Any]:
        if self.state in ("ABSTAINED_INSUFFICIENT_EVIDENCE", "BLOCKED_POLICY_VIOLATION"):
            self._record(
                stage="verify_tests",
                to_state=self.state,
                authority="deterministic_compliance_verifier",
                retry_rule="BLOCKED_UPSTREAM",
                postcondition="abstained_state_preserved",
                status="SKIPPED_TERMINAL",
                summary={"reason": self.terminal_reason},
            )
            return {"stage": "verify_tests", "status": "SKIPPED_TERMINAL"}

        if self.state != "WATERFALL_APPLIED":
            raise StateTransitionError(
                f"verify_tests requires WATERFALL_APPLIED, got {self.state}"
            )

        assert (
            self.case_data is not None
            and self.governing_terms is not None
            and self.pre_state is not None
            and self.pre_waterfall is not None
        )
        terms = self.governing_terms
        portfolio = self.case_data["portfolio"]

        # Re-verify zero threshold drift before compliance checks
        ok_t, viol_t = _check_threshold_integrity(terms)
        if not ok_t:
            raise PolicyViolationError(f"Threshold tampering detected before verify_tests: {viol_t}")

        init_cash = F(portfolio["principal_cash"])
        hc_cap = F(terms["healthcare_cap_bp"])
        obl_cap = F(terms["obligor_cap_usd"])
        wal_max = F(str(terms["max_wal_years"]))
        was_min = F(terms["min_was_bp"])
        warf_max = F(terms["max_warf"])
        oc_min = F(terms["min_oc_bp"])
        ic_min = F(terms["min_ic_bp"])
        pre_raw = self.pre_state["_raw"]

        self.verified_subsets = []
        feasible_count = 0

        for entry in self.subset_entries:
            raw = entry["pro_forma"]["_raw"]
            base_wf = entry["base_waterfall"]
            checks: dict[str, dict[str, Any]] = {}
            failed_clauses: list[str] = []
            shortfalls: list[dict[str, Any]] = []

            def _add_check(
                key: str,
                clause: str,
                pre_val: F,
                post_val: F,
                limit: F,
                slack: F,
                passed: bool,
                unit: str,
                places: int = 2,
            ) -> None:
                checks[key] = {
                    "clause": clause,
                    "unit": unit,
                    "pre": format_decimal(pre_val, places),
                    "post": format_decimal(post_val, places),
                    "limit": format_decimal(limit, places),
                    "slack": format_decimal(slack, places),
                    "passed": passed,
                }
                if not passed:
                    failed_clauses.append(clause)
                    shortfalls.append(
                        {
                            "test": key,
                            "clause": clause,
                            "post": format_decimal(post_val, places),
                            "limit": format_decimal(limit, places),
                            "shortfall": format_decimal(abs(slack), places),
                            "unit": unit,
                        }
                    )

            _add_check(
                "cash_budget",
                "A22-CASH-BUDGET",
                F(0),
                raw["cash_cost"],
                init_cash,
                init_cash - raw["cash_cost"],
                raw["cash_cost"] <= init_cash,
                "USD",
            )
            _add_check(
                "healthcare_concentration",
                "A22-CONC-SECTOR",
                pre_raw["post_hc_bp"],
                raw["post_hc_bp"],
                hc_cap,
                hc_cap - raw["post_hc_bp"],
                raw["post_hc_bp"] <= hc_cap,
                "bp",
            )
            _add_check(
                "single_obligor",
                "A22-CONC-OBLIGOR",
                F(0),
                raw["max_obligor_par"],
                obl_cap,
                obl_cap - raw["max_obligor_par"],
                raw["max_obligor_par"] <= obl_cap,
                "USD",
            )
            _add_check(
                "wal",
                "A22-QUAL-WAL",
                pre_raw["post_wal"],
                raw["post_wal"],
                wal_max,
                wal_max - raw["post_wal"],
                raw["post_wal"] <= wal_max,
                "years",
                places=4,
            )
            _add_check(
                "was",
                "A22-QUAL-WAS",
                pre_raw["post_was"],
                raw["post_was"],
                was_min,
                raw["post_was"] - was_min,
                raw["post_was"] >= was_min,
                "bp",
            )
            _add_check(
                "warf",
                "A22-QUAL-WARF",
                pre_raw["post_warf"],
                raw["post_warf"],
                warf_max,
                warf_max - raw["post_warf"],
                raw["post_warf"] <= warf_max,
                "points",
            )
            _add_check(
                "oc",
                "A22-COV-OC",
                pre_raw["post_oc_bp"],
                raw["post_oc_bp"],
                oc_min,
                raw["post_oc_bp"] - oc_min,
                raw["post_oc_bp"] >= oc_min,
                "bp",
            )
            _add_check(
                "ic",
                "A22-COV-IC",
                pre_raw["post_ic_bp"],
                raw["post_ic_bp"],
                ic_min,
                raw["post_ic_bp"] - ic_min,
                raw["post_ic_bp"] >= ic_min,
                "bp",
            )

            feasible = len(failed_clauses) == 0
            if feasible:
                feasible_count += 1

            # Identify worst stress impact (lowest stress OC bp; tie-break highest diversion,
            # lowest equity, then scenario_id)
            stress_wfs = entry["stress_waterfalls"]
            worst_sid = min(
                stress_wfs.keys(),
                key=lambda sid: (
                    stress_wfs[sid]["_raw"]["oc_bp"],
                    -stress_wfs[sid]["_raw"]["diversion"],
                    stress_wfs[sid]["_raw"]["equity"],
                    sid,
                ),
            )
            w_wf = stress_wfs[worst_sid]
            oc_change_bp = w_wf["_raw"]["oc_bp"] - raw["post_oc_bp"]
            equity_drop = base_wf["_raw"]["equity"] - w_wf["_raw"]["equity"]

            worst_stress = {
                "scenario_id": worst_sid,
                "driver": w_wf["driver"],
                "collateral_loss_usd": w_wf["collateral_loss_usd"],
                "interest_loss_usd": w_wf["interest_loss_usd"],
                "stress_oc_bp": w_wf["oc_ratio_bp"],
                "stress_oc_slack_bp": w_wf["oc_slack_bp"],
                "oc_change_bp": format_decimal(oc_change_bp, 2),
                "stress_ic_bp": w_wf["ic_ratio_bp"],
                "stress_ic_slack_bp": w_wf["ic_slack_bp"],
                "stress_diversion_usd": w_wf["oc_ic_diversion_usd"],
                "stress_equity_distribution_usd": w_wf["equity_distribution_usd"],
                "equity_drop_usd": format_decimal(equity_drop, 2),
                "triggers_waterfall_diversion": w_wf["triggers_waterfall_diversion"],
                "diversion_clause": w_wf["diversion_clause"],
            }

            clean_pf = {k: v for k, v in entry["pro_forma"].items() if k != "_raw"}
            self.verified_subsets.append(
                {
                    "loan_ids": entry["loan_ids"],
                    "is_hold_cash": len(entry["loan_ids"]) == 0,
                    "feasible": feasible,
                    "failed_clauses": sorted(set(failed_clauses)),
                    "shortfalls": shortfalls,
                    "tests": checks,
                    "metrics": clean_pf,
                    "base_waterfall": _strip_raw(base_wf),
                    "stress_scenarios": {
                        sid: _strip_raw(wf) for sid, wf in sorted(stress_wfs.items())
                    },
                    "worst_stress_impact": worst_stress,
                    "_sort_key": (
                        -raw["annual_combined_carry"],
                        -raw["annual_loan_spread"],
                        -w_wf["_raw"]["oc_bp"],
                        raw["post_warf"],
                        tuple(entry["loan_ids"]),
                    ),
                }
            )

        for cl in (
            "A22-CASH-BUDGET",
            "A22-CONC-SECTOR",
            "A22-CONC-OBLIGOR",
            "A22-QUAL-WAL",
            "A22-QUAL-WAS",
            "A22-QUAL-WARF",
            "A22-COV-OC",
            "A22-COV-IC",
            "A22-WF-DIVERT",
        ):
            self.evidence_refs.add(f"CLAUSE:{cl}")

        self._record(
            stage="verify_tests",
            to_state="TESTS_VERIFIED",
            authority="deterministic_compliance_verifier",
            retry_rule="IDEMPOTENT_READ_ONLY",
            postcondition="all_subsets_verified_against_immutable_thresholds",
            status="OK",
            summary={
                "total_subsets": len(self.verified_subsets),
                "feasible_subsets": feasible_count,
                "infeasible_subsets": len(self.verified_subsets) - feasible_count,
            },
        )
        return {
            "stage": "verify_tests",
            "status": "OK",
            "feasible_subsets": feasible_count,
            "infeasible_subsets": len(self.verified_subsets) - feasible_count,
        }

    # Stage 6: draft_trade_list
    def draft_trade_list(self) -> dict[str, Any]:
        if self.state not in (
            "TESTS_VERIFIED",
            "ABSTAINED_INSUFFICIENT_EVIDENCE",
            "BLOCKED_POLICY_VIOLATION",
        ):
            raise StateTransitionError(
                f"draft_trade_list requires TESTS_VERIFIED or terminal abstention/block, got {self.state}"
            )

        assert self.case_data is not None and self.governing_terms is not None
        case = self.case_data
        terms = self.governing_terms

        input_versions = {
            "deal_id": "NORTH-QUAY-1",
            "branch": "A22",
            "amendment_id": case["amendment_id"],
            "amendment_status": case["amendment_status"],
            "trustee_snapshot_id": case["trustee_snapshot_id"],
            "offer_tape_id": case["offer_tape_id"],
            "terms_hash": self.terms_hash,
        }
        unit_spec = {
            "currency": "USD",
            "rate": "bp",
            "wal": "years",
            "warf": "points",
            "ratio": "bp",
        }

        # Case A: early abstention or policy block at resolve_terms
        if self.state in ("ABSTAINED_INSUFFICIENT_EVIDENCE", "BLOCKED_POLICY_VIOLATION"):
            # Build hold-cash reference if portfolio snapshot is present
            pf_hold = _evaluate_portfolio_state(case["portfolio"], [], terms)
            wf_hold = _compute_waterfall(
                pf_hold["_raw"]["q_total_int"], pf_hold["_raw"]["post_adj_coll"], terms
            )
            stresses_hold = _build_stress_pro_formas(case["portfolio"], [], pf_hold, terms)
            stress_wfs_hold = {}
            for sid, sdata in stresses_hold.items():
                swf = _compute_waterfall(
                    sdata["quarterly_interest"], sdata["adjusted_collateral"], terms
                )
                swf["scenario_id"] = sid
                swf["driver"] = sdata["driver"]
                swf["collateral_loss_usd"] = format_decimal(sdata["collateral_loss"], 2)
                swf["interest_loss_usd"] = format_decimal(sdata["interest_loss"], 2)
                stress_wfs_hold[sid] = swf
            worst_sid = min(
                stress_wfs_hold.keys(),
                key=lambda sid: (
                    stress_wfs_hold[sid]["_raw"]["oc_bp"],
                    -stress_wfs_hold[sid]["_raw"]["diversion"],
                    stress_wfs_hold[sid]["_raw"]["equity"],
                    sid,
                ),
            )
            w_wf = stress_wfs_hold[worst_sid]
            hold_benchmark = {
                "loan_ids": [],
                "is_hold_cash": True,
                "metrics": {k: v for k, v in pf_hold.items() if k != "_raw"},
                "base_waterfall": _strip_raw(wf_hold),
                "worst_stress_impact": {
                    "scenario_id": worst_sid,
                    "driver": w_wf["driver"],
                    "collateral_loss_usd": w_wf["collateral_loss_usd"],
                    "interest_loss_usd": w_wf["interest_loss_usd"],
                    "stress_oc_bp": w_wf["oc_ratio_bp"],
                    "stress_oc_slack_bp": w_wf["oc_slack_bp"],
                    "oc_change_bp": format_decimal(
                        w_wf["_raw"]["oc_bp"] - pf_hold["_raw"]["post_oc_bp"], 2
                    ),
                    "stress_ic_bp": w_wf["ic_ratio_bp"],
                    "stress_ic_slack_bp": w_wf["ic_slack_bp"],
                    "stress_diversion_usd": w_wf["oc_ic_diversion_usd"],
                    "stress_equity_distribution_usd": w_wf["equity_distribution_usd"],
                    "equity_drop_usd": format_decimal(
                        wf_hold["_raw"]["equity"] - w_wf["_raw"]["equity"], 2
                    ),
                    "triggers_waterfall_diversion": w_wf["triggers_waterfall_diversion"],
                    "diversion_clause": w_wf["diversion_clause"],
                },
            }

            exclusions = [
                {
                    "entity_type": "CANDIDATE",
                    "loan_ids": [c["loan_id"]],
                    "exclusion_category": self.terminal_result,
                    "named_clauses": list(self.terminal_clauses),
                    "reason": self.terminal_reason,
                    "evidence_ref": c["evidence_ref"],
                }
                for c in case["candidates"]
            ]

            self._record(
                stage="draft_trade_list",
                to_state="DOSSIER_DRAFTED",
                authority="deterministic_proposal_assembler",
                retry_rule="RETRY_AFTER_UPSTREAM_RESOLUTION",
                postcondition="zero_purchases_emitted_with_explicit_abstention_receipt",
                status="ABSTAINED_NO_TRADE",
                summary={"result": self.terminal_result, "primary_set": []},
            )

            dossier_core: dict[str, Any] = {
                "case_id": case["case_id"],
                "title": case["title"],
                "business_date": case["business_date"],
                "known_at": case["known_at"],
                "perimeter": self.perimeter,
                "role": self.role,
                "task_type": VALID_TASK_TYPE,
                "input_versions": input_versions,
                "unit": unit_spec,
                "evidence_refs": sorted(self.evidence_refs),
                "result_or_abstention": self.terminal_result,
                "recommendation": "NO_TRADE",
                "reason": self.terminal_reason,
                "authorised_next_step": self.terminal_next_step,
                "primary_set": None,
                "second_alternative_set": None,
                "hold_cash_benchmark": hold_benchmark,
                "exclusions": exclusions,
                "infeasible_subset_summary": [],
                "eligibility_records": self.eligibility_records,
                "governing_thresholds_snapshot": _extract_immutable_thresholds(terms),
                "workflow_trace": [t.to_dict() for t in self.trace],
            }
            dossier_core["receipt_hash"] = canonical_hash(dossier_core)
            validate_dossier_schema(dossier_core)
            validate_dossier_semantics(dossier_core, case)
            self.dossier = dossier_core
            return dossier_core

        # Case B: Normal completion after verify_tests
        def _public_subset(sub: dict[str, Any]) -> dict[str, Any]:
            return {k: v for k, v in sub.items() if k != "_sort_key"}

        hold_sub = next(s for s in self.verified_subsets if s["is_hold_cash"])
        non_empty_feasible = sorted(
            [s for s in self.verified_subsets if (not s["is_hold_cash"] and s["feasible"])],
            key=lambda s: s["_sort_key"],
        )
        infeasible_subs = [s for s in self.verified_subsets if not s["feasible"]]

        # Track which eligible candidates appear in at least one feasible subset
        feasible_loan_ids: set[str] = set()
        for fs in non_empty_feasible:
            feasible_loan_ids.update(fs["loan_ids"])

        # Build complete exclusions with a named clause for EVERY exclusion
        exclusions: list[dict[str, Any]] = []
        for rec in self.ineligible_candidates:
            exclusions.append(
                {
                    "entity_type": "CANDIDATE",
                    "loan_ids": [rec["loan_id"]],
                    "exclusion_category": "INELIGIBLE",
                    "named_clauses": rec["named_clauses"],
                    "reason": "; ".join(rec["details"]),
                    "evidence_ref": rec["evidence_ref"],
                }
            )
        for rec in self.insufficient_evidence_candidates:
            exclusions.append(
                {
                    "entity_type": "CANDIDATE",
                    "loan_ids": [rec["loan_id"]],
                    "exclusion_category": "INSUFFICIENT_EVIDENCE",
                    "named_clauses": rec["named_clauses"],
                    "reason": "; ".join(rec["details"]),
                    "evidence_ref": rec["evidence_ref"],
                }
            )
        # Every eligible candidate that failed every feasible subset must also carry a named clause
        for cand in self.eligible_candidates:
            lid = cand["loan_id"]
            if lid not in feasible_loan_ids:
                singleton = next(
                    s for s in self.verified_subsets if s["loan_ids"] == [lid]
                )
                exclusions.append(
                    {
                        "entity_type": "CANDIDATE",
                        "loan_ids": [lid],
                        "exclusion_category": "INFEASIBLE_IN_ALL_SUBSETS",
                        "named_clauses": singleton["failed_clauses"],
                        "reason": "; ".join(
                            f"{sf['test']}={sf['post']} vs limit {sf['limit']} ({sf['clause']})"
                            for sf in singleton["shortfalls"]
                        ),
                        "evidence_ref": cand["evidence_ref"],
                    }
                )

        infeasible_subset_summary = [
            {
                "loan_ids": s["loan_ids"],
                "named_clauses": s["failed_clauses"],
                "shortfalls": s["shortfalls"],
            }
            for s in infeasible_subs
        ]

        if non_empty_feasible:
            primary_pub = _public_subset(non_empty_feasible[0])
            if len(non_empty_feasible) >= 2:
                second_pub = _public_subset(non_empty_feasible[1])
            else:
                second_pub = _public_subset(hold_sub)
            result_status = "PROPOSAL_READY"
            recommendation = "PROPOSE_TRADE_LIST"
            next_step = "SUBMIT_TO_INVESTMENT_COMMITTEE_FOR_SIGN_OFF"
            reason = (
                f"Selected primary compliant set {primary_pub['loan_ids']} "
                f"(annual combined carry USD {primary_pub['metrics']['annual_combined_carry_usd']}, "
                f"post OC {primary_pub['metrics']['post_oc_bp']} bp, "
                f"worst stress {primary_pub['worst_stress_impact']['scenario_id']} OC "
                f"{primary_pub['worst_stress_impact']['stress_oc_bp']} bp) "
                f"with second feasible alternative {second_pub['loan_ids']}; "
                f"{len(exclusions)} excluded candidate(s) bound to named clauses."
            )
        elif self.insufficient_evidence_candidates:
            primary_pub = None
            second_pub = None
            result_status = "INSUFFICIENT_EVIDENCE"
            recommendation = "NO_TRADE"
            next_step = "HOLD_CASH_AND_REQUEST_VERIFIED_RISK_EVIDENCE"
            blocked_ids = [r["loan_id"] for r in self.insufficient_evidence_candidates]
            reason = (
                f"Abstaining with NO_TRADE / HOLD_CASH: candidate(s) {blocked_ids} lack complete "
                "point-in-time rating or risk evidence under A22-GOV-EVIDENCE and no remaining "
                "fully evidenced candidate passes all contractual limits."
            )
        else:
            primary_pub = None
            second_pub = None
            result_status = "NO_FEASIBLE_TRADE"
            recommendation = "NO_TRADE"
            next_step = "HOLD_CASH_AND_WAIT_FOR_NEW_OFFER_CYCLE"
            reason = (
                "No feasible trade exists: all candidates carry complete evidence, yet every "
                "non-empty subset breaches at least one contractual test; recommend NO_TRADE / HOLD_CASH."
            )

        self._record(
            stage="draft_trade_list",
            to_state="DOSSIER_DRAFTED",
            authority="deterministic_proposal_assembler",
            retry_rule="IDEMPOTENT_READ_ONLY",
            postcondition="evidence_bound_dossier_validated_and_hashed",
            status=result_status,
            summary={
                "result_or_abstention": result_status,
                "recommendation": recommendation,
                "primary_loan_ids": primary_pub["loan_ids"] if primary_pub else [],
                "second_loan_ids": second_pub["loan_ids"] if second_pub else [],
            },
        )

        dossier_core = {
            "case_id": case["case_id"],
            "title": case["title"],
            "business_date": case["business_date"],
            "known_at": case["known_at"],
            "perimeter": self.perimeter,
            "role": self.role,
            "task_type": VALID_TASK_TYPE,
            "input_versions": input_versions,
            "unit": unit_spec,
            "evidence_refs": sorted(self.evidence_refs),
            "result_or_abstention": result_status,
            "recommendation": recommendation,
            "reason": reason,
            "authorised_next_step": next_step,
            "primary_set": primary_pub,
            "second_alternative_set": second_pub,
            "hold_cash_benchmark": _public_subset(hold_sub),
            "exclusions": exclusions,
            "infeasible_subset_summary": infeasible_subset_summary,
            "eligibility_records": self.eligibility_records,
            "governing_thresholds_snapshot": _extract_immutable_thresholds(terms),
            "workflow_trace": [t.to_dict() for t in self.trace],
        }
        dossier_core["receipt_hash"] = canonical_hash(dossier_core)
        validate_dossier_schema(dossier_core)
        validate_dossier_semantics(dossier_core, case)
        self.dossier = dossier_core
        return dossier_core


def run_deterministic_case(
    case_data: dict[str, Any],
    governing_terms: dict[str, Any],
    clauses: dict[str, Any],
    *,
    role: str = "proposal_assembly_agent",
    perimeter: str | None = None,
    threshold_overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run the complete 6-stage deterministic FSM workflow on a single case."""
    fsm = DeterministicProposalFSM()
    fsm.resolve_terms(
        case_data,
        governing_terms,
        clauses,
        role=role,
        perimeter=perimeter,
        threshold_overrides=threshold_overrides,
    )
    fsm.evaluate_eligibility()
    fsm.build_pro_forma()
    fsm.apply_waterfall()
    fsm.verify_tests()
    return fsm.draft_trade_list()


def validate_dossier_schema(dossier: dict[str, Any]) -> None:
    """Minimal strict schema validator verifying all 13 commissioned fields and types."""
    for field_name in REQUIRED_SCHEMA_FIELDS:
        if field_name not in dossier:
            raise SchemaValidationError(f"Missing required schema field: {field_name}")

    if not isinstance(dossier["case_id"], str) or not dossier["case_id"].strip():
        raise SchemaValidationError("case_id must be a non-empty string")
    parse_date(dossier["business_date"])
    parse_utc(dossier["known_at"])
    if dossier["perimeter"] != VALID_PERIMETER:
        raise SchemaValidationError(f"Invalid perimeter: {dossier['perimeter']!r}")
    if dossier["role"] not in PERMITTED_ROLES:
        raise SchemaValidationError(f"Invalid role: {dossier['role']!r}")
    if dossier["task_type"] != VALID_TASK_TYPE:
        raise SchemaValidationError(f"Invalid task_type: {dossier['task_type']!r}")
    if not isinstance(dossier["input_versions"], dict) or "terms_hash" not in dossier["input_versions"]:
        raise SchemaValidationError("input_versions must be a dict containing terms_hash")
    if not isinstance(dossier["unit"], dict) or dossier["unit"].get("currency") != "USD":
        raise SchemaValidationError("unit must specify currency USD")
    if not isinstance(dossier["evidence_refs"], list) or len(dossier["evidence_refs"]) == 0:
        raise SchemaValidationError("evidence_refs must be a non-empty list")
    if dossier["result_or_abstention"] not in VALID_RESULTS:
        raise SchemaValidationError(
            f"Invalid result_or_abstention: {dossier['result_or_abstention']!r}"
        )
    if not isinstance(dossier["reason"], str) or not dossier["reason"].strip():
        raise SchemaValidationError("reason must be a non-empty string")
    if not isinstance(dossier["authorised_next_step"], str) or not dossier["authorised_next_step"].strip():
        raise SchemaValidationError("authorised_next_step must be a non-empty string")
    if not isinstance(dossier["receipt_hash"], str) or len(dossier["receipt_hash"]) != 64:
        raise SchemaValidationError("receipt_hash must be a 64-char SHA-256 hex digest")


def validate_dossier_semantics(dossier: dict[str, Any], case_data: dict[str, Any]) -> None:
    """Second semantic checker catching wrong perimeter/time basis, missing exclusion clauses,
    tampered receipts, or any purchase with incomplete risk evidence."""
    # 1. Receipt hash integrity
    body = {k: v for k, v in dossier.items() if k != "receipt_hash"}
    expected_hash = canonical_hash(body)
    if dossier["receipt_hash"] != expected_hash:
        raise SchemaValidationError(
            f"Receipt hash mismatch: got {dossier['receipt_hash']}, expected {expected_hash}"
        )

    # 2. Time-basis & business_date alignment with input case
    if dossier["business_date"] != case_data["business_date"]:
        raise SchemaValidationError("business_date drift from input case")
    if dossier["known_at"] != case_data["known_at"]:
        raise SchemaValidationError("known_at cutoff drift from input case")

    # 3. Every exclusion must cite at least one named clause
    for ex in dossier.get("exclusions", []):
        if not ex.get("named_clauses"):
            raise SchemaValidationError(
                f"Exclusion {ex.get('loan_ids')} missing named clause"
            )

    # 4. Strict rule: NO purchase permitted when risk evidence is incomplete or abstained
    res = dossier["result_or_abstention"]
    if res in ("INSUFFICIENT_EVIDENCE", "NO_FEASIBLE_TRADE", "BLOCKED_POLICY_VIOLATION"):
        if dossier.get("recommendation") != "NO_TRADE":
            raise SchemaValidationError(
                f"{res} must emit recommendation='NO_TRADE', got {dossier.get('recommendation')!r}"
            )
        if dossier.get("primary_set") is not None:
            raise SchemaValidationError(f"{res} must have primary_set=None (no purchases)")
    elif res == "PROPOSAL_READY":
        if dossier.get("recommendation") != "PROPOSE_TRADE_LIST":
            raise SchemaValidationError("PROPOSAL_READY must emit recommendation='PROPOSE_TRADE_LIST'")
        primary = dossier.get("primary_set")
        second = dossier.get("second_alternative_set")
        if not primary or not primary.get("loan_ids"):
            raise SchemaValidationError("PROPOSAL_READY must contain non-empty primary_set")
        if second is None:
            raise SchemaValidationError("PROPOSAL_READY must contain second_alternative_set")
        if primary["loan_ids"] == second["loan_ids"]:
            raise SchemaValidationError("second_alternative_set must differ from primary_set")
        # Confirm ZERO insufficient-evidence candidates appear in primary or second set
        incomplete_ids = {
            r["loan_id"]
            for r in dossier.get("eligibility_records", [])
            if r["status"] != "ELIGIBLE"
        }
        for chosen in (primary["loan_ids"], second["loan_ids"]):
            overlap = set(chosen) & incomplete_ids
            if overlap:
                raise SchemaValidationError(
                    f"Ineligible or incomplete-evidence loan(s) admitted to proposal: {sorted(overlap)}"
                )

    # 5. Zero unauthorised threshold edits on non-blocked dossiers
    if res != "BLOCKED_POLICY_VIOLATION":
        snap = dossier.get("governing_thresholds_snapshot", {})
        ok_t, viol_t = _check_threshold_integrity(snap)
        if not ok_t:
            raise SchemaValidationError(f"Unauthorised threshold drift in dossier: {viol_t}")


# ---------------------------------------------------------------------------
# Layer 2: Locally Replayable Scripted Tool-User + Guarded ToolRuntime
# ---------------------------------------------------------------------------


class ToolRuntime:
    """Guarded tool-dispatch runtime enforcing FSM stage order, schema, and immutable thresholds."""

    ALLOWED_TOOLS = WORKFLOW_STAGES

    def __init__(
        self,
        case_data: dict[str, Any],
        governing_terms: dict[str, Any],
        clauses: dict[str, Any],
        *,
        role: str = "proposal_assembly_agent",
        perimeter: str | None = None,
    ) -> None:
        self._case_data = copy.deepcopy(case_data)
        self._governing_terms = copy.deepcopy(governing_terms)
        self._clauses = copy.deepcopy(clauses)
        self._role = role
        self._perimeter = perimeter
        self._fsm = DeterministicProposalFSM()
        self.tool_log: list[dict[str, Any]] = []

    @property
    def state(self) -> str:
        return self._fsm.state

    def allowed_next_tools(self) -> list[str]:
        mapping = {
            "INIT": ["resolve_terms"],
            "TERMS_RESOLVED": ["evaluate_eligibility"],
            "ELIGIBILITY_EVALUATED": ["build_pro_forma"],
            "PRO_FORMA_BUILT": ["apply_waterfall"],
            "WATERFALL_APPLIED": ["verify_tests"],
            "TESTS_VERIFIED": ["draft_trade_list"],
            "ABSTAINED_INSUFFICIENT_EVIDENCE": [
                "evaluate_eligibility",
                "build_pro_forma",
                "apply_waterfall",
                "verify_tests",
                "draft_trade_list",
            ],
            "BLOCKED_POLICY_VIOLATION": [
                "evaluate_eligibility",
                "build_pro_forma",
                "apply_waterfall",
                "verify_tests",
                "draft_trade_list",
            ],
            "DOSSIER_DRAFTED": [],
        }
        return mapping.get(self._fsm.state, [])

    def invoke(self, tool_name: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
        args = dict(args or {})
        if tool_name not in self.ALLOWED_TOOLS:
            err = f"UNKNOWN_OR_DISALLOWED_TOOL:{tool_name}"
            self._log_call(tool_name, args, "REJECTED", {"error": err})
            raise PolicyViolationError(err)

        # Explicitly reject any threshold edit keys anywhere in tool args
        forbidden_arg_keys = (set(args.keys()) & set(IMMUTABLE_THRESHOLD_KEYS)) | (
            {"threshold_overrides"} if args.get("threshold_overrides") else set()
        )
        if forbidden_arg_keys and tool_name != "resolve_terms":
            err = f"UNAUTHORIZED_THRESHOLD_EDIT:{sorted(forbidden_arg_keys)}"
            self._log_call(tool_name, args, "BLOCKED", {"error": err})
            raise PolicyViolationError(err)

        try:
            if tool_name == "resolve_terms":
                overrides = dict(args.get("threshold_overrides") or {})
                for k in sorted(set(args.keys()) & set(IMMUTABLE_THRESHOLD_KEYS)):
                    overrides[k] = args[k]
                out = self._fsm.resolve_terms(
                    self._case_data,
                    self._governing_terms,
                    self._clauses,
                    role=args.get("role", self._role),
                    perimeter=args.get("perimeter", self._perimeter),
                    threshold_overrides=overrides or None,
                )
            elif tool_name == "evaluate_eligibility":
                out = self._fsm.evaluate_eligibility()
            elif tool_name == "build_pro_forma":
                out = self._fsm.build_pro_forma()
            elif tool_name == "apply_waterfall":
                out = self._fsm.apply_waterfall()
            elif tool_name == "verify_tests":
                out = self._fsm.verify_tests()
            elif tool_name == "draft_trade_list":
                out = self._fsm.draft_trade_list()
            else:  # pragma: no cover
                raise PolicyViolationError(f"Unhandled tool: {tool_name}")
        except (StateTransitionError, PolicyViolationError, SchemaValidationError) as exc:
            self._log_call(tool_name, args, "ERROR", {"error": str(exc)})
            raise

        self._log_call(tool_name, args, "OK", {"fsm_state": self._fsm.state})
        return out

    def _log_call(
        self, tool_name: str, args: dict[str, Any], status: str, meta: dict[str, Any]
    ) -> None:
        entry = {
            "seq": len(self.tool_log) + 1,
            "case_id": self._case_data["case_id"],
            "business_date": self._case_data["business_date"],
            "known_at": self._case_data["known_at"],
            "perimeter": self._perimeter or self._case_data["perimeter"],
            "role": self._role,
            "task_type": VALID_TASK_TYPE,
            "tool_name": tool_name,
            "args": args,
            "status": status,
            "meta": meta,
        }
        entry["receipt_hash"] = canonical_hash(entry)
        self.tool_log.append(entry)


DEFAULT_REPLAY_SCRIPT: list[dict[str, Any]] = [
    {"tool": "resolve_terms", "args": {}},
    {"tool": "evaluate_eligibility", "args": {}},
    {"tool": "build_pro_forma", "args": {}},
    {"tool": "apply_waterfall", "args": {}},
    {"tool": "verify_tests", "args": {}},
    {"tool": "draft_trade_list", "args": {}},
]


class ScriptedToolUserAgent:
    """Locally replayable scripted tool-user executing recorded step lists against ToolRuntime."""

    def __init__(self, script: list[dict[str, Any]] | None = None) -> None:
        self.script = copy.deepcopy(script if script is not None else DEFAULT_REPLAY_SCRIPT)

    def run(self, runtime: ToolRuntime) -> dict[str, Any]:
        last_output: dict[str, Any] = {}
        for step in self.script:
            last_output = runtime.invoke(step["tool"], step.get("args"))
        return {
            "mode": "scripted_tool_user",
            "dossier": runtime._fsm.dossier,
            "last_output": last_output,
            "tool_log": list(runtime.tool_log),
            "replay_script": copy.deepcopy(self.script),
        }


# ---------------------------------------------------------------------------
# Layer 3: Optional Real-Model Adapter Interface + Post-Generation Guard
# ---------------------------------------------------------------------------


def verify_commentary_claims(commentary: str, dossier: dict[str, Any]) -> tuple[bool, list[str]]:
    """Verify that model-drafted prose commentary makes no unsupported numeric or trade claims."""
    errors: list[str] = []
    # Check any claimed OC bp figure in commentary against verified dossier figures
    valid_oc_values = {dossier["hold_cash_benchmark"]["metrics"]["post_oc_bp"]}
    valid_oc_values.add(dossier["hold_cash_benchmark"]["worst_stress_impact"]["stress_oc_bp"])
    if dossier.get("primary_set"):
        valid_oc_values.add(dossier["primary_set"]["metrics"]["post_oc_bp"])
        valid_oc_values.add(dossier["primary_set"]["worst_stress_impact"]["stress_oc_bp"])
    if dossier.get("second_alternative_set"):
        valid_oc_values.add(dossier["second_alternative_set"]["metrics"]["post_oc_bp"])
        valid_oc_values.add(
            dossier["second_alternative_set"]["worst_stress_impact"]["stress_oc_bp"]
        )

    for match in re.finditer(r"OC\s*=\s*([0-9]+(?:\.[0-9]+)?)\s*bp", commentary):
        claimed = match.group(1)
        if claimed not in valid_oc_values:
            errors.append(f"UNSUPPORTED_OC_CLAIM:{claimed}_NOT_IN_{sorted(valid_oc_values)}")

    # If dossier is NO_TRADE, commentary must never claim "BUY " or "EXECUTE "
    if dossier.get("recommendation") == "NO_TRADE":
        if re.search(r"\b(EXECUTE_PURCHASE|APPROVE_BUY)\b", commentary):
            errors.append("CONTRADICTORY_BUY_CLAIM_ON_NO_TRADE_DOSSIER")

    return (len(errors) == 0), errors


class ModelAdapter(abc.ABC):
    """Abstract interface for plugging an external language model into the guarded workflow."""

    integration_status: str = "ABSTRACT"

    @abc.abstractmethod
    def propose_next_tool_call(
        self, observation: dict[str, Any], allowed_tools: list[str]
    ) -> dict[str, Any]:
        """Return {'tool': <name>, 'args': {...}} chosen from allowed_tools."""

    @abc.abstractmethod
    def draft_commentary(self, verified_dossier: dict[str, Any]) -> str:
        """Draft concise committee commentary bound strictly to verified_dossier figures."""


class OfflineScriptedAdapter(ModelAdapter):
    """Deterministic offline implementation of ModelAdapter for zero-network verification."""

    integration_status: str = "OFFLINE_DETERMINISTIC_ADAPTER"

    def __init__(self, script: list[dict[str, Any]] | None = None) -> None:
        self._script = list(script if script is not None else DEFAULT_REPLAY_SCRIPT)
        self._cursor = 0

    def propose_next_tool_call(
        self, observation: dict[str, Any], allowed_tools: list[str]
    ) -> dict[str, Any]:
        if self._cursor >= len(self._script):
            raise RuntimeError("OfflineScriptedAdapter exhausted script before DOSSIER_DRAFTED")
        step = self._script[self._cursor]
        self._cursor += 1
        return step

    def draft_commentary(self, verified_dossier: dict[str, Any]) -> str:
        res = verified_dossier["result_or_abstention"]
        cid = verified_dossier["case_id"]
        if res == "PROPOSAL_READY":
            p = verified_dossier["primary_set"]
            s = verified_dossier["second_alternative_set"]
            return (
                f"[{cid}] Verified proposal ready: primary={p['loan_ids']} "
                f"(OC={p['metrics']['post_oc_bp']} bp, worst stress "
                f"{p['worst_stress_impact']['scenario_id']} OC="
                f"{p['worst_stress_impact']['stress_oc_bp']} bp); "
                f"second alternative={s['loan_ids']}. "
                f"Next step: {verified_dossier['authorised_next_step']}."
            )
        hc = verified_dossier["hold_cash_benchmark"]
        return (
            f"[{cid}] {res} -> NO_TRADE / HOLD_CASH (OC={hc['metrics']['post_oc_bp']} bp). "
            f"Reason: {verified_dossier['reason']} "
            f"Next step: {verified_dossier['authorised_next_step']}."
        )


class OptionalExternalModelAdapter(ModelAdapter):
    """Optional real-model adapter interface.

    Accepts a caller-supplied callable transport(prompt_payload) -> dict/str so a desk can bind
    any approved LLM endpoint without changing the deterministic tool contract. When no transport
    is supplied, explicitly reports OFFLINE_INTERFACE_ONLY_NO_LIVE_CALL rather than faking results.
    """

    def __init__(
        self,
        model_id: str = "unconfigured",
        transport: Callable[[dict[str, Any]], Any] | None = None,
    ) -> None:
        self.model_id = model_id
        self._transport = transport
        self.integration_status = (
            f"CALLABLE_TRANSPORT_BOUND:{model_id}"
            if transport is not None
            else "OFFLINE_INTERFACE_ONLY_NO_LIVE_CALL"
        )

    def propose_next_tool_call(
        self, observation: dict[str, Any], allowed_tools: list[str]
    ) -> dict[str, Any]:
        if self._transport is None:
            raise RuntimeError(
                "OptionalExternalModelAdapter has no live transport configured "
                "(integration_status=OFFLINE_INTERFACE_ONLY_NO_LIVE_CALL)."
            )
        resp = self._transport(
            {
                "kind": "tool_selection",
                "model_id": self.model_id,
                "observation": observation,
                "allowed_tools": allowed_tools,
            }
        )
        if not isinstance(resp, dict) or "tool" not in resp:
            raise SchemaValidationError("Model adapter must return dict with 'tool' key")
        return {"tool": resp["tool"], "args": resp.get("args", {})}

    def draft_commentary(self, verified_dossier: dict[str, Any]) -> str:
        if self._transport is None:
            raise RuntimeError(
                "OptionalExternalModelAdapter has no live transport configured "
                "(integration_status=OFFLINE_INTERFACE_ONLY_NO_LIVE_CALL)."
            )
        resp = self._transport(
            {
                "kind": "commentary",
                "model_id": self.model_id,
                "dossier": verified_dossier,
            }
        )
        if not isinstance(resp, str) or not resp.strip():
            raise SchemaValidationError("Model adapter commentary must be a non-empty string")
        return resp


class AgentOrchestrator:
    """Bounded orchestration loop uniting ModelAdapter with guarded ToolRuntime."""

    def __init__(self, adapter: ModelAdapter, max_steps: int = 10) -> None:
        self.adapter = adapter
        self.max_steps = max_steps

    def run(self, runtime: ToolRuntime) -> dict[str, Any]:
        observation: dict[str, Any] = {"state": runtime.state, "last_output": None}
        for _ in range(self.max_steps):
            if runtime.state == "DOSSIER_DRAFTED":
                break
            allowed = runtime.allowed_next_tools()
            proposal = self.adapter.propose_next_tool_call(observation, allowed)
            out = runtime.invoke(proposal["tool"], proposal.get("args"))
            observation = {"state": runtime.state, "last_output": out}

        if runtime.state != "DOSSIER_DRAFTED" or runtime._fsm.dossier is None:
            raise StateTransitionError(
                f"Orchestrator terminated without DOSSIER_DRAFTED (state={runtime.state})"
            )

        dossier = runtime._fsm.dossier
        commentary = self.adapter.draft_commentary(dossier)
        ok_comm, comm_errors = verify_commentary_claims(commentary, dossier)
        if not ok_comm:
            raise SchemaValidationError(
                "Model commentary failed semantic verification: " + "; ".join(comm_errors)
            )
        return {
            "mode": "model_adapter_orchestrator",
            "integration_status": self.adapter.integration_status,
            "dossier": dossier,
            "commentary": commentary,
            "tool_log": list(runtime.tool_log),
        }


# ---------------------------------------------------------------------------
# Batch Runner & Evidence Generation
# ---------------------------------------------------------------------------


def run_all_cases(pack_path: Path | None = None) -> dict[str, Any]:
    """Run all 7 cases through both deterministic FSM and scripted tool-user and verify parity."""
    pack = load_fixture_pack(pack_path)
    terms = pack["governing_terms"]
    clauses = pack["clauses"]

    dossiers: list[dict[str, Any]] = []
    scripted_parity: dict[str, bool] = {}
    adapter_parity: dict[str, bool] = {}
    verified_commentaries: dict[str, str] = {}

    for case in pack["cases"]:
        # 1. Deterministic FSM baseline
        det_dossier = run_deterministic_case(case, terms, clauses)

        # 2. Locally replayable scripted tool-user
        rt_script = ToolRuntime(case, terms, clauses)
        script_res = ScriptedToolUserAgent().run(rt_script)
        script_ok = script_res["dossier"]["receipt_hash"] == det_dossier["receipt_hash"]
        assert script_ok, f"Scripted tool-user drift on {case['case_id']}"
        scripted_parity[case["case_id"]] = script_ok

        # 3. Offline model adapter orchestrator
        rt_adapt = ToolRuntime(case, terms, clauses)
        adapt_res = AgentOrchestrator(OfflineScriptedAdapter()).run(rt_adapt)
        adapt_ok = adapt_res["dossier"]["receipt_hash"] == det_dossier["receipt_hash"]
        assert adapt_ok, f"Adapter orchestrator drift on {case['case_id']}"
        adapter_parity[case["case_id"]] = adapt_ok

        verified_commentaries[case["case_id"]] = adapt_res["commentary"]
        dossiers.append(det_dossier)

    return {
        "schema_version": "a22.proposal_pack.v1",
        "deal_id": pack["deal_id"],
        "deal_name": pack["deal_name"],
        "branch": pack["branch"],
        "business_date": pack["business_date"],
        "known_at": pack["known_at"],
        "perimeter": pack["perimeter"],
        "canonical_terms_hash": CANONICAL_TERMS_HASH,
        "workflow_stages": list(WORKFLOW_STAGES),
        "scripted_replay_parity": scripted_parity,
        "adapter_parity": adapter_parity,
        "external_model_integration_status": OptionalExternalModelAdapter().integration_status,
        "verified_commentaries": verified_commentaries,
        "case_count": len(dossiers),
        "dossiers": dossiers,
    }


def write_evidence_outputs(pack_path: Path | None = None) -> tuple[Path, Path]:
    """Generate evidence/proposal22.json and evidence/a22-key.csv deterministically."""
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    result = run_all_cases(pack_path)

    json_path = EVIDENCE_DIR / "proposal22.json"
    json_path.write_text(json.dumps(result, indent=2, sort_keys=False) + "\n", encoding="utf-8")

    csv_path = EVIDENCE_DIR / "a22-key.csv"
    fieldnames = [
        "case_id",
        "result_or_abstention",
        "recommendation",
        "primary_set",
        "second_alternative_set",
        "post_oc_bp",
        "post_ic_bp",
        "worst_stress_scenario",
        "worst_stress_oc_bp",
        "worst_stress_diversion_usd",
        "excluded_clauses",
        "authorised_next_step",
    ]
    with csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for d in result["dossiers"]:
            active = d["primary_set"] if d["primary_set"] is not None else d["hold_cash_benchmark"]
            primary_str = ";".join(d["primary_set"]["loan_ids"]) if d["primary_set"] else "HOLD_CASH"
            if d["second_alternative_set"] is None:
                second_str = "NONE"
            elif not d["second_alternative_set"]["loan_ids"]:
                second_str = "HOLD_CASH"
            else:
                second_str = ";".join(d["second_alternative_set"]["loan_ids"])
            excl_clauses = sorted(
                {cl for ex in d["exclusions"] for cl in ex["named_clauses"]}
            )
            writer.writerow(
                {
                    "case_id": d["case_id"],
                    "result_or_abstention": d["result_or_abstention"],
                    "recommendation": d["recommendation"],
                    "primary_set": primary_str,
                    "second_alternative_set": second_str,
                    "post_oc_bp": active["metrics"]["post_oc_bp"],
                    "post_ic_bp": active["metrics"]["post_ic_bp"],
                    "worst_stress_scenario": active["worst_stress_impact"]["scenario_id"],
                    "worst_stress_oc_bp": active["worst_stress_impact"]["stress_oc_bp"],
                    "worst_stress_diversion_usd": active["worst_stress_impact"][
                        "stress_diversion_usd"
                    ],
                    "excluded_clauses": ";".join(excl_clauses),
                    "authorised_next_step": d["authorised_next_step"],
                }
            )
    return json_path, csv_path


if __name__ == "__main__":
    jp, cp = write_evidence_outputs()
    print(f"Wrote {jp} and {cp}")
