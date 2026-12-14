"""Chapter 18 constrained selection laboratory for North Quay 1 (branch S18).

Standard-library Python with exact Fraction arithmetic. Approved S18 fixtures only.
Covers:
  1. Required Investigation 4: 5-loan binary universe (2^5 = 32 exact subsets)
     comparing greedy selection (blocked by Loan G1) against exact optimum (P1 + P2).
  2. Hidden Acceptance Case: two independently feasible healthcare loans (A, B)
     whose pair breaches the 25% cap, an unrated alternative (C) referred rather
     than admitted, retained feasible singletons (A), (B), and explicit value of
     holding permitted cash.
  3. Exhaustive Infeasibility Proof: tightened 5-loan fixture where all 32/32
     subsets fail at least one constraint, contrasted with budget-capped search
     timeouts (PROVEN_INFEASIBLE vs TIMEOUT_NO_INCUMBENT).
  4. Linearisation of Weighted-Average Constraints: algebraic clearing of the
     positive denominator sum(w_i * (r_i - R_min) * x_i) >= 0 with explicit
     sum(w_i * x_i) > 0 check and independent verification outside the optimiser.
"""
from __future__ import annotations

import csv
import json
import sys
from dataclasses import dataclass
from fractions import Fraction as F
from pathlib import Path

BRANCH_METADATA = {
    "deal": "North Quay 1",
    "branch": "S18",
    "as_of_utc": "2027-05-03T12:00:00Z",
    "currency": "USD",
    "arithmetic": "exact_fraction_standard_library",
}

NORTH_QUAY_S18_U5 = {
    "name": "North Quay 1 (S18-U5 Investigation 4)",
    "deal": "North Quay 1",
    "branch": "S18",
    "as_of_utc": "2027-05-03T12:00:00Z",
    "currency": "USD",
    "test_base": 100_000_000,
    "cash_budget": 10_000_000,
    "min_deploy": 0,
    "existing_healthcare": 19_000_000,
    "healthcare_cap_pct": F(25, 100),
    "max_wal": F(3, 1),
    "min_was_bps": F(380, 1),
    "obligor_cap": 6_000_000,
    "cash_yield_bps": F(250, 1),
    "require_effective_rating": True,
}

NORTH_QUAY_S18_HIDDEN = {
    "name": "North Quay 1 (S18-H Hidden Acceptance Case)",
    "deal": "North Quay 1",
    "branch": "S18",
    "as_of_utc": "2027-05-03T12:00:00Z",
    "currency": "USD",
    "test_base": 100_000_000,
    "cash_budget": 10_000_000,
    "min_deploy": 0,
    "existing_healthcare": 20_000_000,
    "healthcare_cap_pct": F(25, 100),
    "max_wal": F(3, 1),
    "min_was_bps": F(380, 1),
    "obligor_cap": 6_000_000,
    "cash_yield_bps": F(250, 1),
    "require_effective_rating": True,
}

NORTH_QUAY_S18_INFEASIBLE = {
    "name": "North Quay 1 (S18-INF Tightened Infeasibility Proof)",
    "deal": "North Quay 1",
    "branch": "S18",
    "as_of_utc": "2027-05-03T12:00:00Z",
    "currency": "USD",
    "test_base": 100_000_000,
    "cash_budget": 10_000_000,
    "min_deploy": 5_000_000,
    "existing_healthcare": 21_000_000,
    "healthcare_cap_pct": F(25, 100),
    "max_wal": F(3, 1),
    "min_was_bps": F(420, 1),
    "obligor_cap": 6_000_000,
    "cash_yield_bps": F(250, 1),
    "require_effective_rating": True,
}


@dataclass(frozen=True)
class CandidateLoan:
    loan_id: str
    obligor_id: str
    obligor_name: str
    sector: str
    par: int
    price_pct: F
    spread_bps: F
    wal_years: F
    existing_obligor_par: int
    effective_rating: str
    rating_status: str
    eligible: bool

    @property
    def cash_cost(self) -> F:
        return F(self.par) * self.price_pct / F(100)

    @property
    def annual_spread_dollars(self) -> F:
        return F(self.par) * self.spread_bps / F(10_000)

    @property
    def has_effective_rating(self) -> bool:
        return bool(self.effective_rating.strip()) and self.rating_status == "EFFECTIVE"


def _parse_nonneg_int(raw: str, field: str) -> int:
    if not isinstance(raw, str) or not raw.isascii() or not raw.isdigit():
        raise ValueError(f"invalid non-negative integer for {field}: {raw!r}")
    return int(raw)


def _parse_fraction(raw: str, field: str) -> F:
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError(f"invalid rational number for {field}: {raw!r}")
    try:
        val = F(raw.strip())
    except ValueError as exc:
        raise ValueError(f"invalid rational number for {field}: {raw!r}") from exc
    if val < 0:
        raise ValueError(f"{field} must be non-negative: {raw!r}")
    return val


