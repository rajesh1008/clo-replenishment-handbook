"""Chapter 17 · Pre- and post-trade atomic sale/purchase evaluator (Branch P17).

North Quay 1, branch P17, noon UTC 26 April 2027 (2027-04-26T12:00Z).
Deterministic standard-library implementation using whole USD integers and
exact fractions.Fraction arithmetic. Read-only analysis; executes no orders.
"""
from collections import defaultdict
import csv
from datetime import date, timedelta
from fractions import Fraction as F
import json
from pathlib import Path

BRANCH = "P17"
DEAL = "NQ1"
AS_OF_UTC = "2027-04-26T12:00Z"
TRADE_DATE = date(2027, 4, 26)
INTERIM_DATE = date(2027, 4, 29)  # T+3
FINAL_DATE = date(2027, 5, 3)     # T+7
MATURITY_LIMIT = date(2031, 6, 30)

TARGET_PAR_BASE = 100_000_000
COVERED_DEBT = 90_000_000
OC_TRIGGER = F(110, 100)       # 110.00% inclusive
HEALTH_CAP = F(25, 100)        # 25.00% inclusive
OBLIGOR_CAP = F(10, 100)       # 10.00% inclusive

ELIGIBILITY_VOCAB = {
    "rank": ({"FIRST"}, {"SECOND", "SUBORDINATE"}),
    "country": ({"US", "CA"}, {"GB", "DE"}),
    "currency": ({"USD_ONLY"}, {"CHOICE", "OTHER"}),
    "grade": ({"A", "B"}, {"C", "D"}),
}

STANDARD_SCENARIOS = [
    "P17_ATOMIC_MISMATCH",
    "P17_ATOMIC_ALIGNED",
    "P17_SALE_FIRST",
    "P17_NO_SALE",
    "P17_CHALLENGE_INELIGIBLE",
    "P17_CHALLENGE_MISSING_RANK",
    "P17_CHALLENGE_HC_SWAP_INELIG",
]

DEFAULT_PROPOSAL_CSV = Path(__file__).resolve().parent / "p17" / "proposal.csv"


def whole_int(value, label="value", allow_zero=True):
    """Parse a strict nonnegative integer from int or ASCII digit string."""
    if isinstance(value, bool):
        raise ValueError(f"boolean not allowed for {label}")
    if isinstance(value, int):
        out = value
    elif isinstance(value, str) and value.isascii() and value.isdigit():
        out = int(value)
    else:
        raise ValueError(f"nonnegative integer required for {label}: {value!r}")
    if out < 0 or (not allow_zero and out == 0):
        raise ValueError(f"out-of-range integer for {label}: {out}")
    return out


def parse_iso_date(text, label="date"):
    """Parse strict YYYY-MM-DD date string."""
    if not isinstance(text, str) or len(text) != 10:
        raise ValueError(f"invalid ISO date for {label}: {text!r}")
    parsed = date.fromisoformat(text)
    if parsed.isoformat() != text:
        raise ValueError(f"non-canonical ISO date for {label}: {text!r}")
    return parsed


def frac_str(value):
    """Exact reduced fraction string 'num/den' (or 'num' when integer)."""
    f = F(value)
    return str(f.numerator) if f.denominator == 1 else f"{f.numerator}/{f.denominator}"


def pct_str(ratio, places=2):
    """Exact rounded percentage string (round-half-to-even) from Fraction."""
    f = F(ratio)
    neg = f < 0
    f = abs(f)
    scale = 10 ** (places + 2)
    scaled = f * scale
    whole = scaled.numerator // scaled.denominator
    rem = scaled.numerator % scaled.denominator
    twice = 2 * rem
    if twice > scaled.denominator or (twice == scaled.denominator and whole % 2 == 1):
        whole += 1
    int_part, frac_part = divmod(whole, 10 ** places)
    sign = "-" if neg and whole != 0 else ""
    return f"{sign}{int_part}.{frac_part:0{places}d}%"


def exact_cash_value(par_usd, price_bp):
    """Compute exact cash settlement = par_usd * price_bp / 10000 as int or Fraction."""
    val = F(par_usd * price_bp, 10_000)
    return val.numerator if val.denominator == 1 else val


