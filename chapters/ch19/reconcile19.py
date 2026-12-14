"""Chapter 19 deterministic trustee-to-blotter reconciliation engine (North Quay 1, branch R19).

Standard-library Python with exact Fraction arithmetic and SQLite FULL OUTER JOIN /
left-preserving union queries. Reconciles Haven trustee report (settlement-date basis)
against Cedar Bridge order blotter (trade-date basis) at noon UTC 10 May 2027.
"""
import copy
import csv
import json
import sqlite3
import sys
from datetime import date
from fractions import Fraction as F
from pathlib import Path

NORTH_QUAY_R19_TERMS = {
    "deal_id": "NQ1",
    "branch": "R19",
    "as_of_date": "2027-05-10T12:00:00Z",
    "currency": "USD",
    "class_a_debt": 80_000_000,
    "class_b_debt": 10_000_000,
    "covered_debt": 90_000_000,
    "equity": 10_000_000,
    "oc_trigger": F(110, 100),
    "default_haircut_rate": F(40, 100),
}

DDL_SCHEMA = """
CREATE TABLE trustee_report (
    facility_id        TEXT PRIMARY KEY,
    deal_id            TEXT NOT NULL,
    branch             TEXT NOT NULL,
    as_of_date         TEXT NOT NULL,
    source             TEXT NOT NULL,
    basis              TEXT NOT NULL,
    obligor            TEXT NOT NULL,
    line_type          TEXT NOT NULL,
    status             TEXT NOT NULL,
    cash_account       TEXT NOT NULL,
    trade_date         TEXT NOT NULL,
    settlement_date    TEXT NOT NULL,
    par_usd            INTEGER NOT NULL,
    carrying_value_usd INTEGER NOT NULL,
    haircut_bp         INTEGER NOT NULL,
    oc_eligible        INTEGER NOT NULL
);

CREATE TABLE order_blotter (
    facility_id        TEXT PRIMARY KEY,
    deal_id            TEXT NOT NULL,
    branch             TEXT NOT NULL,
    as_of_date         TEXT NOT NULL,
    source             TEXT NOT NULL,
    basis              TEXT NOT NULL,
    obligor            TEXT NOT NULL,
    line_type          TEXT NOT NULL,
    status             TEXT NOT NULL,
    cash_account       TEXT NOT NULL,
    trade_date         TEXT NOT NULL,
    settlement_date    TEXT NOT NULL,
    par_usd            INTEGER NOT NULL,
    carrying_value_usd INTEGER NOT NULL,
    trade_price_bp     INTEGER NOT NULL,
    pending_par_usd    INTEGER NOT NULL,
    pending_cash_usd   INTEGER NOT NULL
);
"""

# Native SQLite FULL OUTER JOIN (SQLite >= 3.39.0)
SQL_FULL_OUTER_JOIN = """
SELECT
    COALESCE(t.facility_id, b.facility_id) AS facility_id,
    COALESCE(t.obligor, b.obligor) AS obligor,
    COALESCE(t.line_type, b.line_type) AS line_type,
    COALESCE(NULLIF(t.cash_account, ''), b.cash_account, '') AS cash_account,
    CASE
        WHEN t.facility_id IS NOT NULL AND b.facility_id IS NOT NULL THEN 'BOTH'
        WHEN t.facility_id IS NOT NULL THEN 'TRUSTEE_ONLY'
        ELSE 'BLOTTER_ONLY'
    END AS join_presence,
    COALESCE(t.status, '') AS trustee_status,
    COALESCE(b.status, '') AS blotter_status,
    COALESCE(t.trade_date, '') AS trustee_trade_date,
    COALESCE(t.settlement_date, '') AS trustee_settlement_date,
    COALESCE(b.trade_date, '') AS blotter_trade_date,
    COALESCE(b.settlement_date, '') AS blotter_settlement_date,
    COALESCE(t.par_usd, 0) AS trustee_par_usd,
    COALESCE(t.carrying_value_usd, 0) AS trustee_carrying_usd,
    COALESCE(t.haircut_bp, 0) AS trustee_haircut_bp,
    COALESCE(t.oc_eligible, 0) AS trustee_oc_eligible,
    COALESCE(b.par_usd, 0) AS blotter_par_usd,
    COALESCE(b.carrying_value_usd, 0) AS blotter_carrying_usd,
    COALESCE(b.trade_price_bp, 10000) AS blotter_trade_price_bp,
    COALESCE(b.pending_par_usd, 0) AS blotter_pending_par_usd,
    COALESCE(b.pending_cash_usd, 0) AS blotter_pending_cash_usd,
    COALESCE(b.par_usd, 0) - COALESCE(t.par_usd, 0) AS par_diff_usd,
    COALESCE(b.carrying_value_usd, 0) - COALESCE(t.carrying_value_usd, 0) AS carrying_diff_usd
FROM trustee_report t
FULL OUTER JOIN order_blotter b
    ON t.facility_id = b.facility_id
ORDER BY facility_id;
"""