def _parse_bool(raw: str, field: str) -> bool:
    s = raw.strip().lower()
    if s == "true":
        return True
    if s == "false":
        return False
    raise ValueError(f"invalid boolean for {field}: {raw!r}")


def _validate_terms(terms: dict) -> None:
    if terms["test_base"] <= 0:
        raise ValueError("test_base must be positive")
    if terms["cash_budget"] < 0:
        raise ValueError("cash_budget must be non-negative")
    if terms["min_deploy"] < 0 or terms["min_deploy"] > terms["cash_budget"]:
        raise ValueError("min_deploy must be in [0, cash_budget]")
    if terms["existing_healthcare"] < 0:
        raise ValueError("existing_healthcare must be non-negative")
    if not (F(0) <= F(terms["healthcare_cap_pct"]) <= F(1)):
        raise ValueError("healthcare_cap_pct must be in [0, 1]")
    if F(terms["max_wal"]) <= 0:
        raise ValueError("max_wal must be positive")
    if F(terms["min_was_bps"]) < 0:
        raise ValueError("min_was_bps must be non-negative")
    if terms["obligor_cap"] <= 0:
        raise ValueError("obligor_cap must be positive")
    if F(terms["cash_yield_bps"]) < 0:
        raise ValueError("cash_yield_bps must be non-negative")


def load_loans(csv_path: Path | str) -> list[CandidateLoan]:
    """Load and strictly validate a candidate loan CSV fixture."""
    path = Path(csv_path)
    with path.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    if not rows:
        raise ValueError(f"empty loan fixture: {path}")
    seen_ids: set[str] = set()
    loans: list[CandidateLoan] = []
    for row in rows:
        loan_id = row["loan_id"].strip()
        if not loan_id or loan_id in seen_ids:
            raise ValueError(f"invalid or duplicate loan_id: {loan_id!r}")
        seen_ids.add(loan_id)
        par = _parse_nonneg_int(row["par"], "par")
        if par <= 0:
            raise ValueError(f"par must be positive for {loan_id}")
        price_pct = _parse_fraction(row["price_pct"], "price_pct")
        if price_pct <= 0:
            raise ValueError(f"price_pct must be positive for {loan_id}")
        spread_bps = _parse_fraction(row["spread_bps"], "spread_bps")
        wal_years = _parse_fraction(row["wal_years"], "wal_years")
        existing_obligor_par = _parse_nonneg_int(row["existing_obligor_par"], "existing_obligor_par")
        eligible = _parse_bool(row["eligible"], "eligible")
        loans.append(
            CandidateLoan(
                loan_id=loan_id,
                obligor_id=row["obligor_id"].strip(),
                obligor_name=row["obligor_name"].strip(),
                sector=row["sector"].strip(),
                par=par,
                price_pct=price_pct,
                spread_bps=spread_bps,
                wal_years=wal_years,
                existing_obligor_par=existing_obligor_par,
                effective_rating=row["effective_rating"].strip(),
                rating_status=row["rating_status"].strip(),
                eligible=eligible,
            )
        )
    return loans


def load_all(folder: Path | str | None = None) -> dict[str, list[CandidateLoan]]:
    """Load all three Chapter 18 CSV fixtures."""
    root = Path(folder) if folder is not None else Path(__file__).parent / "s18"
    return {
        "universe5": load_loans(root / "universe5.csv"),
        "hidden_case": load_loans(root / "hidden_case.csv"),
        "infeasible": load_loans(root / "infeasible.csv"),
    }


def _fstr(val: F | None) -> str | None:
    return None if val is None else str(val)


def _round_dec(val: F | None, digits: int = 4) -> float | None:
    return None if val is None else round(float(val), digits)