def check_field_eligibility(field, raw_value, trade_dt=TRADE_DATE):
    """Evaluate a single collateral eligibility attribute under 3-valued Kleene logic."""
    val = (raw_value or "").strip() if isinstance(raw_value, str) else ""
    if field == "maturity":
        if not val:
            return {"state": "refer", "value": "", "reason": "missing_maturity"}
        try:
            mat_dt = parse_iso_date(val, "maturity")
        except ValueError:
            return {"state": "refer", "value": val, "reason": "malformed_maturity"}
        if trade_dt < mat_dt <= MATURITY_LIMIT:
            return {"state": "pass", "value": val, "reason": "within_limit"}
        if mat_dt > MATURITY_LIMIT:
            return {
                "state": "fail",
                "value": val,
                "reason": f"maturity_exceeds_limit({val}>{MATURITY_LIMIT.isoformat()})",
            }
        return {
            "state": "fail",
            "value": val,
            "reason": f"maturity_not_after_trade_date({val}<={trade_dt.isoformat()})",
        }

    if field not in ELIGIBILITY_VOCAB:
        raise ValueError(f"unknown eligibility field: {field}")
    good, bad = ELIGIBILITY_VOCAB[field]
    if not val:
        return {"state": "refer", "value": "", "reason": f"missing_{field}"}
    if val in good:
        return {"state": "pass", "value": val, "reason": val}
    if val in bad:
        return {"state": "fail", "value": val, "reason": f"ineligible_{field}({val})"}
    return {"state": "refer", "value": val, "reason": f"unrecognized_{field}({val})"}


def combine_kleene(states):
    """Kleene 3-valued conjunction: fail dominates refer, refer dominates pass."""
    if not states or not set(states) <= {"pass", "fail", "refer"}:
        raise ValueError(f"invalid eligibility states: {states!r}")
    if "fail" in states:
        return "fail"
    if "refer" in states:
        return "refer"
    return "pass"


def assess_leg_eligibility(leg, trade_dt=TRADE_DATE):
    """Evaluate all 5 North Quay 1 collateral eligibility criteria on a purchase leg."""
    fields = {}
    for key in ("rank", "country", "currency", "grade", "maturity"):
        fields[key] = check_field_eligibility(key, leg.get(key, ""), trade_dt=trade_dt)
    status = combine_kleene([f["state"] for f in fields.values()])
    failed_fields = [k for k, v in fields.items() if v["state"] == "fail"]
    refer_fields = [k for k, v in fields.items() if v["state"] == "refer"]
    return {
        "leg_id": leg["leg_id"],
        "facility": leg["facility"],
        "status": status,
        "eligible_to_buy": status == "pass",
        "failed_fields": failed_fields,
        "refer_fields": refer_fields,
        "fields": fields,
    }


