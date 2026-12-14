"""Chapter 23 · Deterministic Trade-Lifecycle State Machine for North Quay 1 (branch T23).

Standard-library only; uses exact Fractions and integer USD / basis-point arithmetic
(zero float drift). Separates hypothetical staging, committee approval, pending
settlement commitment, lost-ACK recovery (idempotency-key deduplicated), and actual
settled holdings on Haven Trustee's register.

States:
  - HYPOTHETICAL_DRAFT   : what-if staging; zero cash reservation, zero holdings mutation.
  - COMMITTEE_APPROVED   : investment committee authority bound to compliance epoch & TTL.
  - LOST_ACK_RECOVERY    : commit dispatched, gateway ACK lost; defensive cash reserve
                           keyed by idempotency_key to prevent double-execution on retry.
  - COMMITTED_PENDING    : binding trade-date commitment; cash reserved, in pending book.
  - SETTLED_ACTUAL       : trustee-confirmed delivery; cash wired out, in actual book.
  - FAILED_SETTLEMENT    : T+5 delivery failure; actual book UNTOUCHED, cash released,
                           all 4 compliance ratios recalculated, prior approvals expired.
  - CANCELLED            : cleanly withdrawn before settlement; zero actual book impact.
  - EXPIRED              : approval expired by wall-clock TTL or material failure cascade.
"""
from __future__ import annotations

import copy
import csv
import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from fractions import Fraction as F
from pathlib import Path
from typing import Any

LAB_DIR = Path(__file__).resolve().parent
T23_DIR = LAB_DIR / "t23"
EVIDENCE_DIR = LAB_DIR.parent / "evidence"

DEAL_NAME = "North Quay 1"
BRANCH_NAME = "T23"
MANAGER_NAME = "Cedar Bridge"
TRUSTEE_NAME = "Haven"
BASELINE_AS_OF_UTC = "2027-06-07T09:00:00Z"

# Capital structure and compliance parameters (exact integers / Fractions)
CLASS_A_DEBT_USD = 80_000_000
CLASS_B_DEBT_USD = 10_000_000
COVERED_DEBT_USD = CLASS_A_DEBT_USD + CLASS_B_DEBT_USD  # 90,000,000
EQUITY_USD = 10_000_000

INITIAL_PRINCIPAL_CASH_USD = 13_000_000
CASH_COUPON_BP = 400  # 4.00% p.a. principal cash sweep yield
PRIOR_SENIOR_EXPENSES_USD = 80_000  # quarterly trustee & senior admin fees
SCHEDULED_DEBT_INTEREST_USD = 1_500_000  # quarterly covered Class A+B interest bill

OC_MIN_RATIO = F(110, 100)        # 110.00% inclusive minimum
IC_MIN_RATIO = F(120, 100)        # 120.00% inclusive minimum
WAL_MAX_YEARS = F(4, 1)           # 4.00 years inclusive maximum
SECTOR_CAP_MAX_RATIO = F(20, 100) # 20.00% inclusive maximum per industry sector

MATERIAL_FAILURE_PAR_THRESHOLD_USD = 1_000_000

# Canonical lifecycle states
HYPOTHETICAL_DRAFT = "HYPOTHETICAL_DRAFT"
COMMITTEE_APPROVED = "COMMITTEE_APPROVED"
LOST_ACK_RECOVERY = "LOST_ACK_RECOVERY"
COMMITTED_PENDING = "COMMITTED_PENDING"
SETTLED_ACTUAL = "SETTLED_ACTUAL"
FAILED_SETTLEMENT = "FAILED_SETTLEMENT"
CANCELLED = "CANCELLED"
EXPIRED = "EXPIRED"

ALL_STATES = (
    HYPOTHETICAL_DRAFT,
    COMMITTEE_APPROVED,
    LOST_ACK_RECOVERY,
    COMMITTED_PENDING,
    SETTLED_ACTUAL,
    FAILED_SETTLEMENT,
    CANCELLED,
    EXPIRED,
)

TERMINAL_STATES = frozenset({
    SETTLED_ACTUAL,
    FAILED_SETTLEMENT,
    CANCELLED,
    EXPIRED,
})

ALLOWED_TRANSITIONS: dict[str, frozenset[str]] = {
    HYPOTHETICAL_DRAFT: frozenset({COMMITTEE_APPROVED, CANCELLED}),
    COMMITTEE_APPROVED: frozenset({COMMITTED_PENDING, LOST_ACK_RECOVERY, CANCELLED, EXPIRED}),
    LOST_ACK_RECOVERY: frozenset({LOST_ACK_RECOVERY, COMMITTED_PENDING, CANCELLED}),
    COMMITTED_PENDING: frozenset({COMMITTED_PENDING, SETTLED_ACTUAL, FAILED_SETTLEMENT}),
    SETTLED_ACTUAL: frozenset(),
    FAILED_SETTLEMENT: frozenset(),
    CANCELLED: frozenset(),
    EXPIRED: frozenset(),
}

VALID_ACTIONS = frozenset({
    "DRAFT_ORDER",
    "APPROVE_ORDER",
    "COMMIT_ORDER",
    "COMMIT_LOST_ACK",
    "RETRY_COMMIT_SAME_KEY",
    "CONFIRM_LOST_ACK",
    "VOID_LOST_ACK",
    "SETTLE_ORDER",
    "FAIL_SETTLEMENT",
    "CANCEL_ORDER",
    "EXPIRE_APPROVAL",
})

BASELINE_HOLDINGS: tuple[dict[str, Any], ...] = (
    {
        "facility_id": "B23-01",
        "borrower": "Alder Industrial TLB",
        "sector": "Industrials",
        "par_usd": 17_000_000,
        "coupon_bp": 840,
        "wal_years": F("3.50"),
    },
    {
        "facility_id": "B23-02",
        "borrower": "Birchwood Health TLB",
        "sector": "Healthcare",
        "par_usd": 14_000_000,
        "coupon_bp": 840,
        "wal_years": F("3.25"),
    },
    {
        "facility_id": "B23-03",
        "borrower": "Calder Tech TLB",
        "sector": "Technology",
        "par_usd": 16_000_000,
        "coupon_bp": 820,
        "wal_years": F("4.00"),
    },
    {
        "facility_id": "B23-04",
        "borrower": "Drayton Logistics TLB",
        "sector": "Logistics",
        "par_usd": 15_000_000,
        "coupon_bp": 820,
        "wal_years": F("3.60"),
    },
    {
        "facility_id": "B23-05",
        "borrower": "Fenwick Consumer TLB",
        "sector": "Consumer",
        "par_usd": 14_000_000,
        "coupon_bp": 800,
        "wal_years": F("3.80"),
    },
    {
        "facility_id": "B23-06",
        "borrower": "Garrison Energy TLB",
        "sector": "Energy",
        "par_usd": 10_000_000,
        "coupon_bp": 860,
        "wal_years": F("4.50"),
    },
)