def check_linearised_weighted_average(
    weights: list[F],
    rates: list[F],
    threshold: F,
    direction: str,
) -> dict:
    """Explicitly clear denominator sum(w_i) > 0 and verify linearised vs direct ratio.

    direction == 'ge': sum(w_i * r_i) / sum(w_i) >= threshold
                       <=> sum(w_i * (r_i - threshold)) >= 0   (when sum(w_i) > 0)
    direction == 'le': sum(w_i * r_i) / sum(w_i) <= threshold
                       <=> sum(w_i * (threshold - r_i)) >= 0   (when sum(w_i) > 0)
    """
    if len(weights) != len(rates):
        raise ValueError("weights and rates must have identical length")
    if direction not in ("ge", "le"):
        raise ValueError("direction must be 'ge' or 'le'")

    denom = sum(weights, F(0))
    numer = sum((w * r for w, r in zip(weights, rates)), F(0))

    if direction == "ge":
        linear_slack = sum((w * (r - threshold) for w, r in zip(weights, rates)), F(0))
    else:
        linear_slack = sum((w * (threshold - r) for w, r in zip(weights, rates)), F(0))

    if denom == 0:
        return {
            "denominator": str(denom),
            "denominator_positive": False,
            "ratio_defined": False,
            "direct_ratio": None,
            "direct_passes": None,
            "linear_slack": str(linear_slack),
            "raw_linear_passes_if_unguarded": bool(linear_slack >= 0),
            "algebraic_identity_exact": True,
            "equivalence_holds": None,
            "guard_message": "Denominator sum(w_i * x_i) == 0; ratio undefined (do not clear zero denominator).",
        }

    direct_ratio = numer / denom
    direct_passes = (direct_ratio >= threshold) if direction == "ge" else (direct_ratio <= threshold)
    linear_passes = linear_slack >= 0

    if direction == "ge":
        expected_slack = denom * (direct_ratio - threshold)
    else:
        expected_slack = denom * (threshold - direct_ratio)

    identity_exact = linear_slack == expected_slack
    equivalence = (direct_passes == linear_passes) if denom > 0 else (direct_passes != linear_passes or linear_slack == 0)

    return {
        "denominator": str(denom),
        "denominator_positive": bool(denom > 0),
        "ratio_defined": True,
        "direct_ratio": str(direct_ratio),
        "direct_ratio_float": round(float(direct_ratio), 6),
        "direct_passes": bool(direct_passes),
        "linear_slack": str(linear_slack),
        "linear_passes": bool(linear_passes),
        "algebraic_identity_exact": bool(identity_exact),
        "equivalence_holds": bool(direct_passes == linear_passes),
        "guard_message": (
            "Positive denominator verified; linearisation exact."
            if denom > 0
            else "Negative denominator reverses inequality sign; linearisation invalid."
        ),
    }


def negative_denominator_counterexample() -> dict:
    """Demonstrate why proving sum(w_i * x_i) > 0 is mandatory before clearing denominator."""
    # Suppose weights are [-10, +4] so denominator W = -6 < 0, rates [500, 350], R_min = 380.
    # Direct ratio = (-5000 + 1400) / (-6) = (-3600) / (-6) = 600 >= 380 (direct PASS),
    # yet naive linearised sum(w_i * (r_i - 380)) = (-10)*(120) + 4*(-30) = -1320 < 0 (linear FAIL)!
    weights = [F(-10), F(4)]
    rates = [F(500), F(350)]
    threshold = F(380)
    res = check_linearised_weighted_average(weights, rates, threshold, direction="ge")
    assert res["denominator_positive"] is False
    assert res["direct_passes"] is True
    assert res["linear_passes"] is False
    assert res["equivalence_holds"] is False
    return res