def load_fixture(path=DEFAULT_PROPOSAL_CSV):
    """Load and validate proposal.csv into baseline book and keyed proposals."""
    path = Path(path)
    with path.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    if not rows:
        raise ValueError("empty proposal fixture")

    seen_ids = set()
    opening_loans = []
    opening_cash = None
    liabilities = {}
    proposals = defaultdict(list)

    for raw in rows:
        leg_id = (raw.get("leg_id") or "").strip()
        if not leg_id or leg_id in seen_ids:
            raise ValueError(f"missing or duplicate leg_id: {leg_id!r}")
        seen_ids.add(leg_id)

        role = (raw.get("role") or "").strip()
        action = (raw.get("action") or "").strip()
        proposal_id = (raw.get("proposal_id") or "").strip()
        facility = (raw.get("facility") or "").strip()
        borrower = (raw.get("borrower") or "").strip()
        sector = (raw.get("sector") or "").strip()
        par_usd = whole_int(raw.get("par_usd"), f"{leg_id}.par_usd", allow_zero=False)
        price_bp = whole_int(raw.get("price_bp"), f"{leg_id}.price_bp", allow_zero=False)
        t_date = parse_iso_date((raw.get("trade_date") or "").strip(), f"{leg_id}.trade_date")
        offset = whole_int(raw.get("settle_offset_days"), f"{leg_id}.settle_offset_days", allow_zero=True)
        s_date = parse_iso_date((raw.get("settle_date") or "").strip(), f"{leg_id}.settle_date")
        if t_date + timedelta(days=offset) != s_date:
            raise ValueError(
                f"{leg_id}: settle_date {s_date} != trade_date {t_date} + {offset}d"
            )

        rec = {
            "leg_id": leg_id,
            "proposal_id": proposal_id,
            "role": role,
            "action": action,
            "facility": facility,
            "borrower": borrower,
            "sector": sector,
            "par_usd": par_usd,
            "price_bp": price_bp,
            "cash_usd": exact_cash_value(par_usd, price_bp),
            "trade_date": t_date,
            "settle_offset_days": offset,
            "settle_date": s_date,
            "rank": (raw.get("rank") or "").strip(),
            "country": (raw.get("country") or "").strip(),
            "currency": (raw.get("currency") or "").strip(),
            "grade": (raw.get("grade") or "").strip(),
            "maturity": (raw.get("maturity") or "").strip(),
            "notes": (raw.get("notes") or "").strip(),
        }

        if role == "opening_loan":
            if proposal_id != "BASELINE" or action != "hold" or sector not in ("health", "other"):
                raise ValueError(f"invalid opening_loan row: {leg_id}")
            opening_loans.append(rec)
        elif role == "principal_cash":
            if proposal_id != "BASELINE" or opening_cash is not None:
                raise ValueError(f"invalid or duplicate principal_cash row: {leg_id}")
            opening_cash = rec["par_usd"]
        elif role in ("debt", "equity"):
            if proposal_id != "BASELINE":
                raise ValueError(f"invalid liability row: {leg_id}")
            liabilities[facility] = rec["par_usd"]
        elif role == "proposal_leg":
            if action not in ("buy", "sell") or sector not in ("health", "other"):
                raise ValueError(f"invalid proposal_leg action/sector: {leg_id}")
            proposals[proposal_id].append(rec)
        else:
            raise ValueError(f"unknown role {role!r} on {leg_id}")

    if opening_cash is None:
        raise ValueError("missing principal_cash row")
    covered_debt = liabilities.get("CLASS_A", 0) + liabilities.get("CLASS_B", 0)
    if covered_debt != COVERED_DEBT:
        raise ValueError(f"unexpected covered debt {covered_debt}, expected {COVERED_DEBT}")
    total_open_par = sum(r["par_usd"] for r in opening_loans)
    if total_open_par + opening_cash != TARGET_PAR_BASE:
        raise ValueError(
            f"opening loans ({total_open_par}) + cash ({opening_cash}) != {TARGET_PAR_BASE}"
        )

    return {
        "opening_loans": opening_loans,
        "opening_cash": opening_cash,
        "liabilities": liabilities,
        "covered_debt": covered_debt,
        "proposals": dict(proposals),
    }