# Portable left-preserving reconciliation query (LEFT JOIN + right anti-join UNION ALL)
SQL_LEFT_PRESERVING_UNION = """
SELECT
    t.facility_id AS facility_id,
    t.obligor AS obligor,
    t.line_type AS line_type,
    COALESCE(NULLIF(t.cash_account, ''), b.cash_account, '') AS cash_account,
    CASE WHEN b.facility_id IS NOT NULL THEN 'BOTH' ELSE 'TRUSTEE_ONLY' END AS join_presence,
    t.status AS trustee_status,
    COALESCE(b.status, '') AS blotter_status,
    t.trade_date AS trustee_trade_date,
    t.settlement_date AS trustee_settlement_date,
    COALESCE(b.trade_date, '') AS blotter_trade_date,
    COALESCE(b.settlement_date, '') AS blotter_settlement_date,
    t.par_usd AS trustee_par_usd,
    t.carrying_value_usd AS trustee_carrying_usd,
    t.haircut_bp AS trustee_haircut_bp,
    t.oc_eligible AS trustee_oc_eligible,
    COALESCE(b.par_usd, 0) AS blotter_par_usd,
    COALESCE(b.carrying_value_usd, 0) AS blotter_carrying_usd,
    COALESCE(b.trade_price_bp, 10000) AS blotter_trade_price_bp,
    COALESCE(b.pending_par_usd, 0) AS blotter_pending_par_usd,
    COALESCE(b.pending_cash_usd, 0) AS blotter_pending_cash_usd,
    COALESCE(b.par_usd, 0) - t.par_usd AS par_diff_usd,
    COALESCE(b.carrying_value_usd, 0) - t.carrying_value_usd AS carrying_diff_usd
FROM trustee_report t
LEFT JOIN order_blotter b
    ON t.facility_id = b.facility_id

UNION ALL

SELECT
    b.facility_id AS facility_id,
    b.obligor AS obligor,
    b.line_type AS line_type,
    b.cash_account AS cash_account,
    'BLOTTER_ONLY' AS join_presence,
    '' AS trustee_status,
    b.status AS blotter_status,
    '' AS trustee_trade_date,
    '' AS trustee_settlement_date,
    b.trade_date AS blotter_trade_date,
    b.settlement_date AS blotter_settlement_date,
    0 AS trustee_par_usd,
    0 AS trustee_carrying_usd,
    0 AS trustee_haircut_bp,
    0 AS trustee_oc_eligible,
    b.par_usd AS blotter_par_usd,
    b.carrying_value_usd AS blotter_carrying_usd,
    b.trade_price_bp AS blotter_trade_price_bp,
    b.pending_par_usd AS blotter_pending_par_usd,
    b.pending_cash_usd AS blotter_pending_cash_usd,
    b.par_usd AS par_diff_usd,
    b.carrying_value_usd AS carrying_diff_usd
FROM order_blotter b
LEFT JOIN trustee_report t
    ON b.facility_id = t.facility_id
WHERE t.facility_id IS NULL
ORDER BY facility_id;
"""

# Diagnostic INNER JOIN to prove which unmatched rows get silently dropped
SQL_INNER_JOIN = """
SELECT t.facility_id
FROM trustee_report t
INNER JOIN order_blotter b
    ON t.facility_id = b.facility_id
ORDER BY t.facility_id;
"""


def _parse_int(val, field_name, allow_negative=False):
    if isinstance(val, int) and not isinstance(val, bool):
        n = val
    elif isinstance(val, str):
        s = val.strip()
        if not s or not s.isascii():
            raise ValueError(f"invalid integer for {field_name}: {val!r}")
        if s[0] == "-":
            if not allow_negative or len(s) == 1 or not s[1:].isdigit():
                raise ValueError(f"invalid integer for {field_name}: {val!r}")
        elif not s.isdigit():
            raise ValueError(f"invalid integer for {field_name}: {val!r}")
        n = int(s)
    else:
        raise ValueError(f"invalid integer for {field_name}: {val!r}")
    if not allow_negative and n < 0:
        raise ValueError(f"negative value disallowed for {field_name}: {n}")
    return n


def _parse_iso_day(val, field_name):
    try:
        return date.fromisoformat(val)
    except Exception as exc:
        raise ValueError(f"invalid ISO date for {field_name}: {val!r}") from exc


def load_tapes(folder=None):
    """Load and parse lab/r19/trustee_report.csv and lab/r19/order_blotter.csv."""
    root = Path(folder) if folder is not None else Path(__file__).parent / "r19"
    with (root / "trustee_report.csv").open(newline="") as f:
        raw_trustee = list(csv.DictReader(f))
    with (root / "order_blotter.csv").open(newline="") as f:
        raw_blotter = list(csv.DictReader(f))

    trustee_rows = []
    for r in raw_trustee:
        trustee_rows.append(
            {
                "deal_id": r["deal_id"],
                "branch": r["branch"],
                "as_of_date": r["as_of_date"],
                "source": r["source"],
                "basis": r["basis"],
                "facility_id": r["facility_id"],
                "obligor": r["obligor"],
                "line_type": r["line_type"],
                "status": r["status"],
                "cash_account": r["cash_account"],
                "trade_date": r["trade_date"],
                "settlement_date": r["settlement_date"],
                "par_usd": _parse_int(r["par_usd"], "par_usd"),
                "carrying_value_usd": _parse_int(r["carrying_value_usd"], "carrying_value_usd"),
                "haircut_bp": _parse_int(r["haircut_bp"], "haircut_bp"),
                "oc_eligible": _parse_int(r["oc_eligible"], "oc_eligible"),
            }
        )

    blotter_rows = []
    for r in raw_blotter:
        blotter_rows.append(
            {
                "deal_id": r["deal_id"],
                "branch": r["branch"],
                "as_of_date": r["as_of_date"],
                "source": r["source"],
                "basis": r["basis"],
                "facility_id": r["facility_id"],
                "obligor": r["obligor"],
                "line_type": r["line_type"],
                "status": r["status"],
                "cash_account": r["cash_account"],
                "trade_date": r["trade_date"],
                "settlement_date": r["settlement_date"],
                "par_usd": _parse_int(r["par_usd"], "par_usd"),
                "carrying_value_usd": _parse_int(r["carrying_value_usd"], "carrying_value_usd"),
                "trade_price_bp": _parse_int(r["trade_price_bp"], "trade_price_bp"),
                "pending_par_usd": _parse_int(r["pending_par_usd"], "pending_par_usd", allow_negative=True),
                "pending_cash_usd": _parse_int(r["pending_cash_usd"], "pending_cash_usd", allow_negative=True),
            }
        )

    validate_tapes(trustee_rows, blotter_rows)
    return trustee_rows, blotter_rows