def evaluate_subset(selected: list[CandidateLoan], terms: dict) -> dict:
    """External deterministic deal-test evaluator (independent of any search/optimiser)."""
    _validate_terms(terms)
    loan_ids = [loan.loan_id for loan in selected]
    total_par = sum((loan.par for loan in selected), 0)
    cash_spent = sum((loan.cash_cost for loan in selected), F(0))
    held_cash = F(terms["cash_budget"]) - cash_spent

    hc_add = sum((loan.par for loan in selected if loan.sector == "Healthcare"), 0)
    hc_total = terms["existing_healthcare"] + hc_add
    hc_cap_dollars = F(terms["test_base"]) * F(terms["healthcare_cap_pct"])
    hc_share_pct = F(hc_total, terms["test_base"]) * F(100)

    # Obligor concentration (aggregating shared obligor IDs + existing obligor balances)
    obligor_totals: dict[str, int] = {}
    obligor_existing_seen: dict[str, int] = {}
    for loan in selected:
        if loan.obligor_id not in obligor_existing_seen:
            obligor_existing_seen[loan.obligor_id] = loan.existing_obligor_par
            obligor_totals[loan.obligor_id] = loan.existing_obligor_par
        else:
            if obligor_existing_seen[loan.obligor_id] != loan.existing_obligor_par:
                raise ValueError(
                    f"inconsistent existing_obligor_par for {loan.obligor_id}"
                )
        obligor_totals[loan.obligor_id] += loan.par
    max_obligor_exposure = max(obligor_totals.values(), default=0)

    # Eligibility and effective rating checks
    unrated_ids = [loan.loan_id for loan in selected if not loan.has_effective_rating]
    ineligible_ids = [loan.loan_id for loan in selected if not loan.eligible]

    # Weighted-average checks (direct + linearised with explicit denominator guard)
    weights = [F(loan.par) for loan in selected]
    spreads = [loan.spread_bps for loan in selected]
    wals = [loan.wal_years for loan in selected]

    was_check = check_linearised_weighted_average(
        weights, spreads, F(terms["min_was_bps"]), direction="ge"
    )
    wal_check = check_linearised_weighted_average(
        weights, wals, F(terms["max_wal"]), direction="le"
    )

    was_bps = F(was_check["direct_ratio"]) if was_check["ratio_defined"] else None
    wal_years = F(wal_check["direct_ratio"]) if wal_check["ratio_defined"] else None

    # Binding / failing constraints list (ordered deterministically)
    binding: list[str] = []
    if terms.get("require_effective_rating", True) and unrated_ids:
        binding.append("missing_effective_rating")
    if ineligible_ids and not unrated_ids:
        binding.append("ineligible_asset")
    if cash_spent > F(terms["cash_budget"]):
        binding.append("cash_budget")
    if cash_spent < F(terms["min_deploy"]):
        binding.append("min_deploy")
    if F(hc_total) > hc_cap_dollars:
        binding.append("healthcare_cap")
    if max_obligor_exposure > terms["obligor_cap"]:
        binding.append("obligor_cap")
    if was_check["denominator_positive"]:
        assert was_check["equivalence_holds"], "WAS linearisation mismatch"
        if not was_check["direct_passes"]:
            binding.append("min_was")
    if wal_check["denominator_positive"]:
        assert wal_check["equivalence_holds"], "WAL linearisation mismatch"
        if not wal_check["direct_passes"]:
            binding.append("max_wal")

    feasible = len(binding) == 0

    spread_dollars = sum((loan.annual_spread_dollars for loan in selected), F(0))
    cash_carry_dollars = max(F(0), held_cash) * F(terms["cash_yield_bps"]) / F(10_000)
    combined_carry_dollars = spread_dollars + cash_carry_dollars

    if feasible:
        disposition = "HOLD_CASH" if not selected else "FEASIBLE"
    elif "missing_effective_rating" in binding and len(binding) == 1:
        disposition = "REFER_UNRATED"
    elif "missing_effective_rating" in binding:
        disposition = "REJECT_AND_REFER_UNRATED"
    else:
        disposition = "REJECTED"

    return {
        "loan_ids": loan_ids,
        "subset_label": ";".join(loan_ids) if loan_ids else "NONE",
        "size": len(selected),
        "feasible": feasible,
        "disposition": disposition,
        "binding_constraints": binding,
        "unrated_ids": unrated_ids,
        "total_par": total_par,
        "cash_spent": _fstr(cash_spent),
        "cash_spent_usd": _round_dec(cash_spent, 2),
        "held_cash": _fstr(held_cash),
        "held_cash_usd": _round_dec(held_cash, 2),
        "healthcare_add": hc_add,
        "healthcare_total": hc_total,
        "healthcare_share_pct": _round_dec(hc_share_pct, 4),
        "healthcare_cap_dollars": _fstr(hc_cap_dollars),
        "obligor_totals": dict(sorted(obligor_totals.items())),
        "max_obligor_exposure": max_obligor_exposure,
        "was_bps": _fstr(was_bps),
        "was_bps_float": _round_dec(was_bps, 4),
        "wal_years": _fstr(wal_years),
        "wal_years_float": _round_dec(wal_years, 4),
        "spread_dollars": _fstr(spread_dollars),
        "spread_dollars_usd": _round_dec(spread_dollars, 2),
        "cash_carry_dollars": _fstr(cash_carry_dollars),
        "cash_carry_dollars_usd": _round_dec(cash_carry_dollars, 2),
        "combined_carry_dollars": _fstr(combined_carry_dollars),
        "combined_carry_dollars_usd": _round_dec(combined_carry_dollars, 2),
        "linearisation": {
            "was": was_check,
            "wal": wal_check,
        },
    }


def enumerate_all_subsets(
    loans: list[CandidateLoan],
    terms: dict,
    objective: str = "spread_dollars",
) -> dict:
    """Exhaustively evaluate all 2^n subsets deterministically."""
    _validate_terms(terms)
    n = len(loans)
    if n > 12:
        raise ValueError("exhaustive enumeration fixture capped at n <= 12")
    if objective not in ("spread_dollars", "combined_carry_dollars"):
        raise ValueError(f"unsupported objective: {objective}")

    records = []
    feasible_records = []
    infeasible_records = []
    constraint_failure_counts: dict[str, int] = {}

    for mask in range(1 << n):
        chosen = [loans[i] for i in range(n) if (mask >> i) & 1]
        ev = evaluate_subset(chosen, terms)
        ev["bitmask"] = f"{mask:0{n}b}"
        ev["index"] = mask
        records.append(ev)
        if ev["feasible"]:
            feasible_records.append(ev)
        else:
            infeasible_records.append(ev)
            for c in ev["binding_constraints"]:
                constraint_failure_counts[c] = constraint_failure_counts.get(c, 0) + 1

    if feasible_records:
        best = max(
            feasible_records,
            key=lambda r: (
                F(r[objective]),
                F(r["combined_carry_dollars"]),
                -F(r["cash_spent"]),
                r["subset_label"],
            ),
        )
        status = "OPTIMAL"
    else:
        best = None
        status = "PROVEN_INFEASIBLE"

    return {
        "terms_name": terms["name"],
        "n_loans": n,
        "total_subsets": 1 << n,
        "checked_subsets": len(records),
        "status": status,
        "objective": objective,
        "feasible_count": len(feasible_records),
        "infeasible_count": len(infeasible_records),
        "constraint_failure_counts": dict(sorted(constraint_failure_counts.items())),
        "optimum": best,
        "feasible_subsets": sorted(
            feasible_records,
            key=lambda r: (F(r[objective]), r["subset_label"]),
            reverse=True,
        ),
        "all_subsets": records,
    }