def parse_utc(ts: str) -> datetime:
    """Parse strict ISO-8601 UTC timestamp ending in 'Z'."""
    if not isinstance(ts, str) or not ts.endswith("Z"):
        raise ValueError(f"Invalid UTC timestamp (must end with Z): {ts!r}")
    return datetime.fromisoformat(ts[:-1]).replace(tzinfo=timezone.utc)


def parse_pos_int(value: Any, name: str) -> int:
    """Parse exact strictly positive integer (rejecting booleans and negatives)."""
    if isinstance(value, bool):
        raise ValueError(f"{name} must not be boolean")
    if isinstance(value, int):
        iv = value
    elif isinstance(value, str) and value.strip().isdigit():
        iv = int(value.strip())
    else:
        raise ValueError(f"Invalid positive integer for {name}: {value!r}")
    if iv <= 0:
        raise ValueError(f"{name} must be positive, got {iv}")
    return iv


def parse_pos_fraction(value: Any, name: str) -> F:
    """Parse exact strictly positive Fraction."""
    if isinstance(value, bool):
        raise ValueError(f"{name} must not be boolean")
    if isinstance(value, (int, F)):
        frac = F(value)
    elif isinstance(value, str) and value.strip():
        s = value.strip()
        if s.lower() in ("nan", "inf", "-inf", "+inf"):
            raise ValueError(f"Invalid numeric value for {name}: {value!r}")
        frac = F(s)
    else:
        raise ValueError(f"Invalid numeric value for {name}: {value!r}")
    if frac <= 0:
        raise ValueError(f"{name} must be positive, got {frac}")
    return frac


def format_decimal(frac: F, places: int = 4) -> str:
    """Deterministic half-up rounded decimal representation from exact Fraction."""
    if frac < 0:
        return "-" + format_decimal(-frac, places)
    scale = 10 ** places
    scaled = frac * scale
    num = scaled.numerator
    den = scaled.denominator
    quotient = (2 * num + den) // (2 * den)
    if places == 0:
        return str(quotient)
    whole, rem = divmod(quotient, scale)
    return f"{whole}.{rem:0{places}d}"


def format_pct(ratio: F, places: int = 4) -> str:
    """Format exact ratio Fraction as percentage string with fixed decimals."""
    return format_decimal(ratio * 100, places)


def exact_frac_str(frac: F) -> str:
    """Canonical exact Fraction serialization 'num/den'."""
    return f"{frac.numerator}/{frac.denominator}"


def purchase_cost_usd(par_usd: int, price_bp: int) -> int:
    """Compute exact whole-dollar purchase cost = par_usd * price_bp / 10000."""
    cost = F(par_usd * price_bp, 10_000)
    if cost.denominator != 1:
        raise ValueError(
            f"Purchase cost must be whole USD for par={par_usd}, price_bp={price_bp}, got {cost}"
        )
    return int(cost)


@dataclass
class TradeOrder:
    order_id: str
    borrower: str
    sector: str
    par_usd: int
    price_bp: int
    coupon_bp: int
    wal_years: F
    purchase_cost_usd: int
    state: str = HYPOTHETICAL_DRAFT
    approval_id: str | None = None
    approval_epoch: int | None = None
    approval_expires_utc: str | None = None
    approved_snapshot_hash: str | None = None
    idempotency_key: str | None = None
    expiry_reason: str | None = None
    history: list[dict[str, Any]] = field(default_factory=list)

    def to_loan_record(self) -> dict[str, Any]:
        return {
            "facility_id": self.order_id,
            "borrower": self.borrower,
            "sector": self.sector,
            "par_usd": self.par_usd,
            "coupon_bp": self.coupon_bp,
            "wal_years": self.wal_years,
        }

    def to_summary_dict(self) -> dict[str, Any]:
        return {
            "order_id": self.order_id,
            "borrower": self.borrower,
            "sector": self.sector,
            "par_usd": self.par_usd,
            "price_bp": self.price_bp,
            "purchase_cost_usd": self.purchase_cost_usd,
            "coupon_bp": self.coupon_bp,
            "wal_years": format_decimal(self.wal_years, 2),
            "state": self.state,
            "approval_id": self.approval_id,
            "approval_epoch": self.approval_epoch,
            "approval_expires_utc": self.approval_expires_utc,
            "idempotency_key": self.idempotency_key,
            "expiry_reason": self.expiry_reason,
            "transitions": [h["transition"] for h in self.history],
        }