def _evaluate_checkpoint(
    checkpoint_label,
    as_of_date,
    is_final,
    opening_loans,
    opening_cash,
    covered_debt,
    legs,
    eligibility_status,
):
    """Build exact settled + pending ledger snapshot at a single checkpoint date."""
    holdings = {
        loan["facility"]: {
            "facility": loan["facility"],
            "borrower": loan["borrower"],
            "sector": loan["sector"],
            "par_usd": loan["par_usd"],
            "cost_usd": loan["par_usd"],  # opening performing loans carried at par
        }
        for loan in opening_loans
    }

    cleared_cash = F(opening_cash)
    pending_sale_proceeds = F(0)
    pending_purchase_cost = F(0)
    pending_sale_par = 0
    pending_purchase_par = 0
    settled_leg_ids = []
    pending_leg_ids = []

    for leg in legs:
        leg_cash = F(leg["cash_usd"])
        if leg["settle_date"] <= as_of_date:
            settled_leg_ids.append(leg["leg_id"])
            if leg["action"] == "sell":
                fac = leg["facility"]
                if fac not in holdings or holdings[fac]["par_usd"] < leg["par_usd"]:
                    raise ValueError(
                        f"cannot sell {leg['par_usd']} of unheld/insufficient facility {fac}"
                    )
                held = holdings[fac]
                # Pro-rata cost removal on partial or full sale
                cost_removed = F(held["cost_usd"]) * F(leg["par_usd"], held["par_usd"])
                held["par_usd"] -= leg["par_usd"]
                held["cost_usd"] = F(held["cost_usd"]) - cost_removed
                if held["par_usd"] == 0:
                    del holdings[fac]
                cleared_cash += leg_cash
            else:  # buy
                fac = leg["facility"]
                if fac in holdings:
                    holdings[fac]["par_usd"] += leg["par_usd"]
                    holdings[fac]["cost_usd"] = F(holdings[fac]["cost_usd"]) + leg_cash
                else:
                    holdings[fac] = {
                        "facility": fac,
                        "borrower": leg["borrower"],
                        "sector": leg["sector"],
                        "par_usd": leg["par_usd"],
                        "cost_usd": leg_cash,
                    }
                cleared_cash -= leg_cash
        elif leg["trade_date"] <= as_of_date < leg["settle_date"]:
            pending_leg_ids.append(leg["leg_id"])
            if leg["action"] == "sell":
                pending_sale_proceeds += leg_cash
                pending_sale_par += leg["par_usd"]
            else:
                pending_purchase_cost += leg_cash
                pending_purchase_par += leg["par_usd"]

    settled_loans_par = sum(h["par_usd"] for h in holdings.values())
    settled_loans_cost = sum(F(h["cost_usd"]) for h in holdings.values())
    settled_collateral_par = F(settled_loans_par) + cleared_cash
    settled_collateral_cost = settled_loans_cost + cleared_cash

    par_oc_ratio = settled_collateral_par / F(covered_debt)
    cost_oc_ratio = settled_collateral_cost / F(covered_debt)

    health_par = sum(h["par_usd"] for h in holdings.values() if h["sector"] == "health")
    health_ratio_base = F(health_par, TARGET_PAR_BASE)
    health_ratio_cpa = (
        F(health_par) / settled_collateral_par if settled_collateral_par > 0 else F(0)
    )

    by_borrower = defaultdict(int)
    for h in holdings.values():
        by_borrower[h["borrower"]] += h["par_usd"]
    max_obligor_borrower = max(by_borrower, key=lambda b: (by_borrower[b], b))
    max_obligor_par = by_borrower[max_obligor_borrower]
    max_obligor_ratio = F(max_obligor_par, TARGET_PAR_BASE)

    cash_ok = cleared_cash >= 0
    par_oc_ok = par_oc_ratio >= OC_TRIGGER
    cost_oc_ok = cost_oc_ratio >= OC_TRIGGER
    health_ok = health_ratio_base <= HEALTH_CAP
    obligor_ok = max_obligor_ratio <= OBLIGOR_CAP

    failures = []
    refers = []
    if not cash_ok:
        failures.append("final_cash_deficit" if is_final else "interim_cash_deficit")
    if not health_ok:
        failures.append("healthcare_concentration")
    if not obligor_ok:
        failures.append("single_obligor_concentration")
    if not par_oc_ok:
        failures.append("par_oc_breach")
    if not cost_oc_ok:
        failures.append("cost_oc_breach")

    # Apply collateral eligibility gate once any purchase leg is settled (or at final date)
    has_settled_buy = any(
        leg["action"] == "buy" and leg["settle_date"] <= as_of_date for leg in legs
    )
    if has_settled_buy or is_final:
        if eligibility_status == "fail":
            failures.append("collateral_eligibility_fail")
        elif eligibility_status == "refer":
            refers.append("collateral_eligibility_refer")

    if failures:
        status = "fail"
    elif refers:
        status = "refer"
    else:
        status = "pass"

    def _num(val):
        f = F(val)
        return f.numerator if f.denominator == 1 else frac_str(f)

    return {
        "checkpoint": checkpoint_label,
        "as_of_date": as_of_date.isoformat(),
        "settled_legs": settled_leg_ids,
        "pending_legs": pending_leg_ids,
        "cleared_cash": _num(cleared_cash),
        "pending_sale_proceeds": _num(pending_sale_proceeds),
        "pending_purchase_cost": _num(pending_purchase_cost),
        "projected_net_cash": _num(cleared_cash + pending_sale_proceeds - pending_purchase_cost),
        "settled_loans_par": settled_loans_par,
        "settled_loans_cost": _num(settled_loans_cost),
        "pending_sale_par": pending_sale_par,
        "pending_purchase_par": pending_purchase_par,
        "settled_collateral_par": _num(settled_collateral_par),
        "settled_collateral_cost": _num(settled_collateral_cost),
        "par_oc_ratio": frac_str(par_oc_ratio),
        "par_oc_pct": pct_str(par_oc_ratio),
        "cost_oc_ratio": frac_str(cost_oc_ratio),
        "cost_oc_pct": pct_str(cost_oc_ratio),
        "health_par": health_par,
        "health_ratio_base": frac_str(health_ratio_base),
        "health_pct_base": pct_str(health_ratio_base),
        "health_ratio_cpa": frac_str(health_ratio_cpa),
        "health_pct_cpa": pct_str(health_ratio_cpa),
        "max_obligor_borrower": max_obligor_borrower,
        "max_obligor_par": max_obligor_par,
        "max_obligor_ratio": frac_str(max_obligor_ratio),
        "max_obligor_pct": pct_str(max_obligor_ratio),
        "checks": {
            "cash_ok": cash_ok,
            "par_oc_ok": par_oc_ok,
            "cost_oc_ok": cost_oc_ok,
            "health_ok": health_ok,
            "obligor_ok": obligor_ok,
        },
        "binding_failures": failures,
        "binding_refers": refers,
        "status": status,
    }