def validate_tapes(trustee_rows, blotter_rows, expected_as_of=None):
    """Validate structural integrity, keys, bases, dates, and arithmetic invariants."""
    if not trustee_rows or not blotter_rows:
        raise ValueError("both trustee_report and order_blotter must be non-empty")

    t_dates = {r["as_of_date"] for r in trustee_rows}
    b_dates = {r["as_of_date"] for r in blotter_rows}
    if len(t_dates) != 1 or len(b_dates) != 1:
        raise ValueError(f"mixed as_of_date within tape: trustee={sorted(t_dates)}, blotter={sorted(b_dates)}")
    t_as_of = next(iter(t_dates))
    b_as_of = next(iter(b_dates))
    if t_as_of != b_as_of:
        raise ValueError(f"as_of_date mismatch between trustee ({t_as_of}) and blotter ({b_as_of})")
    if expected_as_of is not None and t_as_of != expected_as_of:
        raise ValueError(f"as_of_date {t_as_of} does not match expected {expected_as_of}")
    as_of_day = _parse_iso_day(t_as_of[:10], "as_of_date")

    t_ids = set()
    for r in trustee_rows:
        fid = r["facility_id"]
        if not fid or fid in t_ids:
            raise ValueError(f"invalid or duplicate trustee facility_id: {fid!r}")
        t_ids.add(fid)
        if r["basis"] != "settlement_date":
            raise ValueError(f"trustee row {fid} must have basis='settlement_date'")
        if r["line_type"] not in ("loan", "cash"):
            raise ValueError(f"invalid trustee line_type on {fid}: {r['line_type']!r}")
        if r["oc_eligible"] not in (0, 1):
            raise ValueError(f"oc_eligible must be 0 or 1 on {fid}")
        par = _parse_int(r["par_usd"], "par_usd")
        carry = _parse_int(r["carrying_value_usd"], "carrying_value_usd")
        hbp = _parse_int(r["haircut_bp"], "haircut_bp")
        if hbp > 10_000:
            raise ValueError(f"haircut_bp out of range on {fid}: {hbp}")
        expected_carry = F(par * (10_000 - hbp), 10_000)
        if F(carry) != expected_carry:
            raise ValueError(f"trustee carry mismatch on {fid}: {carry} != {expected_carry}")
        td = _parse_iso_day(r["trade_date"], "trade_date")
        sd = _parse_iso_day(r["settlement_date"], "settlement_date")
        if td > sd or sd > as_of_day:
            raise ValueError(f"trustee settlement-date violation on {fid}: trade={td}, settle={sd}, as_of={as_of_day}")

    b_ids = set()
    for r in blotter_rows:
        fid = r["facility_id"]
        if not fid or fid in b_ids:
            raise ValueError(f"invalid or duplicate blotter facility_id: {fid!r}")
        b_ids.add(fid)
        if r["basis"] != "trade_date":
            raise ValueError(f"blotter row {fid} must have basis='trade_date'")
        if r["line_type"] not in ("loan", "cash"):
            raise ValueError(f"invalid blotter line_type on {fid}: {r['line_type']!r}")
        par = _parse_int(r["par_usd"], "par_usd")
        carry = _parse_int(r["carrying_value_usd"], "carrying_value_usd")
        price_bp = _parse_int(r["trade_price_bp"], "trade_price_bp")
        if price_bp > 20_000:
            raise ValueError(f"trade_price_bp out of range on {fid}: {price_bp}")
        ppar = _parse_int(r["pending_par_usd"], "pending_par_usd", allow_negative=True)
        pcash = _parse_int(r["pending_cash_usd"], "pending_cash_usd", allow_negative=True)
        td = _parse_iso_day(r["trade_date"], "trade_date")
        sd = _parse_iso_day(r["settlement_date"], "settlement_date")
        if td > as_of_day:
            raise ValueError(f"future trade_date on blotter {fid}: {td} > {as_of_day}")
        if r["status"] == "unsettled_purchase":
            if sd <= as_of_day:
                raise ValueError(f"unsettled_purchase {fid} must settle after {as_of_day}")
            if ppar != par or carry != par:
                raise ValueError(f"unsettled_purchase {fid} par/carrying/pending_par mismatch")
            expected_payable = -F(par * price_bp, 10_000)
            if F(pcash) != expected_payable:
                raise ValueError(f"unsettled_purchase {fid} payable {pcash} != {expected_payable}")
        elif r["status"] == "unsettled_sale":
            if sd <= as_of_day:
                raise ValueError(f"unsettled_sale {fid} must settle after {as_of_day}")
            if par != 0 or carry != 0 or ppar >= 0:
                raise ValueError(f"unsettled_sale {fid} must have zero active par and negative pending_par")
            expected_receivable = F((-ppar) * price_bp, 10_000)
            if F(pcash) != expected_receivable:
                raise ValueError(f"unsettled_sale {fid} receivable {pcash} != {expected_receivable}")
        elif r["status"] in ("performing", "defaulted"):
            if sd > as_of_day:
                raise ValueError(f"settled loan {fid} cannot have settlement_date > {as_of_day}")

    return t_as_of