def compute_book_metrics(loans: list[dict[str, Any]], cash_usd: int) -> dict[str, Any]:
    """Compute exact OC, IC, WAL, and per-sector caps for a loan book + principal cash."""
    if cash_usd < 0:
        raise ValueError(f"Negative cash in compliance computation: {cash_usd}")
    loan_par = sum(int(x["par_usd"]) for x in loans)
    adjusted_collateral = loan_par + cash_usd

    # 1. OC Ratio = Adjusted Collateral / Covered Debt
    oc_ratio = F(adjusted_collateral, COVERED_DEBT_USD)
    oc_pass = oc_ratio >= OC_MIN_RATIO
    oc_cushion_usd = adjusted_collateral - int(COVERED_DEBT_USD * OC_MIN_RATIO)

    # 2. IC Ratio = (Loan Quarterly Interest + Cash Sweep Interest - Senior Expenses) / Debt Interest
    loan_qtr_int = sum(F(int(x["par_usd"]) * int(x["coupon_bp"]), 40_000) for x in loans)
    cash_qtr_int = F(cash_usd * CASH_COUPON_BP, 40_000)
    net_qtr_int = loan_qtr_int + cash_qtr_int - F(PRIOR_SENIOR_EXPENSES_USD, 1)
    ic_ratio = net_qtr_int / F(SCHEDULED_DEBT_INTEREST_USD, 1)
    ic_pass = ic_ratio >= IC_MIN_RATIO

    # 3. WAL = Weighted Average Life over funded loans (exact Fraction)
    if loan_par == 0:
        wal = F(0, 1)
    else:
        weighted_wal = sum(F(int(x["par_usd"]), 1) * x["wal_years"] for x in loans)
        wal = weighted_wal / F(loan_par, 1)
    wal_pass = wal <= WAL_MAX_YEARS

    # 4. Sector concentration caps = sector_par / adjusted_collateral
    sector_pars: dict[str, int] = {}
    for x in loans:
        sec = x["sector"]
        sector_pars[sec] = sector_pars.get(sec, 0) + int(x["par_usd"])

    sector_shares: dict[str, dict[str, Any]] = {}
    max_sector_name = ""
    max_sector_ratio = F(0, 1)
    for sec in sorted(sector_pars):
        ratio = F(sector_pars[sec], adjusted_collateral) if adjusted_collateral > 0 else F(0, 1)
        sector_shares[sec] = {
            "par_usd": sector_pars[sec],
            "ratio_exact": exact_frac_str(ratio),
            "pct": format_pct(ratio, 4),
            "passed": ratio <= SECTOR_CAP_MAX_RATIO,
        }
        if ratio > max_sector_ratio or (ratio == max_sector_ratio and sec < max_sector_name):
            max_sector_ratio = ratio
            max_sector_name = sec
    sector_cap_pass = max_sector_ratio <= SECTOR_CAP_MAX_RATIO

    all_passed = oc_pass and ic_pass and wal_pass and sector_cap_pass
    return {
        "loan_count": len(loans),
        "loan_par_usd": loan_par,
        "cash_usd": cash_usd,
        "adjusted_collateral_usd": adjusted_collateral,
        "oc": {
            "ratio_exact": exact_frac_str(oc_ratio),
            "pct": format_pct(oc_ratio, 4),
            "min_pct": format_pct(OC_MIN_RATIO, 2),
            "cushion_usd": oc_cushion_usd,
            "passed": oc_pass,
        },
        "ic": {
            "loan_qtr_interest_exact": exact_frac_str(loan_qtr_int),
            "cash_qtr_interest_exact": exact_frac_str(cash_qtr_int),
            "net_qtr_interest_exact": exact_frac_str(net_qtr_int),
            "ratio_exact": exact_frac_str(ic_ratio),
            "pct": format_pct(ic_ratio, 4),
            "min_pct": format_pct(IC_MIN_RATIO, 2),
            "passed": ic_pass,
        },
        "wal": {
            "years_exact": exact_frac_str(wal),
            "years": format_decimal(wal, 4),
            "max_years": format_decimal(WAL_MAX_YEARS, 2),
            "passed": wal_pass,
        },
        "sector_cap": {
            "max_sector": max_sector_name,
            "max_ratio_exact": exact_frac_str(max_sector_ratio),
            "max_pct": format_pct(max_sector_ratio, 4),
            "limit_pct": format_pct(SECTOR_CAP_MAX_RATIO, 2),
            "passed": sector_cap_pass,
            "sectors": sector_shares,
        },
        "all_passed": all_passed,
    }


def hash_holdings(holdings: dict[str, dict[str, Any]]) -> str:
    """Deterministic SHA-256 fingerprint of a holdings dictionary."""
    canonical = [
        {
            "facility_id": k,
            "borrower": holdings[k]["borrower"],
            "sector": holdings[k]["sector"],
            "par_usd": int(holdings[k]["par_usd"]),
            "coupon_bp": int(holdings[k]["coupon_bp"]),
            "wal_years": exact_frac_str(holdings[k]["wal_years"]),
        }
        for k in sorted(holdings)
    ]
    payload = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