def evaluate_proposal(proposal_id, legs, fixture=None):
    """Evaluate a complete atomic sale/purchase proposal across T+0, T+3, and T+7."""
    if fixture is None:
        fixture = load_fixture()
    opening_loans = fixture["opening_loans"]
    opening_cash = fixture["opening_cash"]
    covered_debt = fixture["covered_debt"]

    if not legs:
        raise ValueError(f"proposal {proposal_id} has no legs")

    # Validate trade dates and leg integrity
    opening_by_fac = {loan["facility"]: loan for loan in opening_loans}
    for leg in legs:
        if leg["trade_date"] != TRADE_DATE:
            raise ValueError(f"{leg['leg_id']}: trade_date must be {TRADE_DATE}")
        if leg["action"] == "sell":
            if leg["facility"] not in opening_by_fac:
                raise ValueError(f"{leg['leg_id']}: cannot sell unheld facility {leg['facility']}")
            if leg["par_usd"] > opening_by_fac[leg["facility"]]["par_usd"]:
                raise ValueError(f"{leg['leg_id']}: sale par exceeds opening position")

    # Evaluate collateral eligibility on every purchase leg
    buy_legs = [leg for leg in legs if leg["action"] == "buy"]
    sell_legs = [leg for leg in legs if leg["action"] == "sell"]
    eligibility_reports = [assess_leg_eligibility(leg) for leg in buy_legs]
    if eligibility_reports:
        overall_elig = combine_kleene([r["status"] for r in eligibility_reports])
    else:
        overall_elig = "pass"

    # Standard timeline checkpoints: T+0 (2027-04-26), T+3 (2027-04-29), T+7 (2027-05-03)
    # plus any extra distinct settlement dates if present.
    checkpoint_dates = [
        ("T+0", TRADE_DATE),
        ("T+3", INTERIM_DATE),
        ("T+7", FINAL_DATE),
    ]
    known = {d for _, d in checkpoint_dates}
    for leg in legs:
        if leg["settle_date"] not in known:
            offset = (leg["settle_date"] - TRADE_DATE).days
            checkpoint_dates.append((f"T+{offset}", leg["settle_date"]))
            known.add(leg["settle_date"])
    checkpoint_dates.sort(key=lambda item: item[1])
    final_dt = checkpoint_dates[-1][1]

    checkpoints = []
    by_label = {}
    for label, dt in checkpoint_dates:
        snap = _evaluate_checkpoint(
            checkpoint_label=label,
            as_of_date=dt,
            is_final=(dt == final_dt),
            opening_loans=opening_loans,
            opening_cash=opening_cash,
            covered_debt=covered_debt,
            legs=legs,
            eligibility_status=overall_elig,
        )
        checkpoints.append(snap)
        by_label[label] = snap

    # Collect ordered deduplicated binding constraints across timeline
    binding_constraints = []
    for snap in checkpoints:
        for item in snap["binding_failures"] + snap["binding_refers"]:
            if item not in binding_constraints:
                binding_constraints.append(item)

    all_statuses = [snap["status"] for snap in checkpoints] + [overall_elig]
    overall_lower = combine_kleene(all_statuses)
    overall_decision = overall_lower.upper()

    t0 = by_label["T+0"]
    t3 = by_label["T+3"]
    t7 = by_label["T+7"]

    # Naive final-only numeric check ignores T+3 interim AND ignores eligibility
    final_numeric_ok = all(t7["checks"].values())
    interim_cash_trap = (
        not t3["checks"]["cash_ok"] and t7["checks"]["cash_ok"]
    )
    unchanged_health_ineligible_trap = (
        t0["health_ratio_base"] == t7["health_ratio_base"]
        and final_numeric_ok
        and overall_elig != "pass"
    )

    total_sell_par = sum(leg["par_usd"] for leg in sell_legs)
    total_sell_proceeds = sum(F(leg["cash_usd"]) for leg in sell_legs)
    total_buy_par = sum(leg["par_usd"] for leg in buy_legs)
    total_buy_cost = sum(F(leg["cash_usd"]) for leg in buy_legs)
    net_par_build = (total_buy_par - total_buy_cost) - (total_sell_par - total_sell_proceeds)

    return {
        "proposal_id": proposal_id,
        "deal": DEAL,
        "branch": BRANCH,
        "as_of_utc": AS_OF_UTC,
        "leg_count": len(legs),
        "sell_legs": [leg["leg_id"] for leg in sell_legs],
        "buy_legs": [leg["leg_id"] for leg in buy_legs],
        "economics": {
            "total_sell_par": total_sell_par,
            "total_sell_proceeds": int(total_sell_proceeds) if total_sell_proceeds.denominator == 1 else frac_str(total_sell_proceeds),
            "total_buy_par": total_buy_par,
            "total_buy_cost": int(total_buy_cost) if total_buy_cost.denominator == 1 else frac_str(total_buy_cost),
            "net_cash_change": int(total_sell_proceeds - total_buy_cost) if (total_sell_proceeds - total_buy_cost).denominator == 1 else frac_str(total_sell_proceeds - total_buy_cost),
            "net_par_build": int(net_par_build) if net_par_build.denominator == 1 else frac_str(net_par_build),
        },
        "eligibility": {
            "overall_status": overall_elig,
            "all_purchases_eligible": overall_elig == "pass",
            "legs": eligibility_reports,
        },
        "checkpoints": checkpoints,
        "t0": t0,
        "t3": t3,
        "t7": t7,
        "diagnostics": {
            "final_numeric_only_pass": final_numeric_ok,
            "interim_cash_trap": interim_cash_trap,
            "unchanged_health_ineligible_trap": unchanged_health_ineligible_trap,
            "health_ratio_unchanged": t0["health_ratio_base"] == t7["health_ratio_base"],
        },
        "binding_constraints": binding_constraints,
        "overall_decision": overall_decision,
        "approved": overall_decision == "PASS",
    }