def greedy_select(
    loans: list[CandidateLoan],
    terms: dict,
    rank_by: str = "spread_bps",
) -> dict:
    """Deterministic greedy selection by descending spread_bps or annual_spread_dollars."""
    _validate_terms(terms)
    if rank_by == "spread_bps":
        key_fn = lambda loan: (loan.spread_bps, loan.annual_spread_dollars, loan.loan_id)
    elif rank_by == "spread_dollars":
        key_fn = lambda loan: (loan.annual_spread_dollars, loan.spread_bps, loan.loan_id)
    else:
        raise ValueError(f"unsupported greedy rank_by: {rank_by}")

    ordered = sorted(loans, key=key_fn, reverse=True)
    selected: list[CandidateLoan] = []
    trace = []

    for loan in ordered:
        trial = selected + [loan]
        ev = evaluate_subset(trial, terms)
        if ev["feasible"]:
            selected.append(loan)
            trace.append(
                {
                    "loan_id": loan.loan_id,
                    "spread_bps": str(loan.spread_bps),
                    "annual_spread_dollars": str(loan.annual_spread_dollars),
                    "action": "ACCEPTED",
                    "binding_constraints": [],
                }
            )
        else:
            trace.append(
                {
                    "loan_id": loan.loan_id,
                    "spread_bps": str(loan.spread_bps),
                    "annual_spread_dollars": str(loan.annual_spread_dollars),
                    "action": "REJECTED",
                    "binding_constraints": ev["binding_constraints"],
                }
            )

    final_eval = evaluate_subset(selected, terms)
    return {
        "rank_by": rank_by,
        "order": [loan.loan_id for loan in ordered],
        "trace": trace,
        "result": final_eval,
    }


def budget_capped_search(
    loans: list[CandidateLoan],
    terms: dict,
    max_nodes: int,
    start_order: str = "desc_mask",
    objective: str = "spread_dollars",
) -> dict:
    """Deterministic partial search illustrating solver timeout vs proven infeasibility.

    Evaluates at most `max_nodes` binary states. If fewer than 2^n states are checked:
      - If a feasible incumbent was found -> TIMEOUT_INCUMBENT_NOT_PROVEN_OPTIMAL
      - If no feasible incumbent was found -> TIMEOUT_NO_INCUMBENT (feasibility UNKNOWN!)
    Only when all 2^n states are exhausted with zero feasible states is the status
    PROVEN_INFEASIBLE.
    """
    _validate_terms(terms)
    if max_nodes < 1:
        raise ValueError("max_nodes must be >= 1")
    n = len(loans)
    total = 1 << n

    if start_order == "desc_mask":
        # High bitmasks (3-5 loans first) simulate exploring dense infeasible subtrees first
        masks = list(range(total - 1, -1, -1))
    elif start_order == "asc_mask":
        masks = list(range(total))
    else:
        raise ValueError(f"unsupported start_order: {start_order}")

    incumbent = None
    checked = 0
    for mask in masks:
        if checked >= max_nodes:
            break
        chosen = [loans[i] for i in range(n) if (mask >> i) & 1]
        ev = evaluate_subset(chosen, terms)
        ev["bitmask"] = f"{mask:0{n}b}"
        ev["index"] = mask
        checked += 1
        if ev["feasible"]:
            if incumbent is None or F(ev[objective]) > F(incumbent[objective]):
                incumbent = ev

    exhausted = checked == total
    if exhausted:
        status = "OPTIMAL" if incumbent is not None else "PROVEN_INFEASIBLE"
    else:
        status = (
            "TIMEOUT_INCUMBENT_NOT_PROVEN_OPTIMAL"
            if incumbent is not None
            else "TIMEOUT_NO_INCUMBENT"
        )

    return {
        "status": status,
        "max_nodes": max_nodes,
        "checked_nodes": checked,
        "total_nodes": total,
        "unchecked_nodes": total - checked,
        "exhausted": exhausted,
        "incumbent_subset": None if incumbent is None else incumbent["subset_label"],
        "incumbent_spread_dollars": None if incumbent is None else incumbent["spread_dollars"],
    }