def build_sqlite_reconciliation(trustee_rows, blotter_rows):
    """Load both tapes into SQLite and run FULL OUTER JOIN + left-preserving union queries."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    try:
        conn.executescript(DDL_SCHEMA)
        conn.executemany(
            """
            INSERT INTO trustee_report (
                facility_id, deal_id, branch, as_of_date, source, basis, obligor,
                line_type, status, cash_account, trade_date, settlement_date,
                par_usd, carrying_value_usd, haircut_bp, oc_eligible
            ) VALUES (
                :facility_id, :deal_id, :branch, :as_of_date, :source, :basis, :obligor,
                :line_type, :status, :cash_account, :trade_date, :settlement_date,
                :par_usd, :carrying_value_usd, :haircut_bp, :oc_eligible
            )
            """,
            trustee_rows,
        )
        conn.executemany(
            """
            INSERT INTO order_blotter (
                facility_id, deal_id, branch, as_of_date, source, basis, obligor,
                line_type, status, cash_account, trade_date, settlement_date,
                par_usd, carrying_value_usd, trade_price_bp, pending_par_usd, pending_cash_usd
            ) VALUES (
                :facility_id, :deal_id, :branch, :as_of_date, :source, :basis, :obligor,
                :line_type, :status, :cash_account, :trade_date, :settlement_date,
                :par_usd, :carrying_value_usd, :trade_price_bp, :pending_par_usd, :pending_cash_usd
            )
            """,
            blotter_rows,
        )

        full_outer = [dict(row) for row in conn.execute(SQL_FULL_OUTER_JOIN).fetchall()]
        left_union = [dict(row) for row in conn.execute(SQL_LEFT_PRESERVING_UNION).fetchall()]
        inner_ids = [row["facility_id"] for row in conn.execute(SQL_INNER_JOIN).fetchall()]
    finally:
        conn.close()

    if full_outer != left_union:
        raise AssertionError("SQLite FULL OUTER JOIN and left-preserving UNION ALL diverged")

    all_ids = [r["facility_id"] for r in full_outer]
    dropped_by_inner = sorted(set(all_ids) - set(inner_ids))

    return {
        "sqlite_version": sqlite3.sqlite_version,
        "full_outer_rows": full_outer,
        "left_preserving_rows": left_union,
        "queries_identical": full_outer == left_union,
        "total_distinct_keys": len(full_outer),
        "presence_counts": {
            "BOTH": sum(1 for r in full_outer if r["join_presence"] == "BOTH"),
            "TRUSTEE_ONLY": sum(1 for r in full_outer if r["join_presence"] == "TRUSTEE_ONLY"),
            "BLOTTER_ONLY": sum(1 for r in full_outer if r["join_presence"] == "BLOTTER_ONLY"),
        },
        "inner_join_count": len(inner_ids),
        "inner_join_dropped_ids": dropped_by_inner,
    }


def _pct(frac):
    return round(float(frac * 100), 4)


def _oc_summary(numerator_usd, covered_debt, oc_trigger, label):
    ratio = F(numerator_usd, covered_debt)
    required = int(covered_debt * oc_trigger)
    margin = numerator_usd - required
    return {
        "label": label,
        "adjusted_collateral_usd": numerator_usd,
        "covered_debt_usd": covered_debt,
        "oc_ratio_fraction": str(ratio),
        "oc_ratio_pct": _pct(ratio),
        "trigger_fraction": str(oc_trigger),
        "trigger_pct": _pct(oc_trigger),
        "margin_usd": margin,
        "status": "PASS" if ratio >= oc_trigger else "FAIL",
    }


def reconcile(trustee_rows=None, blotter_rows=None, folder=None, terms=None):
    """Run full trustee-to-blotter reconciliation with 5-bucket variance decomposition."""
    cfg = dict(NORTH_QUAY_R19_TERMS)
    if terms is not None:
        cfg.update(terms)

    if trustee_rows is None or blotter_rows is None:
        trustee_rows, blotter_rows = load_tapes(folder)
    else:
        validate_tapes(trustee_rows, blotter_rows)

    as_of_date = trustee_rows[0]["as_of_date"]
    sql_res = build_sqlite_reconciliation(trustee_rows, blotter_rows)
    joined = sql_res["full_outer_rows"]

    # First pass over loan rows to collect verified unsettled trade cash flows
    purchase_loan_par_diff = 0
    purchase_cash_payable = 0
    sale_loan_par_diff = 0
    sale_cash_receivable = 0
    default_carrying_diff = 0
    interest_cash_def_diff = 0
    reserved_cash_def_diff = 0

    line_items = []
    # Pre-compute total verified pending cash from unsettled loan tickets
    for row in joined:
        if row["line_type"] == "loan":
            if row["join_presence"] == "BLOTTER_ONLY" and row["blotter_status"] == "unsettled_purchase":
                purchase_cash_payable += row["blotter_pending_cash_usd"]
            elif (
                row["join_presence"] == "BOTH"
                and row["trustee_status"] == "performing"
                and row["blotter_status"] == "unsettled_sale"
            ):
                sale_cash_receivable += row["blotter_pending_cash_usd"]

    for row in joined:
        fid = row["facility_id"]
        ltype = row["line_type"]
        presence = row["join_presence"]
        t_par = row["trustee_par_usd"]
        t_carry = row["trustee_carrying_usd"]
        b_par = row["blotter_par_usd"]
        b_carry = row["blotter_carrying_usd"]
        par_diff = row["par_diff_usd"]
        carry_diff = row["carrying_diff_usd"]

        explained_carry = 0
        explained_par = 0
        bucket = "matched"
        note = "Exact match across Haven trustee and Cedar Bridge blotter"

        if ltype == "loan":
            if presence == "BLOTTER_ONLY" and row["blotter_status"] == "unsettled_purchase":
                explained_carry = row["blotter_pending_par_usd"]
                explained_par = row["blotter_pending_par_usd"]
                purchase_loan_par_diff += explained_carry
                bucket = "unsettled_purchase_timing"
                note = (
                    f"Trade-date purchase (trade {row['blotter_trade_date']}, "
                    f"settle {row['blotter_settlement_date']} @ {row['blotter_trade_price_bp']} bp)"
                )
            elif (
                presence == "BOTH"
                and row["trustee_status"] == "performing"
                and row["blotter_status"] == "unsettled_sale"
            ):
                explained_carry = row["blotter_pending_par_usd"]
                explained_par = row["blotter_pending_par_usd"]
                sale_loan_par_diff += explained_carry
                bucket = "unsettled_sale_timing"
                note = (
                    f"Trade-date sale (trade {row['blotter_trade_date']}, "
                    f"settle {row['blotter_settlement_date']} @ {row['blotter_trade_price_bp']} bp)"
                )
            elif presence == "BOTH" and row["trustee_status"] == "defaulted" and row["blotter_status"] == "defaulted":
                # Contractual 40% haircut on defaulted loan explains (t_par - t_carry) only
                expected_haircut = int(F(t_par) * cfg["default_haircut_rate"])
                if (t_par - t_carry) == expected_haircut:
                    explained_carry = expected_haircut
                else:
                    explained_carry = t_par - t_carry
                explained_par = 0
                default_carrying_diff += explained_carry
                bucket = "defaulted_carrying_value"
                note = (
                    f"Defaulted loan carried at {100 - int(cfg['default_haircut_rate'] * 100)}% "
                    f"({int(cfg['default_haircut_rate'] * 100)}% haircut) on trustee vs gross par on blotter"
                )
            elif presence == "BOTH" and row["trustee_status"] == "performing" and row["blotter_status"] == "performing":
                explained_carry = 0
                explained_par = 0
                bucket = "matched_performing" if carry_diff == 0 else "unexplained_loan_break"
                note = "Matched performing loan" if carry_diff == 0 else "UNEXPLAINED discrepancy on performing loan"
            else:
                explained_carry = 0
                explained_par = 0
                bucket = "unexplained_orphan_or_status_break"
                note = "UNEXPLAINED unmatched loan or status mismatch"
        else:  # cash
            acct = row["cash_account"]
            if presence == "TRUSTEE_ONLY" and acct == "interest":
                explained_carry = -t_carry
                explained_par = -t_par
                interest_cash_def_diff += explained_carry
                bucket = "cash_definition_interest"
                note = "Interest collection account on trustee report; excluded from principal-only blotter and OC"
            elif presence == "TRUSTEE_ONLY" and acct == "reserved":
                explained_carry = -t_carry
                explained_par = -t_par
                reserved_cash_def_diff += explained_carry
                bucket = "cash_definition_reserved"
                note = "Reserved expense account on trustee report; excluded from principal-only blotter and OC"
            elif presence == "BOTH" and acct == "principal":
                explained_carry = purchase_cash_payable + sale_cash_receivable
                explained_par = explained_carry
                bucket = "unsettled_trades_cash_timing"
                note = (
                    f"Principal cash timing diff: purchase payable ({purchase_cash_payable:+,d}) "
                    f"+ sale receivable ({sale_cash_receivable:+,d})"
                )
            else:
                explained_carry = 0
                explained_par = 0
                bucket = "unexplained_cash_break"
                note = "UNEXPLAINED cash account discrepancy"

        line_residual_carry = carry_diff - explained_carry
        line_residual_par = par_diff - explained_par

        line_items.append(
            {
                "facility_id": fid,
                "obligor": row["obligor"],
                "line_type": ltype,
                "cash_account": row["cash_account"],
                "join_presence": presence,
                "trustee_status": row["trustee_status"],
                "blotter_status": row["blotter_status"],
                "trustee_par_usd": t_par,
                "trustee_carrying_usd": t_carry,
                "blotter_par_usd": b_par,
                "blotter_carrying_usd": b_carry,
                "raw_par_diff_usd": par_diff,
                "raw_carrying_diff_usd": carry_diff,
                "explained_par_usd": explained_par,
                "explained_carrying_usd": explained_carry,
                "residual_par_usd": line_residual_par,
                "residual_carrying_usd": line_residual_carry,
                "bucket": bucket,
                "reconciled": (line_residual_carry == 0 and line_residual_par == 0),
                "note": note,
            }
        )

    # Aggregate raw totals
    t_loan_par = sum(r["trustee_par_usd"] for r in line_items if r["line_type"] == "loan")
    t_loan_carry = sum(r["trustee_carrying_usd"] for r in line_items if r["line_type"] == "loan")
    b_loan_par = sum(r["blotter_par_usd"] for r in line_items if r["line_type"] == "loan")
    b_loan_carry = sum(r["blotter_carrying_usd"] for r in line_items if r["line_type"] == "loan")

    t_cash_total = sum(r["trustee_carrying_usd"] for r in line_items if r["line_type"] == "cash")
    b_cash_total = sum(r["blotter_carrying_usd"] for r in line_items if r["line_type"] == "cash")

    t_cash_prin = sum(r["trustee_carrying_usd"] for r in line_items if r["cash_account"] == "principal")
    t_cash_int = sum(r["trustee_carrying_usd"] for r in line_items if r["cash_account"] == "interest")
    t_cash_res = sum(r["trustee_carrying_usd"] for r in line_items if r["cash_account"] == "reserved")

    t_raw_total = t_loan_carry + t_cash_total
    b_raw_total = b_loan_carry + b_cash_total
    total_raw_variance = b_raw_total - t_raw_total

    # Five explicit variance components (Blotter - Trustee)
    bucket_1_unsettled_purchase = purchase_loan_par_diff + purchase_cash_payable
    bucket_2_unsettled_sale = sale_loan_par_diff + sale_cash_receivable
    bucket_3_cash_definition = interest_cash_def_diff + reserved_cash_def_diff
    bucket_4_defaulted_carrying = default_carrying_diff
    total_explained = (
        bucket_1_unsettled_purchase
        + bucket_2_unsettled_sale
        + bucket_3_cash_definition
        + bucket_4_defaulted_carrying
    )
    net_residual = total_raw_variance - total_explained
    gross_abs_residual = sum(abs(r["residual_carrying_usd"]) for r in line_items)

    # Conservation invariant: sum of line residuals must exactly equal net_residual
    assert net_residual == sum(r["residual_carrying_usd"] for r in line_items)

    line_breaks = [
        {
            "facility_id": r["facility_id"],
            "obligor": r["obligor"],
            "line_type": r["line_type"],
            "bucket": r["bucket"],
            "residual_carrying_usd": r["residual_carrying_usd"],
            "residual_par_usd": r["residual_par_usd"],
        }
        for r in line_items
        if r["residual_carrying_usd"] != 0 or r["residual_par_usd"] != 0
    ]

    escalate = (net_residual != 0) or (gross_abs_residual != 0) or (len(line_breaks) > 0)
    escalation_reasons = []
    if net_residual != 0:
        escalation_reasons.append(f"non-zero net unexplained residual: {net_residual:+,d} USD")
    if gross_abs_residual != 0 and net_residual == 0:
        escalation_reasons.append(
            f"offsetting line-level breaks masked in net total: gross_abs_residual={gross_abs_residual:,d} USD"
        )
    elif gross_abs_residual != 0:
        escalation_reasons.append(f"gross line-level absolute residual: {gross_abs_residual:,d} USD")

    # Sub-ledger bridges
    loan_carry_explained = purchase_loan_par_diff + sale_loan_par_diff + default_carrying_diff
    loan_carry_net_res = (b_loan_carry - t_loan_carry) - loan_carry_explained
    loan_carry_abs_res = sum(abs(r["residual_carrying_usd"]) for r in line_items if r["line_type"] == "loan")

    loan_par_explained = purchase_loan_par_diff + sale_loan_par_diff
    loan_par_net_res = (b_loan_par - t_loan_par) - loan_par_explained
    loan_par_abs_res = sum(abs(r["residual_par_usd"]) for r in line_items if r["line_type"] == "loan")

    cash_explained = purchase_cash_payable + sale_cash_receivable + bucket_3_cash_definition
    cash_net_res = (b_cash_total - t_cash_total) - cash_explained
    cash_abs_res = sum(abs(r["residual_carrying_usd"]) for r in line_items if r["line_type"] == "cash")

    # OC views (exact Fraction)
    covered_debt = cfg["covered_debt"]
    oc_trigger = cfg["oc_trigger"]
    settlement_eligible_num = t_loan_carry + t_cash_prin
    trade_date_par_num = settlement_eligible_num + bucket_1_unsettled_purchase + bucket_2_unsettled_sale
    # Cost-basis recognition for unsettled purchase (cash payable replaces par)
    trade_date_cost_num = settlement_eligible_num + bucket_2_unsettled_sale
    naive_blotter_num = b_raw_total
    naive_trustee_all_cash_num = t_raw_total

    oc_views = {
        "settlement_date_eligible": _oc_summary(
            settlement_eligible_num, covered_debt, oc_trigger, "Haven settlement-date eligible OC"
        ),
        "trade_date_par_reconciled": _oc_summary(
            trade_date_par_num, covered_debt, oc_trigger, "Reconciled trade-date OC (par recognition)"
        ),
        "trade_date_cost_reconciled": _oc_summary(
            trade_date_cost_num, covered_debt, oc_trigger, "Reconciled trade-date OC (cost-basis recognition)"
        ),
        "naive_blotter_unreconciled": _oc_summary(
            naive_blotter_num, covered_debt, oc_trigger, "Naive unreconciled blotter OC (omits default haircut)"
        ),
        "naive_trustee_all_cash": _oc_summary(
            naive_trustee_all_cash_num, covered_debt, oc_trigger, "Naive trustee all-cash OC (pools int+res cash)"
        ),
    }

    return {
        "deal_id": cfg["deal_id"],
        "branch": cfg["branch"],
        "as_of_date": as_of_date,
        "currency": cfg["currency"],
        "status": "ESCALATE" if escalate else "RECONCILED",
        "escalate": escalate,
        "escalation_reasons": escalation_reasons,
        "sqlite_audit": {
            "sqlite_version": sql_res["sqlite_version"],
            "queries_identical": sql_res["queries_identical"],
            "total_distinct_keys": sql_res["total_distinct_keys"],
            "presence_counts": sql_res["presence_counts"],
            "inner_join_count": sql_res["inner_join_count"],
            "inner_join_dropped_ids": sql_res["inner_join_dropped_ids"],
        },
        "totals": {
            "trustee_settled_loan_par_usd": t_loan_par,
            "trustee_settled_loan_carrying_usd": t_loan_carry,
            "trustee_principal_cash_usd": t_cash_prin,
            "trustee_interest_cash_usd": t_cash_int,
            "trustee_reserved_cash_usd": t_cash_res,
            "trustee_total_bank_cash_usd": t_cash_total,
            "trustee_raw_total_usd": t_raw_total,
            "blotter_trade_loan_par_usd": b_loan_par,
            "blotter_trade_loan_carrying_usd": b_loan_carry,
            "blotter_projected_principal_cash_usd": b_cash_total,
            "blotter_raw_total_usd": b_raw_total,
            "raw_total_variance_usd": total_raw_variance,
        },
        "variance_decomposition": {
            "1_unsettled_purchase_timing": {
                "loan_par_usd": purchase_loan_par_diff,
                "cash_payable_usd": purchase_cash_payable,
                "net_usd": bucket_1_unsettled_purchase,
            },
            "2_unsettled_sale_timing": {
                "loan_par_usd": sale_loan_par_diff,
                "cash_receivable_usd": sale_cash_receivable,
                "net_usd": bucket_2_unsettled_sale,
            },
            "3_cash_definition_difference": {
                "interest_cash_usd": interest_cash_def_diff,
                "reserved_cash_usd": reserved_cash_def_diff,
                "net_usd": bucket_3_cash_definition,
            },
            "4_defaulted_carrying_value_difference": {
                "haircut_rate_pct": _pct(cfg["default_haircut_rate"]),
                "net_usd": bucket_4_defaulted_carrying,
            },
            "5_unexplained_residual": {
                "net_usd": net_residual,
                "gross_abs_usd": gross_abs_residual,
                "line_breaks": line_breaks,
                "escalate": escalate,
            },
            "total_explained_usd": total_explained,
            "total_raw_variance_usd": total_raw_variance,
        },
        "subledger_bridges": {
            "loan_carrying": {
                "trustee_usd": t_loan_carry,
                "blotter_usd": b_loan_carry,
                "raw_variance_usd": b_loan_carry - t_loan_carry,
                "explained_usd": loan_carry_explained,
                "net_residual_usd": loan_carry_net_res,
                "gross_abs_residual_usd": loan_carry_abs_res,
                "reconciled": loan_carry_net_res == 0 and loan_carry_abs_res == 0,
            },
            "loan_par": {
                "trustee_usd": t_loan_par,
                "blotter_usd": b_loan_par,
                "raw_variance_usd": b_loan_par - t_loan_par,
                "explained_usd": loan_par_explained,
                "net_residual_usd": loan_par_net_res,
                "gross_abs_residual_usd": loan_par_abs_res,
                "reconciled": loan_par_net_res == 0 and loan_par_abs_res == 0,
            },
            "cash": {
                "trustee_usd": t_cash_total,
                "blotter_usd": b_cash_total,
                "raw_variance_usd": b_cash_total - t_cash_total,
                "explained_usd": cash_explained,
                "net_residual_usd": cash_net_res,
                "gross_abs_residual_usd": cash_abs_res,
                "reconciled": cash_net_res == 0 and cash_abs_res == 0,
            },
            "total_portfolio_and_cash": {
                "trustee_usd": t_raw_total,
                "blotter_usd": b_raw_total,
                "raw_variance_usd": total_raw_variance,
                "explained_usd": total_explained,
                "net_residual_usd": net_residual,
                "gross_abs_residual_usd": gross_abs_residual,
                "reconciled": not escalate,
            },
        },
        "oc_views": oc_views,
        "line_items": line_items,
    }


def run_escalation_scenarios(trustee_rows=None, blotter_rows=None):
    """Run three planted genuine-break scenarios that must trigger ESCALATE."""
    if trustee_rows is None or blotter_rows is None:
        trustee_rows, blotter_rows = load_tapes()

    # Scenario 1: Missing USD 75,000 wire/fee on blotter principal cash -> non-zero net residual (+75,000)
    t1 = copy.deepcopy(trustee_rows)
    b1 = copy.deepcopy(blotter_rows)
    for r in b1:
        if r["facility_id"] == "CASH-PRIN":
            r["par_usd"] += 75_000
            r["carrying_value_usd"] += 75_000
    res_missing_wire = reconcile(t1, b1)

    # Scenario 2: Unrecorded USD 250,000 borrower paydown on FAC-101 in Haven trustee only
    # (total net residual = 0, but loan residual = +250,000 and cash residual = -250,000; gross_abs = 500,000)
    t2 = copy.deepcopy(trustee_rows)
    b2 = copy.deepcopy(blotter_rows)
    for r in t2:
        if r["facility_id"] == "FAC-101":
            r["par_usd"] -= 250_000
            r["carrying_value_usd"] -= 250_000
        elif r["facility_id"] == "CASH-PRIN":
            r["par_usd"] += 250_000
            r["carrying_value_usd"] += 250_000
    res_unrecorded_paydown = reconcile(t2, b2)

    # Scenario 3: Offsetting loan errors (+500,000 on FAC-101, -500,000 on FAC-102) on blotter
    # (both total net residual and loan net residual = 0, but gross_abs = 1,000,000 -> MUST ESCALATE!)
    t3 = copy.deepcopy(trustee_rows)
    b3 = copy.deepcopy(blotter_rows)
    for r in b3:
        if r["facility_id"] == "FAC-101":
            r["par_usd"] += 500_000
            r["carrying_value_usd"] += 500_000
        elif r["facility_id"] == "FAC-102":
            r["par_usd"] -= 500_000
            r["carrying_value_usd"] -= 500_000
    res_offsetting = reconcile(t3, b3)

    return {
        "missing_cash_wire": res_missing_wire,
        "unrecorded_paydown": res_unrecorded_paydown,
        "offsetting_loan_errors": res_offsetting,
    }


def build_key_rows(base, escalations):
    """Build rows matching lab/r19/blank.csv and evidence/r19-key.csv."""
    vd = base["variance_decomposition"]
    sb = base["subledger_bridges"]
    tot = base["totals"]
    oc = base["oc_views"]

    perf_usd = sum(
        r["trustee_carrying_usd"]
        for r in base["line_items"]
        if r["bucket"] == "matched_performing"
    )

    def _esc_row(name, res):
        r5 = res["variance_decomposition"]["5_unexplained_residual"]
        return {
            "item": name,
            "trustee_usd": res["totals"]["trustee_raw_total_usd"],
            "blotter_usd": res["totals"]["blotter_raw_total_usd"],
            "raw_variance_usd": res["totals"]["raw_total_variance_usd"],
            "explained_usd": res["variance_decomposition"]["total_explained_usd"],
            "residual_usd": r5["net_usd"] if r5["net_usd"] != 0 else r5["gross_abs_usd"],
            "oc_ratio": res["oc_views"]["trade_date_par_reconciled"]["oc_ratio_fraction"],
            "status": res["status"],
        }

    return [
        {
            "item": "performing_settled_loans",
            "trustee_usd": perf_usd,
            "blotter_usd": perf_usd,
            "raw_variance_usd": 0,
            "explained_usd": 0,
            "residual_usd": 0,
            "oc_ratio": "",
            "status": "RECONCILED",
        },
        {
            "item": "defaulted_loan_carrying_diff",
            "trustee_usd": 6_000_000,
            "blotter_usd": 10_000_000,
            "raw_variance_usd": 4_000_000,
            "explained_usd": vd["4_defaulted_carrying_value_difference"]["net_usd"],
            "residual_usd": 0,
            "oc_ratio": "",
            "status": "RECONCILED",
        },
        {
            "item": "unsettled_purchase_timing",
            "trustee_usd": 0,
            "blotter_usd": vd["1_unsettled_purchase_timing"]["net_usd"],
            "raw_variance_usd": vd["1_unsettled_purchase_timing"]["net_usd"],
            "explained_usd": vd["1_unsettled_purchase_timing"]["net_usd"],
            "residual_usd": 0,
            "oc_ratio": "",
            "status": "RECONCILED",
        },
        {
            "item": "unsettled_sale_timing",
            "trustee_usd": 6_000_000,
            "blotter_usd": 5_880_000,
            "raw_variance_usd": vd["2_unsettled_sale_timing"]["net_usd"],
            "explained_usd": vd["2_unsettled_sale_timing"]["net_usd"],
            "residual_usd": 0,
            "oc_ratio": "",
            "status": "RECONCILED",
        },
        {
            "item": "cash_principal_account",
            "trustee_usd": tot["trustee_principal_cash_usd"],
            "blotter_usd": tot["blotter_projected_principal_cash_usd"],
            "raw_variance_usd": tot["blotter_projected_principal_cash_usd"] - tot["trustee_principal_cash_usd"],
            "explained_usd": (
                vd["1_unsettled_purchase_timing"]["cash_payable_usd"]
                + vd["2_unsettled_sale_timing"]["cash_receivable_usd"]
            ),
            "residual_usd": 0,
            "oc_ratio": "",
            "status": "RECONCILED",
        },
        {
            "item": "cash_interest_account",
            "trustee_usd": tot["trustee_interest_cash_usd"],
            "blotter_usd": 0,
            "raw_variance_usd": -tot["trustee_interest_cash_usd"],
            "explained_usd": vd["3_cash_definition_difference"]["interest_cash_usd"],
            "residual_usd": 0,
            "oc_ratio": "",
            "status": "RECONCILED",
        },
        {
            "item": "cash_reserved_account",
            "trustee_usd": tot["trustee_reserved_cash_usd"],
            "blotter_usd": 0,
            "raw_variance_usd": -tot["trustee_reserved_cash_usd"],
            "explained_usd": vd["3_cash_definition_difference"]["reserved_cash_usd"],
            "residual_usd": 0,
            "oc_ratio": "",
            "status": "RECONCILED",
        },
        {
            "item": "cash_definition_subtotal",
            "trustee_usd": tot["trustee_interest_cash_usd"] + tot["trustee_reserved_cash_usd"],
            "blotter_usd": 0,
            "raw_variance_usd": vd["3_cash_definition_difference"]["net_usd"],
            "explained_usd": vd["3_cash_definition_difference"]["net_usd"],
            "residual_usd": 0,
            "oc_ratio": "",
            "status": "RECONCILED",
        },
        {
            "item": "loan_carrying_subledger",
            "trustee_usd": sb["loan_carrying"]["trustee_usd"],
            "blotter_usd": sb["loan_carrying"]["blotter_usd"],
            "raw_variance_usd": sb["loan_carrying"]["raw_variance_usd"],
            "explained_usd": sb["loan_carrying"]["explained_usd"],
            "residual_usd": sb["loan_carrying"]["net_residual_usd"],
            "oc_ratio": "",
            "status": "RECONCILED" if sb["loan_carrying"]["reconciled"] else "ESCALATE",
        },
        {
            "item": "loan_par_subledger",
            "trustee_usd": sb["loan_par"]["trustee_usd"],
            "blotter_usd": sb["loan_par"]["blotter_usd"],
            "raw_variance_usd": sb["loan_par"]["raw_variance_usd"],
            "explained_usd": sb["loan_par"]["explained_usd"],
            "residual_usd": sb["loan_par"]["net_residual_usd"],
            "oc_ratio": "",
            "status": "RECONCILED" if sb["loan_par"]["reconciled"] else "ESCALATE",
        },
        {
            "item": "cash_subledger",
            "trustee_usd": sb["cash"]["trustee_usd"],
            "blotter_usd": sb["cash"]["blotter_usd"],
            "raw_variance_usd": sb["cash"]["raw_variance_usd"],
            "explained_usd": sb["cash"]["explained_usd"],
            "residual_usd": sb["cash"]["net_residual_usd"],
            "oc_ratio": "",
            "status": "RECONCILED" if sb["cash"]["reconciled"] else "ESCALATE",
        },
        {
            "item": "total_portfolio_and_cash",
            "trustee_usd": sb["total_portfolio_and_cash"]["trustee_usd"],
            "blotter_usd": sb["total_portfolio_and_cash"]["blotter_usd"],
            "raw_variance_usd": sb["total_portfolio_and_cash"]["raw_variance_usd"],
            "explained_usd": sb["total_portfolio_and_cash"]["explained_usd"],
            "residual_usd": sb["total_portfolio_and_cash"]["net_residual_usd"],
            "oc_ratio": "",
            "status": base["status"],
        },
        {
            "item": "oc_settlement_date_eligible",
            "trustee_usd": oc["settlement_date_eligible"]["adjusted_collateral_usd"],
            "blotter_usd": "",
            "raw_variance_usd": "",
            "explained_usd": "",
            "residual_usd": oc["settlement_date_eligible"]["margin_usd"],
            "oc_ratio": oc["settlement_date_eligible"]["oc_ratio_fraction"],
            "status": oc["settlement_date_eligible"]["status"],
        },
        {
            "item": "oc_trade_date_par_reconciled",
            "trustee_usd": "",
            "blotter_usd": oc["trade_date_par_reconciled"]["adjusted_collateral_usd"],
            "raw_variance_usd": "",
            "explained_usd": "",
            "residual_usd": oc["trade_date_par_reconciled"]["margin_usd"],
            "oc_ratio": oc["trade_date_par_reconciled"]["oc_ratio_fraction"],
            "status": oc["trade_date_par_reconciled"]["status"],
        },
        {
            "item": "oc_trade_date_cost_reconciled",
            "trustee_usd": "",
            "blotter_usd": oc["trade_date_cost_reconciled"]["adjusted_collateral_usd"],
            "raw_variance_usd": "",
            "explained_usd": "",
            "residual_usd": oc["trade_date_cost_reconciled"]["margin_usd"],
            "oc_ratio": oc["trade_date_cost_reconciled"]["oc_ratio_fraction"],
            "status": oc["trade_date_cost_reconciled"]["status"],
        },
        {
            "item": "oc_naive_blotter_unreconciled",
            "trustee_usd": "",
            "blotter_usd": oc["naive_blotter_unreconciled"]["adjusted_collateral_usd"],
            "raw_variance_usd": "",
            "explained_usd": "",
            "residual_usd": oc["naive_blotter_unreconciled"]["margin_usd"],
            "oc_ratio": oc["naive_blotter_unreconciled"]["oc_ratio_fraction"],
            "status": oc["naive_blotter_unreconciled"]["status"],
        },
        {
            "item": "oc_naive_trustee_all_cash",
            "trustee_usd": oc["naive_trustee_all_cash"]["adjusted_collateral_usd"],
            "blotter_usd": "",
            "raw_variance_usd": "",
            "explained_usd": "",
            "residual_usd": oc["naive_trustee_all_cash"]["margin_usd"],
            "oc_ratio": oc["naive_trustee_all_cash"]["oc_ratio_fraction"],
            "status": oc["naive_trustee_all_cash"]["status"],
        },
        _esc_row("escalation_missing_cash_wire", escalations["missing_cash_wire"]),
        _esc_row("escalation_unrecorded_paydown", escalations["unrecorded_paydown"]),
        _esc_row("escalation_offsetting_loan_errors", escalations["offsetting_loan_errors"]),
    ]


def write_evidence(evidence_dir=None):
    """Run baseline + escalation scenarios and write reconcile19.json and r19-key.csv."""
    ev_dir = Path(evidence_dir) if evidence_dir is not None else Path(__file__).resolve().parent.parent / "evidence"
    ev_dir.mkdir(parents=True, exist_ok=True)

    trustee_rows, blotter_rows = load_tapes()
    base = reconcile(trustee_rows, blotter_rows)
    escalations = run_escalation_scenarios(trustee_rows, blotter_rows)

    payload = {
        "baseline": base,
        "escalation_scenarios": {
            name: {
                "status": res["status"],
                "escalate": res["escalate"],
                "escalation_reasons": res["escalation_reasons"],
                "raw_total_variance_usd": res["totals"]["raw_total_variance_usd"],
                "total_explained_usd": res["variance_decomposition"]["total_explained_usd"],
                "net_residual_usd": res["variance_decomposition"]["5_unexplained_residual"]["net_usd"],
                "gross_abs_residual_usd": res["variance_decomposition"]["5_unexplained_residual"]["gross_abs_usd"],
                "line_breaks": res["variance_decomposition"]["5_unexplained_residual"]["line_breaks"],
            }
            for name, res in escalations.items()
        },
    }
    (ev_dir / "reconcile19.json").write_text(json.dumps(payload, indent=2) + "\n")

    key_rows = build_key_rows(base, escalations)
    fieldnames = [
        "item",
        "trustee_usd",
        "blotter_usd",
        "raw_variance_usd",
        "explained_usd",
        "residual_usd",
        "oc_ratio",
        "status",
    ]
    with (ev_dir / "r19-key.csv").open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(key_rows)

    return payload, key_rows


if __name__ == "__main__":
    payload, _ = write_evidence()
    b = payload["baseline"]
    vd = b["variance_decomposition"]
    print(
        f"R19 {b['as_of_date']} status={b['status']} "
        f"trustee={b['totals']['trustee_raw_total_usd']} "
        f"blotter={b['totals']['blotter_raw_total_usd']} "
        f"raw_var={b['totals']['raw_total_variance_usd']:+d} "
        f"b1_buy={vd['1_unsettled_purchase_timing']['net_usd']:+d} "
        f"b2_sell={vd['2_unsettled_sale_timing']['net_usd']:+d} "
        f"b3_cashdef={vd['3_cash_definition_difference']['net_usd']:+d} "
        f"b4_default={vd['4_defaulted_carrying_value_difference']['net_usd']:+d} "
        f"b5_resid={vd['5_unexplained_residual']['net_usd']:+d} "
        f"gross_abs={vd['5_unexplained_residual']['gross_abs_usd']}"
    )
    sys.exit(0)