def evaluate_without_sale(proposal_id, fixture=None):
    """Strip sell legs from a proposal and compare with-sale vs without-sale."""
    if fixture is None:
        fixture = load_fixture()
    legs = fixture["proposals"][proposal_id]
    with_sale = evaluate_proposal(proposal_id, legs, fixture=fixture)
    buy_only = [leg for leg in legs if leg["action"] == "buy"]
    if not buy_only:
        raise ValueError(f"proposal {proposal_id} has no buy legs")
    without_sale = evaluate_proposal(f"{proposal_id}_WITHOUT_SALE", buy_only, fixture=fixture)
    return {
        "source_proposal": proposal_id,
        "with_sale_t7_cash": with_sale["t7"]["cleared_cash"],
        "without_sale_t7_cash": without_sale["t7"]["cleared_cash"],
        "with_sale_t7_health_pct": with_sale["t7"]["health_pct_base"],
        "without_sale_t7_health_pct": without_sale["t7"]["health_pct_base"],
        "with_sale_t7_status": with_sale["t7"]["status"],
        "without_sale_t7_status": without_sale["t7"]["status"],
        "new_t7_breaches_on_removal": sorted(
            set(without_sale["t7"]["binding_failures"])
            - set(with_sale["t7"]["binding_failures"])
        ),
        "with_sale": with_sale,
        "without_sale": without_sale,
    }