def verify_outside_optimiser(
    loans: list[CandidateLoan],
    chosen_ids: list[str],
    terms: dict,
) -> dict:
    """Re-verify a proposed subset completely outside the optimiser/enumerator."""
    by_id = {loan.loan_id: loan for loan in loans}
    missing = [lid for lid in chosen_ids if lid not in by_id]
    if missing:
        raise ValueError(f"unknown loan ids: {missing}")
    if len(set(chosen_ids)) != len(chosen_ids):
        raise ValueError("duplicate loan ids in proposed subset")
    chosen = [by_id[lid] for lid in chosen_ids]
    ev = evaluate_subset(chosen, terms)
    return {
        "verified_outside_optimiser": True,
        "subset_label": ev["subset_label"],
        "feasible": ev["feasible"],
        "binding_constraints": ev["binding_constraints"],
        "spread_dollars": ev["spread_dollars"],
        "was_bps": ev["was_bps"],
        "wal_years": ev["wal_years"],
        "healthcare_total": ev["healthcare_total"],
        "cash_spent": ev["cash_spent"],
        "linearisation_was_exact": ev["linearisation"]["was"]["algebraic_identity_exact"],
        "linearisation_wal_exact": ev["linearisation"]["wal"]["algebraic_identity_exact"],
    }


def verify_weighted_average_linearisation(
    loans: list[CandidateLoan],
    terms: dict,
) -> dict:
    """Verify linearisation across all 2^n subsets plus negative-denominator counterexample."""
    n = len(loans)
    non_empty_checked = 0
    all_identities_exact = True
    all_equivalences_hold = True
    zero_denom_record = None

    for mask in range(1 << n):
        chosen = [loans[i] for i in range(n) if (mask >> i) & 1]
        weights = [F(loan.par) for loan in chosen]
        spreads = [loan.spread_bps for loan in chosen]
        wals = [loan.wal_years for loan in chosen]
        was_c = check_linearised_weighted_average(
            weights, spreads, F(terms["min_was_bps"]), direction="ge"
        )
        wal_c = check_linearised_weighted_average(
            weights, wals, F(terms["max_wal"]), direction="le"
        )
        if mask == 0:
            zero_denom_record = {"was": was_c, "wal": wal_c}
        else:
            non_empty_checked += 1
            all_identities_exact = (
                all_identities_exact
                and was_c["algebraic_identity_exact"]
                and wal_c["algebraic_identity_exact"]
            )
            all_equivalences_hold = (
                all_equivalences_hold
                and was_c["equivalence_holds"]
                and wal_c["equivalence_holds"]
            )

    return {
        "total_subsets": 1 << n,
        "non_empty_subsets_verified": non_empty_checked,
        "all_identities_exact": all_identities_exact,
        "all_equivalences_hold": all_equivalences_hold,
        "zero_denominator_guard": zero_denom_record,
        "negative_denominator_counterexample": negative_denominator_counterexample(),
    }


def run_investigation4(
    loans: list[CandidateLoan],
    terms: dict | None = None,
) -> dict:
    """Run Required Investigation 4: 5-loan exact enumeration vs greedy failure."""
    t = NORTH_QUAY_S18_U5 if terms is None else terms
    exact = enumerate_all_subsets(loans, t, objective="spread_dollars")
    greedy_bp = greedy_select(loans, t, rank_by="spread_bps")
    greedy_usd = greedy_select(loans, t, rank_by="spread_dollars")
    opt = exact["optimum"]
    g_res = greedy_bp["result"]
    spread_gain = F(opt["spread_dollars"]) - F(g_res["spread_dollars"])
    pct_gain = spread_gain / F(g_res["spread_dollars"]) * F(100)
    ext_verify = verify_outside_optimiser(loans, opt["loan_ids"], t)
    lin_verify = verify_weighted_average_linearisation(loans, t)
    timeout_demo = budget_capped_search(loans, t, max_nodes=8, start_order="desc_mask")

    return {
        "investigation": "Required Investigation 4: 5-loan binary universe (exact vs greedy)",
        "terms": {k: str(v) if isinstance(v, F) else v for k, v in t.items()},
        "exhaustive": exact,
        "greedy_by_spread_bps": greedy_bp,
        "greedy_by_spread_dollars": greedy_usd,
        "comparison": {
            "exact_optimum_subset": opt["subset_label"],
            "exact_optimum_spread_dollars": opt["spread_dollars"],
            "greedy_subset": g_res["subset_label"],
            "greedy_spread_dollars": g_res["spread_dollars"],
            "spread_dollar_advantage": str(spread_gain),
            "spread_dollar_advantage_usd": _round_dec(spread_gain, 2),
            "spread_pct_advantage": _round_dec(pct_gain, 4),
            "greedy_blocked_optimal_pair": opt["subset_label"] != g_res["subset_label"]
            and spread_gain > 0,
        },
        "external_verification": ext_verify,
        "linearisation_verification": lin_verify,
        "timeout_comparison_desc_8nodes": timeout_demo,
    }