class TradeLifecycleEngine:
    """Deterministic trade-lifecycle state machine with strict separation of books."""

    def __init__(self) -> None:
        self.actual_holdings: dict[str, dict[str, Any]] = {
            h["facility_id"]: dict(h) for h in BASELINE_HOLDINGS
        }
        self.pending_holdings: dict[str, dict[str, Any]] = {}
        self.orders: dict[str, TradeOrder] = {}
        self.idempotency_ledger: dict[str, dict[str, Any]] = {}
        self.free_cash_usd: int = INITIAL_PRINCIPAL_CASH_USD
        self.reserved_cash_usd: int = 0
        self.settled_outflow_usd: int = 0
        self.compliance_epoch: int = 0
        self.last_event_time: datetime = parse_utc(BASELINE_AS_OF_UTC)
        self.trace: list[dict[str, Any]] = []

    @property
    def actual_bank_cash_usd(self) -> int:
        """Total cleared cash sitting in Haven Trustee's principal account."""
        return self.free_cash_usd + self.reserved_cash_usd

    def assert_invariants(self) -> None:
        """Verify hard accounting and book-separation invariants after every step."""
        if self.free_cash_usd < 0 or self.reserved_cash_usd < 0 or self.settled_outflow_usd < 0:
            raise AssertionError("Negative cash balance detected")
        total_cash_accounted = self.free_cash_usd + self.reserved_cash_usd + self.settled_outflow_usd
        if total_cash_accounted != INITIAL_PRINCIPAL_CASH_USD:
            raise AssertionError(
                f"Cash conservation violated: {total_cash_accounted} != {INITIAL_PRINCIPAL_CASH_USD}"
            )
        expected_reserved = sum(
            o.purchase_cost_usd
            for o in self.orders.values()
            if o.state in (COMMITTED_PENDING, LOST_ACK_RECOVERY)
        )
        if self.reserved_cash_usd != expected_reserved:
            raise AssertionError(
                f"Reserved cash drift: {self.reserved_cash_usd} != {expected_reserved}"
            )
        expected_pending_ids = {
            oid for oid, o in self.orders.items() if o.state in (COMMITTED_PENDING, LOST_ACK_RECOVERY)
        }
        if set(self.pending_holdings.keys()) != expected_pending_ids:
            raise AssertionError("Pending holdings book out of sync with order states")
        overlap = set(self.actual_holdings.keys()) & set(self.pending_holdings.keys())
        if overlap:
            raise AssertionError(f"Loan present in both actual and pending books: {overlap}")
        for oid, o in self.orders.items():
            if o.state == SETTLED_ACTUAL and oid not in self.actual_holdings:
                raise AssertionError(f"SETTLED_ACTUAL order {oid} missing from actual_holdings")
            if o.state != SETTLED_ACTUAL and oid in self.actual_holdings:
                raise AssertionError(f"Non-settled order {oid} ({o.state}) leaked into actual_holdings")

    def actual_metrics(self) -> dict[str, Any]:
        """Settlement-date compliance view (settled loans + total trustee bank cash)."""
        return compute_book_metrics(list(self.actual_holdings.values()), self.actual_bank_cash_usd)

    def proforma_metrics(self) -> dict[str, Any]:
        """Trade-date compliance view (settled + pending/lost-ack loans + free cash)."""
        combined = list(self.actual_holdings.values()) + list(self.pending_holdings.values())
        return compute_book_metrics(combined, self.free_cash_usd)

    def simulate_hypothetical(self, order: TradeOrder) -> dict[str, Any]:
        """Pure read-only what-if evaluation of adding a draft/approved order to proforma book."""
        if order.purchase_cost_usd > self.free_cash_usd:
            return {
                "feasible_liquidity": False,
                "free_cash_after_usd": self.free_cash_usd - order.purchase_cost_usd,
                "metrics": None,
            }
        combined = (
            list(self.actual_holdings.values())
            + list(self.pending_holdings.values())
            + [order.to_loan_record()]
        )
        free_after = self.free_cash_usd - order.purchase_cost_usd
        metrics = compute_book_metrics(combined, free_after)
        return {
            "feasible_liquidity": True,
            "free_cash_after_usd": free_after,
            "metrics": metrics,
        }

    def compliance_snapshot_hash(self) -> str:
        """Deterministic digest of current epoch, actual & proforma books, and liquidity."""
        payload = {
            "compliance_epoch": self.compliance_epoch,
            "actual_hash": hash_holdings(self.actual_holdings),
            "pending_hash": hash_holdings(self.pending_holdings),
            "free_cash_usd": self.free_cash_usd,
            "reserved_cash_usd": self.reserved_cash_usd,
        }
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return hashlib.sha256(raw).hexdigest()

    def _record_transition(self, order: TradeOrder, new_state: str, event_id: str, action: str) -> None:
        old_state = order.state
        if new_state not in ALLOWED_TRANSITIONS[old_state]:
            raise RuntimeError(f"Illegal internal state transition {old_state} -> {new_state}")
        order.state = new_state
        order.history.append(
            {
                "event_id": event_id,
                "action": action,
                "transition": f"{old_state}->{new_state}",
            }
        )

    def _finalize_trace_entry(
        self,
        event: dict[str, Any],
        outcome: str,
        reason_code: str,
        state_before: str | None,
        state_after: str | None,
        actual_hash_before: str,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        self.assert_invariants()
        actual_hash_after = hash_holdings(self.actual_holdings)
        act_m = self.actual_metrics()
        pf_m = self.proforma_metrics()
        entry: dict[str, Any] = {
            "event_id": event["event_id"],
            "event_time_utc": event["event_time_utc"],
            "settlement_day": event["settlement_day"],
            "order_id": event["order_id"],
            "action": event["action"],
            "actor": event["actor"],
            "outcome": outcome,
            "reason_code": reason_code,
            "order_state_before": state_before,
            "order_state_after": state_after,
            "compliance_epoch": self.compliance_epoch,
            "actual_holdings_unchanged": actual_hash_before == actual_hash_after,
            "actual_holdings_hash": actual_hash_after[:16],
            "liquidity": {
                "free_cash_usd": self.free_cash_usd,
                "reserved_cash_usd": self.reserved_cash_usd,
                "actual_bank_cash_usd": self.actual_bank_cash_usd,
                "settled_outflow_usd": self.settled_outflow_usd,
            },
            "actual_metrics": act_m,
            "proforma_metrics": pf_m,
        }
        if extra:
            entry.update(extra)
        self.trace.append(entry)
        return entry

    def apply_event(self, event: dict[str, Any]) -> dict[str, Any]:
        """Process a single validated lifecycle event deterministically."""
        event_id = event["event_id"]
        ts = parse_utc(event["event_time_utc"])
        if ts < self.last_event_time:
            raise ValueError(
                f"Non-monotonic timestamp on {event_id}: {event['event_time_utc']} < {self.last_event_time.isoformat()}"
            )
        action = event["action"]
        if action not in VALID_ACTIONS:
            raise ValueError(f"Unknown lifecycle action on {event_id}: {action!r}")

        self.last_event_time = ts
        order_id = event["order_id"]
        actor = event["actor"]
        actual_hash_before = hash_holdings(self.actual_holdings)
        existing = self.orders.get(order_id)
        state_before = existing.state if existing else None

        # --- 1. DRAFT_ORDER ---
        if action == "DRAFT_ORDER":
            if existing is not None:
                return self._finalize_trace_entry(
                    event, "REJECTED", "ORDER_ALREADY_EXISTS", state_before, state_before, actual_hash_before
                )
            cost = purchase_cost_usd(event["par_usd"], event["price_bp"])
            order = TradeOrder(
                order_id=order_id,
                borrower=event["borrower"],
                sector=event["sector"],
                par_usd=event["par_usd"],
                price_bp=event["price_bp"],
                coupon_bp=event["coupon_bp"],
                wal_years=event["wal_years"],
                purchase_cost_usd=cost,
                state=HYPOTHETICAL_DRAFT,
            )
            order.history.append(
                {"event_id": event_id, "action": action, "transition": f"NONE->{HYPOTHETICAL_DRAFT}"}
            )
            self.orders[order_id] = order
            sim = self.simulate_hypothetical(order)
            return self._finalize_trace_entry(
                event,
                "APPLIED",
                "DRAFT_STAGED_NO_COMMITMENT",
                None,
                order.state,
                actual_hash_before,
                extra={"hypothetical_preview": sim},
            )

        if existing is None:
            return self._finalize_trace_entry(
                event, "REJECTED", "UNKNOWN_ORDER_ID", None, None, actual_hash_before
            )

        order = existing

        # --- 2. APPROVE_ORDER ---
        if action == "APPROVE_ORDER":
            if actor != "investment_committee":
                return self._finalize_trace_entry(
                    event, "REJECTED", "UNAUTHORIZED_APPROVER", state_before, order.state, actual_hash_before
                )
            if order.state != HYPOTHETICAL_DRAFT:
                return self._finalize_trace_entry(
                    event,
                    "REJECTED",
                    f"ILLEGAL_TRANSITION:{order.state}->COMMITTEE_APPROVED",
                    state_before,
                    order.state,
                    actual_hash_before,
                )
            approval_id = event["approval_id"]
            expires_str = event["approval_expires_utc"]
            if not approval_id or not expires_str:
                return self._finalize_trace_entry(
                    event, "REJECTED", "MISSING_APPROVAL_TERMS", state_before, order.state, actual_hash_before
                )
            if parse_utc(expires_str) <= ts:
                return self._finalize_trace_entry(
                    event, "REJECTED", "APPROVAL_EXPIRY_NOT_IN_FUTURE", state_before, order.state, actual_hash_before
                )
            sim = self.simulate_hypothetical(order)
            if not sim["feasible_liquidity"]:
                return self._finalize_trace_entry(
                    event, "REJECTED", "INSUFFICIENT_FREE_LIQUIDITY", state_before, order.state, actual_hash_before
                )
            if not sim["metrics"]["all_passed"]:
                return self._finalize_trace_entry(
                    event, "REJECTED", "COMPLIANCE_BREACH_ON_APPROVAL", state_before, order.state, actual_hash_before
                )
            order.approval_id = approval_id
            order.approval_epoch = self.compliance_epoch
            order.approval_expires_utc = expires_str
            order.approved_snapshot_hash = self.compliance_snapshot_hash()
            self._record_transition(order, COMMITTEE_APPROVED, event_id, action)
            return self._finalize_trace_entry(
                event,
                "APPLIED",
                "COMMITTEE_APPROVAL_GRANTED",
                state_before,
                order.state,
                actual_hash_before,
                extra={
                    "approval_id": approval_id,
                    "approval_epoch": order.approval_epoch,
                    "approval_expires_utc": expires_str,
                },
            )

        # --- 3. COMMIT_ORDER / COMMIT_LOST_ACK / RETRY_COMMIT_SAME_KEY ---
        if action in ("COMMIT_ORDER", "COMMIT_LOST_ACK", "RETRY_COMMIT_SAME_KEY"):
            idem_key = event["idempotency_key"]
            if not idem_key:
                return self._finalize_trace_entry(
                    event, "REJECTED", "MISSING_IDEMPOTENCY_KEY", state_before, order.state, actual_hash_before
                )

            # Check cross-order idempotency key collision first
            if idem_key in self.idempotency_ledger and self.idempotency_ledger[idem_key]["order_id"] != order_id:
                return self._finalize_trace_entry(
                    event, "REJECTED", "IDEMPOTENCY_KEY_COLLISION", state_before, order.state, actual_hash_before
                )

            # Idempotent deduplication if order is already in LOST_ACK_RECOVERY or COMMITTED_PENDING
            if order.state in (LOST_ACK_RECOVERY, COMMITTED_PENDING):
                if idem_key == order.idempotency_key:
                    self.idempotency_ledger[idem_key]["deduped_replays"] += 1
                    self._record_transition(order, order.state, event_id, action)
                    return self._finalize_trace_entry(
                        event,
                        "DEDUPED_REPLAY",
                        "IDEMPOTENT_REPLAY_DEDUPED",
                        state_before,
                        order.state,
                        actual_hash_before,
                        extra={
                            "idempotency_key": idem_key,
                            "deduped_replays": self.idempotency_ledger[idem_key]["deduped_replays"],
                        },
                    )
                return self._finalize_trace_entry(
                    event,
                    "REJECTED",
                    "DUPLICATE_COMMIT_NEW_KEY_BLOCKED",
                    state_before,
                    order.state,
                    actual_hash_before,
                    extra={"attempted_key": idem_key, "existing_key": order.idempotency_key},
                )

            if action == "RETRY_COMMIT_SAME_KEY":
                return self._finalize_trace_entry(
                    event,
                    "REJECTED",
                    f"RETRY_REQUIRES_PENDING_OR_RECOVERY:{order.state}",
                    state_before,
                    order.state,
                    actual_hash_before,
                )

            # Enforce explicit authority gate: HYPOTHETICAL_DRAFT cannot bypass committee approval
            if order.state == HYPOTHETICAL_DRAFT:
                return self._finalize_trace_entry(
                    event,
                    "REJECTED",
                    "ILLEGAL_TRANSITION:MISSING_COMMITTEE_APPROVAL",
                    state_before,
                    order.state,
                    actual_hash_before,
                )

            # Explicitly reject reuse of expired approvals
            if order.state == EXPIRED:
                return self._finalize_trace_entry(
                    event,
                    "REJECTED",
                    "APPROVAL_EXPIRED_REQUIRES_REAPPROVAL",
                    state_before,
                    order.state,
                    actual_hash_before,
                    extra={"expiry_reason": order.expiry_reason},
                )

            if order.state != COMMITTEE_APPROVED:
                return self._finalize_trace_entry(
                    event,
                    "REJECTED",
                    f"ILLEGAL_TRANSITION:{order.state}->COMMIT",
                    state_before,
                    order.state,
                    actual_hash_before,
                )

            # Check approval ID match
            if event["approval_id"] != order.approval_id:
                return self._finalize_trace_entry(
                    event, "REJECTED", "APPROVAL_ID_MISMATCH", state_before, order.state, actual_hash_before
                )

            # Defense-in-depth epoch freshness check
            if order.approval_epoch != self.compliance_epoch:
                order.expiry_reason = "AUTO_EXPIRED_STALE_EPOCH"
                self._record_transition(order, EXPIRED, event_id, action)
                return self._finalize_trace_entry(
                    event,
                    "REJECTED",
                    "APPROVAL_EXPIRED_REQUIRES_REAPPROVAL",
                    state_before,
                    order.state,
                    actual_hash_before,
                    extra={"expiry_reason": order.expiry_reason},
                )

            # Check wall-clock approval TTL expiry
            if order.approval_expires_utc and ts > parse_utc(order.approval_expires_utc):
                order.expiry_reason = "APPROVAL_TTL_EXPIRED"
                self._record_transition(order, EXPIRED, event_id, action)
                return self._finalize_trace_entry(
                    event,
                    "REJECTED",
                    "APPROVAL_TTL_EXPIRED",
                    state_before,
                    order.state,
                    actual_hash_before,
                    extra={"approval_expires_utc": order.approval_expires_utc},
                )

            # Re-verify free cash & compliance right before binding commitment
            sim = self.simulate_hypothetical(order)
            if not sim["feasible_liquidity"]:
                return self._finalize_trace_entry(
                    event, "REJECTED", "INSUFFICIENT_FREE_LIQUIDITY", state_before, order.state, actual_hash_before
                )
            if not sim["metrics"]["all_passed"]:
                return self._finalize_trace_entry(
                    event, "REJECTED", "COMPLIANCE_BREACH_ON_COMMIT", state_before, order.state, actual_hash_before
                )

            # Bind idempotency key and reserve cash cleanly (never touches actual_holdings!)
            target_state = COMMITTED_PENDING if action == "COMMIT_ORDER" else LOST_ACK_RECOVERY
            self.free_cash_usd -= order.purchase_cost_usd
            self.reserved_cash_usd += order.purchase_cost_usd
            self.pending_holdings[order_id] = order.to_loan_record()
            order.idempotency_key = idem_key
            self.idempotency_ledger[idem_key] = {
                "order_id": order_id,
                "first_event_id": event_id,
                "purchase_cost_usd": order.purchase_cost_usd,
                "deduped_replays": 0,
                "status": target_state,
            }
            self._record_transition(order, target_state, event_id, action)
            reason = "COMMITTED_CASH_RESERVED" if target_state == COMMITTED_PENDING else "ACK_LOST_DEFENSIVE_RESERVE"
            return self._finalize_trace_entry(
                event,
                "APPLIED",
                reason,
                state_before,
                order.state,
                actual_hash_before,
                extra={"idempotency_key": idem_key, "reserved_delta_usd": order.purchase_cost_usd},
            )

        # --- 4. CONFIRM_LOST_ACK ---
        if action == "CONFIRM_LOST_ACK":
            if order.state != LOST_ACK_RECOVERY:
                return self._finalize_trace_entry(
                    event,
                    "REJECTED",
                    f"ILLEGAL_TRANSITION:{order.state}->COMMITTED_PENDING",
                    state_before,
                    order.state,
                    actual_hash_before,
                )
            if event["idempotency_key"] != order.idempotency_key:
                return self._finalize_trace_entry(
                    event, "REJECTED", "IDEMPOTENCY_KEY_MISMATCH", state_before, order.state, actual_hash_before
                )
            self._record_transition(order, COMMITTED_PENDING, event_id, action)
            self.idempotency_ledger[order.idempotency_key]["status"] = COMMITTED_PENDING
            return self._finalize_trace_entry(
                event,
                "APPLIED",
                "LOST_ACK_CONFIRMED_SINGLE_COMMIT",
                state_before,
                order.state,
                actual_hash_before,
                extra={"idempotency_key": order.idempotency_key},
            )

        # --- 5. VOID_LOST_ACK ---
        if action == "VOID_LOST_ACK":
            if order.state != LOST_ACK_RECOVERY:
                return self._finalize_trace_entry(
                    event,
                    "REJECTED",
                    f"ILLEGAL_TRANSITION:{order.state}->CANCELLED",
                    state_before,
                    order.state,
                    actual_hash_before,
                )
            if event["idempotency_key"] != order.idempotency_key:
                return self._finalize_trace_entry(
                    event, "REJECTED", "IDEMPOTENCY_KEY_MISMATCH", state_before, order.state, actual_hash_before
                )
            self.reserved_cash_usd -= order.purchase_cost_usd
            self.free_cash_usd += order.purchase_cost_usd
            del self.pending_holdings[order_id]
            self._record_transition(order, CANCELLED, event_id, action)
            self.idempotency_ledger[order.idempotency_key]["status"] = CANCELLED
            return self._finalize_trace_entry(
                event,
                "APPLIED",
                "LOST_ACK_VOIDED_RESERVE_RELEASED",
                state_before,
                order.state,
                actual_hash_before,
                extra={"released_cash_usd": order.purchase_cost_usd},
            )

        # --- 6. SETTLE_ORDER ---
        if action == "SETTLE_ORDER":
            if actor != "haven_trustee":
                return self._finalize_trace_entry(
                    event, "REJECTED", "UNAUTHORIZED_SETTLEMENT_CONFIRMER", state_before, order.state, actual_hash_before
                )
            if order.state != COMMITTED_PENDING:
                return self._finalize_trace_entry(
                    event,
                    "REJECTED",
                    f"ILLEGAL_TRANSITION:{order.state}->SETTLED_ACTUAL",
                    state_before,
                    order.state,
                    actual_hash_before,
                )
            self.reserved_cash_usd -= order.purchase_cost_usd
            self.settled_outflow_usd += order.purchase_cost_usd
            loan_rec = self.pending_holdings.pop(order_id)
            self.actual_holdings[order_id] = loan_rec
            self._record_transition(order, SETTLED_ACTUAL, event_id, action)
            if order.idempotency_key in self.idempotency_ledger:
                self.idempotency_ledger[order.idempotency_key]["status"] = SETTLED_ACTUAL
            return self._finalize_trace_entry(
                event,
                "APPLIED",
                "SETTLED_INTO_ACTUAL_HOLDINGS",
                state_before,
                order.state,
                actual_hash_before,
                extra={"wired_cash_usd": order.purchase_cost_usd, "added_actual_par_usd": order.par_usd},
            )

        # --- 7. FAIL_SETTLEMENT (ACCEPTANCE CHALLENGE) ---
        if action == "FAIL_SETTLEMENT":
            if actor not in ("haven_trustee", "ops_compliance"):
                return self._finalize_trace_entry(
                    event, "REJECTED", "UNAUTHORIZED_FAILURE_REPORTER", state_before, order.state, actual_hash_before
                )
            if order.state != COMMITTED_PENDING:
                return self._finalize_trace_entry(
                    event,
                    "REJECTED",
                    f"ILLEGAL_TRANSITION:{order.state}->FAILED_SETTLEMENT",
                    state_before,
                    order.state,
                    actual_hash_before,
                )

            # Capture pre-failure pro forma ratios & liquidity for explicit recalculation audit
            pre_fail_proforma = self.proforma_metrics()
            pre_fail_free_cash = self.free_cash_usd
            pre_fail_reserved_cash = self.reserved_cash_usd

            # 1) Move pending commitment to FAILED_SETTLEMENT; NEVER touch actual_holdings!
            self.reserved_cash_usd -= order.purchase_cost_usd
            self.free_cash_usd += order.purchase_cost_usd
            del self.pending_holdings[order_id]
            self._record_transition(order, FAILED_SETTLEMENT, event_id, action)
            if order.idempotency_key in self.idempotency_ledger:
                self.idempotency_ledger[order.idempotency_key]["status"] = FAILED_SETTLEMENT

            # 2) Recalculate liquidity & ALL 4 dependent compliance ratios BEFORE approval cascade
            post_fail_proforma = self.proforma_metrics()
            is_material = order.par_usd >= MATERIAL_FAILURE_PAR_THRESHOLD_USD
            auto_expired_orders: list[str] = []

            # 3) Automatically expire prior open committee approvals on material settlement failure
            if is_material:
                self.compliance_epoch += 1
                for oid, other in sorted(self.orders.items()):
                    if other.state == COMMITTEE_APPROVED and (
                        other.approval_epoch is None or other.approval_epoch < self.compliance_epoch
                    ):
                        other.expiry_reason = "AUTO_EXPIRED_MATERIAL_SETTLEMENT_FAILURE"
                        self._record_transition(other, EXPIRED, event_id, "AUTO_EXPIRE_ON_SETTLEMENT_FAILURE")
                        auto_expired_orders.append(oid)

            return self._finalize_trace_entry(
                event,
                "APPLIED",
                "SETTLEMENT_FAILED_ACTUAL_UNCHANGED_APPROVALS_EXPIRED"
                if is_material
                else "SETTLEMENT_FAILED_ACTUAL_UNCHANGED",
                state_before,
                order.state,
                actual_hash_before,
                extra={
                    "material_failure": is_material,
                    "released_cash_usd": order.purchase_cost_usd,
                    "auto_expired_orders": auto_expired_orders,
                    "recalculation_bridge": {
                        "free_cash_before_usd": pre_fail_free_cash,
                        "free_cash_after_usd": self.free_cash_usd,
                        "reserved_cash_before_usd": pre_fail_reserved_cash,
                        "reserved_cash_after_usd": self.reserved_cash_usd,
                        "proforma_oc_before_pct": pre_fail_proforma["oc"]["pct"],
                        "proforma_oc_after_pct": post_fail_proforma["oc"]["pct"],
                        "proforma_ic_before_pct": pre_fail_proforma["ic"]["pct"],
                        "proforma_ic_after_pct": post_fail_proforma["ic"]["pct"],
                        "proforma_wal_before_yrs": pre_fail_proforma["wal"]["years"],
                        "proforma_wal_after_yrs": post_fail_proforma["wal"]["years"],
                        "proforma_healthcare_before_pct": pre_fail_proforma["sector_cap"]["sectors"]
                        .get("Healthcare", {})
                        .get("pct", "0.0000"),
                        "proforma_healthcare_after_pct": post_fail_proforma["sector_cap"]["sectors"]
                        .get("Healthcare", {})
                        .get("pct", "0.0000"),
                        "proforma_max_sector_before_pct": pre_fail_proforma["sector_cap"]["max_pct"],
                        "proforma_max_sector_after_pct": post_fail_proforma["sector_cap"]["max_pct"],
                    },
                },
            )

        # --- 8. CANCEL_ORDER ---
        if action == "CANCEL_ORDER":
            if order.state not in (HYPOTHETICAL_DRAFT, COMMITTEE_APPROVED):
                return self._finalize_trace_entry(
                    event,
                    "REJECTED",
                    f"ILLEGAL_TRANSITION:{order.state}->CANCELLED",
                    state_before,
                    order.state,
                    actual_hash_before,
                )
            self._record_transition(order, CANCELLED, event_id, action)
            return self._finalize_trace_entry(
                event, "APPLIED", "ORDER_CANCELLED_PRE_COMMIT", state_before, order.state, actual_hash_before
            )

        # --- 9. EXPIRE_APPROVAL ---
        if action == "EXPIRE_APPROVAL":
            if order.state != COMMITTEE_APPROVED:
                return self._finalize_trace_entry(
                    event,
                    "REJECTED",
                    f"ILLEGAL_TRANSITION:{order.state}->EXPIRED",
                    state_before,
                    order.state,
                    actual_hash_before,
                )
            order.expiry_reason = "EXPLICIT_APPROVAL_EXPIRY"
            self._record_transition(order, EXPIRED, event_id, action)
            return self._finalize_trace_entry(
                event, "APPLIED", "APPROVAL_EXPIRED", state_before, order.state, actual_hash_before
            )

        raise RuntimeError(f"Unhandled action: {action}")


def load_events(path: Path | None = None) -> list[dict[str, Any]]:
    """Load and strictly validate lifecycle events from CSV."""
    target = path or (T23_DIR / "events.csv")
    rows: list[dict[str, Any]] = []
    seen_event_ids: set[str] = set()
    with target.open(encoding="utf-8", newline="") as f:
        for raw in csv.DictReader(f):
            eid = raw["event_id"].strip()
            if not eid or eid in seen_event_ids:
                raise ValueError(f"Duplicate or empty event_id: {eid!r}")
            seen_event_ids.add(eid)
            parse_utc(raw["event_time_utc"].strip())
            exp_utc = raw["approval_expires_utc"].strip()
            if exp_utc:
                parse_utc(exp_utc)
            action = raw["action"].strip()
            if action not in VALID_ACTIONS:
                raise ValueError(f"Invalid action on {eid}: {action!r}")
            rows.append(
                {
                    "event_id": eid,
                    "event_time_utc": raw["event_time_utc"].strip(),
                    "settlement_day": raw["settlement_day"].strip(),
                    "order_id": raw["order_id"].strip(),
                    "borrower": raw["borrower"].strip(),
                    "sector": raw["sector"].strip(),
                    "par_usd": parse_pos_int(raw["par_usd"], "par_usd"),
                    "price_bp": parse_pos_int(raw["price_bp"], "price_bp"),
                    "coupon_bp": parse_pos_int(raw["coupon_bp"], "coupon_bp"),
                    "wal_years": parse_pos_fraction(raw["wal_years"], "wal_years"),
                    "action": action,
                    "approval_id": raw["approval_id"].strip(),
                    "approval_expires_utc": exp_utc,
                    "idempotency_key": raw["idempotency_key"].strip(),
                    "actor": raw["actor"].strip(),
                    "notes": raw["notes"].strip(),
                }
            )
    return rows


def run_all(events_path: Path | None = None) -> dict[str, Any]:
    """Replay all Chapter 23 T23 lifecycle events and return full evidence packet."""
    events = load_events(events_path)
    engine = TradeLifecycleEngine()
    baseline_actual = engine.actual_metrics()
    baseline_proforma = engine.proforma_metrics()

    for ev in events:
        engine.apply_event(ev)

    applied_n = sum(1 for e in engine.trace if e["outcome"] == "APPLIED")
    deduped_n = sum(1 for e in engine.trace if e["outcome"] == "DEDUPED_REPLAY")
    rejected_n = sum(1 for e in engine.trace if e["outcome"] == "REJECTED")

    return {
        "deal": DEAL_NAME,
        "branch": BRANCH_NAME,
        "manager": MANAGER_NAME,
        "trustee": TRUSTEE_NAME,
        "baseline_as_of_utc": BASELINE_AS_OF_UTC,
        "capital_structure": {
            "class_a_debt_usd": CLASS_A_DEBT_USD,
            "class_b_debt_usd": CLASS_B_DEBT_USD,
            "covered_debt_usd": COVERED_DEBT_USD,
            "equity_usd": EQUITY_USD,
            "initial_principal_cash_usd": INITIAL_PRINCIPAL_CASH_USD,
            "cash_coupon_bp": CASH_COUPON_BP,
            "prior_senior_expenses_usd": PRIOR_SENIOR_EXPENSES_USD,
            "scheduled_debt_interest_usd": SCHEDULED_DEBT_INTEREST_USD,
            "material_failure_par_threshold_usd": MATERIAL_FAILURE_PAR_THRESHOLD_USD,
        },
        "thresholds": {
            "oc_min_pct": format_pct(OC_MIN_RATIO, 2),
            "ic_min_pct": format_pct(IC_MIN_RATIO, 2),
            "wal_max_years": format_decimal(WAL_MAX_YEARS, 2),
            "sector_cap_max_pct": format_pct(SECTOR_CAP_MAX_RATIO, 2),
        },
        "summary": {
            "total_events": len(engine.trace),
            "applied_count": applied_n,
            "deduped_replay_count": deduped_n,
            "rejected_count": rejected_n,
            "final_compliance_epoch": engine.compliance_epoch,
            "final_free_cash_usd": engine.free_cash_usd,
            "final_reserved_cash_usd": engine.reserved_cash_usd,
            "final_settled_outflow_usd": engine.settled_outflow_usd,
            "final_actual_loan_count": len(engine.actual_holdings),
            "final_pending_loan_count": len(engine.pending_holdings),
            "final_order_states": {oid: o.state for oid, o in sorted(engine.orders.items())},
        },
        "baseline": {
            "actual_metrics": baseline_actual,
            "proforma_metrics": baseline_proforma,
        },
        "final": {
            "actual_holdings": [
                {
                    "facility_id": k,
                    "borrower": v["borrower"],
                    "sector": v["sector"],
                    "par_usd": v["par_usd"],
                    "coupon_bp": v["coupon_bp"],
                    "wal_years": format_decimal(v["wal_years"], 2),
                }
                for k, v in sorted(engine.actual_holdings.items())
            ],
            "pending_holdings": list(engine.pending_holdings.keys()),
            "actual_metrics": engine.actual_metrics(),
            "proforma_metrics": engine.proforma_metrics(),
        },
        "orders": {oid: o.to_summary_dict() for oid, o in sorted(engine.orders.items())},
        "idempotency_ledger": engine.idempotency_ledger,
        "trace": engine.trace,
    }


def write_evidence() -> tuple[Path, Path]:
    """Write evidence/lifecycle23.json and evidence/t23-key.csv deterministically."""
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    packet = run_all()

    json_path = EVIDENCE_DIR / "lifecycle23.json"
    json_path.write_text(json.dumps(packet, indent=2) + "\n", encoding="utf-8")

    csv_path = EVIDENCE_DIR / "t23-key.csv"
    fieldnames = [
        "event_id",
        "order_id",
        "action",
        "outcome",
        "order_state_after",
        "actual_loan_par_usd",
        "pending_loan_par_usd",
        "free_cash_usd",
        "reserved_cash_usd",
        "proforma_oc_pct",
        "proforma_ic_pct",
        "proforma_wal_yrs",
        "proforma_max_sector_pct",
        "compliance_epoch",
        "reason_code",
    ]
    with csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for row in packet["trace"]:
            act_par = row["actual_metrics"]["loan_par_usd"]
            pf_par = row["proforma_metrics"]["loan_par_usd"]
            pending_par = pf_par - act_par
            writer.writerow(
                {
                    "event_id": row["event_id"],
                    "order_id": row["order_id"],
                    "action": row["action"],
                    "outcome": row["outcome"],
                    "order_state_after": row["order_state_after"] or "",
                    "actual_loan_par_usd": act_par,
                    "pending_loan_par_usd": pending_par,
                    "free_cash_usd": row["liquidity"]["free_cash_usd"],
                    "reserved_cash_usd": row["liquidity"]["reserved_cash_usd"],
                    "proforma_oc_pct": row["proforma_metrics"]["oc"]["pct"],
                    "proforma_ic_pct": row["proforma_metrics"]["ic"]["pct"],
                    "proforma_wal_yrs": row["proforma_metrics"]["wal"]["years"],
                    "proforma_max_sector_pct": row["proforma_metrics"]["sector_cap"]["max_pct"],
                    "compliance_epoch": row["compliance_epoch"],
                    "reason_code": row["reason_code"],
                }
            )
    return json_path, csv_path


if __name__ == "__main__":
    write_evidence()
    print(json.dumps(run_all()["summary"], indent=2))