def run_all(path=DEFAULT_PROPOSAL_CSV):
    """Evaluate all standard Chapter 17 proposals and ablation comparison."""
    fixture = load_fixture(path)
    results = {}
    for pid in STANDARD_SCENARIOS:
        if pid not in fixture["proposals"]:
            raise ValueError(f"missing standard proposal {pid} in {path}")
        results[pid] = evaluate_proposal(pid, fixture["proposals"][pid], fixture=fixture)

    removal_check = evaluate_without_sale("P17_ATOMIC_MISMATCH", fixture=fixture)
    return {
        "deal": DEAL,
        "branch": BRANCH,
        "as_of_utc": AS_OF_UTC,
        "rules": {
            "trade_date": TRADE_DATE.isoformat(),
            "interim_date": INTERIM_DATE.isoformat(),
            "final_date": FINAL_DATE.isoformat(),
            "maturity_limit": MATURITY_LIMIT.isoformat(),
            "target_par_base": TARGET_PAR_BASE,
            "covered_debt": COVERED_DEBT,
            "oc_trigger": frac_str(OC_TRIGGER),
            "oc_trigger_pct": pct_str(OC_TRIGGER),
            "health_cap": frac_str(HEALTH_CAP),
            "health_cap_pct": pct_str(HEALTH_CAP),
            "obligor_cap": frac_str(OBLIGOR_CAP),
            "obligor_cap_pct": pct_str(OBLIGOR_CAP),
            "cleared_cash_floor": 0,
        },
        "opening": {
            "loans_par": sum(r["par_usd"] for r in fixture["opening_loans"]),
            "cleared_cash": fixture["opening_cash"],
            "collateral_par": TARGET_PAR_BASE,
            "covered_debt": fixture["covered_debt"],
            "health_par": sum(
                r["par_usd"] for r in fixture["opening_loans"] if r["sector"] == "health"
            ),
            "health_pct": pct_str(F(20_000_000, TARGET_PAR_BASE)),
            "oc_ratio": frac_str(F(TARGET_PAR_BASE, COVERED_DEBT)),
            "oc_pct": pct_str(F(TARGET_PAR_BASE, COVERED_DEBT)),
        },
        "scenarios": results,
        "sale_removal_ablation": {
            "source_proposal": removal_check["source_proposal"],
            "with_sale_t7_cash": removal_check["with_sale_t7_cash"],
            "without_sale_t7_cash": removal_check["without_sale_t7_cash"],
            "with_sale_t7_health_pct": removal_check["with_sale_t7_health_pct"],
            "without_sale_t7_health_pct": removal_check["without_sale_t7_health_pct"],
            "with_sale_t7_status": removal_check["with_sale_t7_status"],
            "without_sale_t7_status": removal_check["without_sale_t7_status"],
            "new_t7_breaches_on_removal": removal_check["new_t7_breaches_on_removal"],
        },
    }


def build_key_rows(bundle=None):
    """Build exact answer-key rows matching lab/p17/blank.csv columns."""
    if bundle is None:
        bundle = run_all()
    rows = []
    for pid in STANDARD_SCENARIOS:
        r = bundle["scenarios"][pid]
        rows.append(
            {
                "scenario": pid,
                "t0_cash": str(r["t0"]["cleared_cash"]),
                "t3_cash": str(r["t3"]["cleared_cash"]),
                "t7_cash": str(r["t7"]["cleared_cash"]),
                "t0_health_pct": r["t0"]["health_pct_base"],
                "t3_health_pct": r["t3"]["health_pct_base"],
                "t7_health_pct": r["t7"]["health_pct_base"],
                "t7_par_oc_pct": r["t7"]["par_oc_pct"],
                "t7_cost_oc_pct": r["t7"]["cost_oc_pct"],
                "eligibility_status": r["eligibility"]["overall_status"],
                "t3_status": r["t3"]["status"],
                "t7_status": r["t7"]["status"],
                "overall_decision": r["overall_decision"],
                "binding_constraints": ";".join(r["binding_constraints"]),
            }
        )
    return rows


if __name__ == "__main__":
    print(json.dumps(run_all(), indent=2))