def run_hidden_case(
    loans: list[CandidateLoan],
    terms: dict | None = None,
) -> dict:
    """Run Commission Hidden Acceptance Case: A, B healthcare pair vs unrated C vs cash."""
    t = NORTH_QUAY_S18_HIDDEN if terms is None else terms
    exact = enumerate_all_subsets(loans, t, objective="combined_carry_dollars")
    by_label = {r["subset_label"]: r for r in exact["all_subsets"]}

    pair_ab = by_label["A;B"]
    unrated_c = by_label["C"]
    singleton_a = by_label["A"]
    singleton_b = by_label["B"]
    hold_cash = by_label["NONE"]

    inc_a = F(singleton_a["combined_carry_dollars"]) - F(hold_cash["combined_carry_dollars"])
    inc_b = F(singleton_b["combined_carry_dollars"]) - F(hold_cash["combined_carry_dollars"])

    return {
        "case": "Commission Hidden Acceptance Case (S18-H)",
        "terms": {k: str(v) if isinstance(v, F) else v for k, v in t.items()},
        "exhaustive": exact,
        "dispositions": {
            "pair_ab": {
                "subset": "A;B",
                "action": "REJECT",
                "reason": "Exceeds 25% healthcare cap (26,000,000 > 25,000,000; 6m added vs 5m room). No silent sector relaxation.",
                "binding_constraints": pair_ab["binding_constraints"],
                "healthcare_total": pair_ab["healthcare_total"],
            },
            "asset_c": {
                "subset": "C",
                "action": "REFER_UNRATED",
                "reason": "Best non-healthcare alternative lacks an effective rating; escalate to rating confirmation workflow.",
                "binding_constraints": unrated_c["binding_constraints"],
                "unrated_ids": unrated_c["unrated_ids"],
            },
            "retained_singletons": [
                {
                    "subset": "A",
                    "action": "RETAIN_FEASIBLE_SINGLETON",
                    "spread_dollars": singleton_a["spread_dollars"],
                    "held_cash": singleton_a["held_cash"],
                    "cash_carry_dollars": singleton_a["cash_carry_dollars"],
                    "combined_carry_dollars": singleton_a["combined_carry_dollars"],
                    "incremental_carry_over_all_cash": str(inc_a),
                    "healthcare_total": singleton_a["healthcare_total"],
                },
                {
                    "subset": "B",
                    "action": "RETAIN_FEASIBLE_SINGLETON",
                    "spread_dollars": singleton_b["spread_dollars"],
                    "held_cash": singleton_b["held_cash"],
                    "cash_carry_dollars": singleton_b["cash_carry_dollars"],
                    "combined_carry_dollars": singleton_b["combined_carry_dollars"],
                    "incremental_carry_over_all_cash": str(inc_b),
                    "healthcare_total": singleton_b["healthcare_total"],
                },
            ],
            "hold_permitted_cash": {
                "subset": "NONE",
                "action": "BENCHMARK_HOLD_PERMITTED_CASH",
                "held_cash": hold_cash["held_cash"],
                "cash_yield_bps": str(t["cash_yield_bps"]),
                "cash_carry_dollars": hold_cash["cash_carry_dollars"],
                "healthcare_room_preserved": 5_000_000,
                "note": "Holding 10m permitted cash earns USD 250,000/yr at 250 bp while preserving full 5m healthcare room and optionality.",
            },
        },
        "no_silent_sector_relaxation": True,
    }


def run_infeasibility_proof(
    loans: list[CandidateLoan],
    terms: dict | None = None,
) -> dict:
    """Prove infeasibility across all 32 subsets and contrast with solver timeout."""
    t = NORTH_QUAY_S18_INFEASIBLE if terms is None else terms
    exact = enumerate_all_subsets(loans, t, objective="spread_dollars")
    timeout_8 = budget_capped_search(loans, t, max_nodes=8, start_order="desc_mask")
    timeout_16 = budget_capped_search(loans, t, max_nodes=16, start_order="asc_mask")
    full_32 = budget_capped_search(loans, t, max_nodes=32, start_order="asc_mask")
    lin_verify = verify_weighted_average_linearisation(loans, t)

    return {
        "case": "Exhaustive Infeasibility Proof (S18-INF, 32/32 subsets fail)",
        "terms": {k: str(v) if isinstance(v, F) else v for k, v in t.items()},
        "exhaustive": exact,
        "timeout_vs_proof": {
            "partial_8_nodes": timeout_8,
            "partial_16_nodes": timeout_16,
            "complete_32_nodes": full_32,
            "distinction": (
                "Partial searches (8/32 or 16/32 nodes) terminate with TIMEOUT_NO_INCUMBENT "
                "leaving feasibility unknown; only complete 32/32 enumeration proves "
                "PROVEN_INFEASIBLE with a binding-constraint witness for every subset."
            ),
        },
        "linearisation_verification": lin_verify,
    }


def build_key_rows(report: dict) -> list[dict]:
    """Extract canonical answer-key rows matching lab/s18/blank.csv."""
    u5_map = {r["subset_label"]: r for r in report["investigation4"]["exhaustive"]["all_subsets"]}
    h_map = {r["subset_label"]: r for r in report["hidden_case"]["exhaustive"]["all_subsets"]}
    inf_map = {r["subset_label"]: r for r in report["infeasibility_proof"]["exhaustive"]["all_subsets"]}

    spec = [
        ("u5_empty", u5_map["NONE"]),
        ("u5_greedy", u5_map["G1"]),
        ("u5_optimal", u5_map["P1;P2"]),
        ("u5_pair_g1_d1", u5_map["G1;D1"]),
        ("u5_pair_g1_d2", u5_map["G1;D2"]),
        ("u5_pair_p2_d2", u5_map["P2;D2"]),
        ("u5_pair_p1_d1", u5_map["P1;D1"]),
        ("hidden_cash", h_map["NONE"]),
        ("hidden_singleton_a", h_map["A"]),
        ("hidden_singleton_b", h_map["B"]),
        ("hidden_pair_ab", h_map["A;B"]),
        ("hidden_unrated_c", h_map["C"]),
        ("infeasible_empty", inf_map["NONE"]),
        ("infeasible_i2_i3", inf_map["I2;I3"]),
        ("infeasible_i2_i5", inf_map["I2;I5"]),
        ("infeasible_i3_i5", inf_map["I3;I5"]),
    ]

    rows = []
    for case_id, rec in spec:
        rows.append(
            {
                "case_id": case_id,
                "subset": rec["subset_label"],
                "status": rec["disposition"],
                "cash_spent": f"{rec['cash_spent_usd']:.2f}",
                "healthcare_total": str(rec["healthcare_total"]),
                "was_bps": "NA" if rec["was_bps_float"] is None else f"{rec['was_bps_float']:.4f}",
                "wal_years": "NA" if rec["wal_years_float"] is None else f"{rec['wal_years_float']:.4f}",
                "spread_dollars": f"{rec['spread_dollars_usd']:.2f}",
                "cash_carry_dollars": f"{rec['cash_carry_dollars_usd']:.2f}",
                "combined_carry_dollars": f"{rec['combined_carry_dollars_usd']:.2f}",
                "binding_constraints": ";".join(rec["binding_constraints"]) if rec["binding_constraints"] else "NONE",
            }
        )
    return rows


def build_full_report(folder: Path | str | None = None) -> dict:
    """Run all Chapter 18 investigations and package deterministic JSON report."""
    fixtures = load_all(folder)
    inv4 = run_investigation4(fixtures["universe5"])
    hidden = run_hidden_case(fixtures["hidden_case"])
    infeas = run_infeasibility_proof(fixtures["infeasible"])

    return {
        "metadata": BRANCH_METADATA,
        "investigation4": inv4,
        "hidden_case": hidden,
        "infeasibility_proof": infeas,
    }


def write_evidence(
    lab_folder: Path | str | None = None,
    evidence_dir: Path | str | None = None,
) -> dict:
    """Write evidence/select18.json and evidence/s18-key.csv deterministically."""
    base_dir = Path(__file__).resolve().parent
    ev_dir = Path(evidence_dir) if evidence_dir is not None else base_dir.parent / "evidence"
    ev_dir.mkdir(parents=True, exist_ok=True)

    report = build_full_report(lab_folder)
    json_path = ev_dir / "select18.json"
    with json_path.open("w", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2, sort_keys=False)
        handle.write("\n")

    key_rows = build_key_rows(report)
    key_path = ev_dir / "s18-key.csv"
    fieldnames = [
        "case_id",
        "subset",
        "status",
        "cash_spent",
        "healthcare_total",
        "was_bps",
        "wal_years",
        "spread_dollars",
        "cash_carry_dollars",
        "combined_carry_dollars",
        "binding_constraints",
    ]
    with key_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(key_rows)

    return report


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if "--write-evidence" in args:
        report = write_evidence()
    else:
        report = build_full_report()

    inv4_cmp = report["investigation4"]["comparison"]
    hid_disp = report["hidden_case"]["dispositions"]
    inf_ex = report["infeasibility_proof"]["exhaustive"]

    print(
        f"S18 Investigation 4: exact={inv4_cmp['exact_optimum_subset']} "
        f"(${inv4_cmp['exact_optimum_spread_dollars']}) vs "
        f"greedy={inv4_cmp['greedy_subset']} (${inv4_cmp['greedy_spread_dollars']}), "
        f"gain=+${inv4_cmp['spread_dollar_advantage']} (+{inv4_cmp['spread_pct_advantage']:.2f}%)"
    )
    print(
        f"S18 Hidden Case: pair A;B={hid_disp['pair_ab']['action']}, "
        f"asset C={hid_disp['asset_c']['action']}, "
        f"retained={[r['subset'] for r in hid_disp['retained_singletons']]}, "
        f"hold_cash=${hid_disp['hold_permitted_cash']['cash_carry_dollars']}/yr"
    )
    print(
        f"S18 Infeasibility Proof: status={inf_ex['status']} "
        f"({inf_ex['infeasible_count']}/{inf_ex['total_subsets']} subsets infeasible)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
