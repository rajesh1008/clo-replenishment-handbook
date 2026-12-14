"""Chapter 14 · Planted interim-amortisation double-counting defect and guided repair.

Demonstrates how counting both original 10,000,000 pending face AND a 1,000,000
amortisation cash receivable creates a false 101,500,000 collateral balance,
then reconciles settled vs pending entitlement in Python and SQLite.
"""
import sqlite3
from fractions import Fraction as F
from parbuild14 import load, validate, oc_metrics, pct_str, SQL_SCHEMA, SQL_RECONCILE

BROKEN_SQL_DOUBLE_COUNT = """
WITH settled AS (
    SELECT
        COALESCE(SUM(CASE WHEN kind = 'loan' THEN par_amount ELSE 0 END), 0) AS settled_loans_par,
        COALESCE(SUM(CASE WHEN kind = 'principal_cash' THEN par_amount ELSE 0 END), 0) AS cleared_principal_cash
    FROM settled_positions
    WHERE as_of_date = :as_of
),
open_trades AS (
    SELECT
        t.contract_face AS unreduced_face,
        (t.contract_face * t.price_bp) / 10000 AS unreduced_payable,
        COALESCE((
            SELECT SUM(e.amort_amount)
            FROM interim_events e
            WHERE e.trade_id = t.trade_id AND e.ex_date <= :as_of
        ), 0) AS erroneous_cash_receivable
    FROM pending_trades t
    WHERE t.trade_date <= :as_of AND :as_of < t.settle_date
)
SELECT
    :as_of AS as_of_date,
    s.settled_loans_par,
    s.cleared_principal_cash,
    COALESCE(SUM(o.unreduced_face), 0) AS booked_pending_face,
    COALESCE(SUM(o.unreduced_payable), 0) AS booked_payable,
    COALESCE(SUM(o.erroneous_cash_receivable), 0) AS erroneous_cash_receivable,
    s.settled_loans_par
      + COALESCE(SUM(o.unreduced_face), 0)
      + (s.cleared_principal_cash - COALESCE(SUM(o.unreduced_payable), 0))
      + COALESCE(SUM(o.erroneous_cash_receivable), 0) AS false_d14_par_collateral
FROM settled s
LEFT JOIN open_trades o ON 1 = 1;
"""


def broken_double_count(data):
    """Planted defect: keeps full 10m face (9.5m payable) AND books 1m borrower paydown as cash receivable."""
    by_id, events = validate(*data)
    existing = by_id['EXISTING']['face']
    open_cash = by_id['CASH']['face']
    covered = by_id['CLASS_A']['face'] + by_id['CLASS_B']['face']
    price_bp = by_id['LINDEN']['clean_price_bp']
    orig_face = events[0]['amount']
    amort = events[1]['amount']
    orig_payable = orig_face * price_bp // 10000
    net_cash_unadjusted = open_cash - orig_payable
    false_collateral = existing + orig_face + net_cash_unadjusted + amort
    return {
        'mode': 'BROKEN_DOUBLE_COUNT',
        'as_of_date': events[1]['date_str'],
        'existing_loans_par': existing,
        'booked_pending_face': orig_face,
        'booked_payable': orig_payable,
        'net_cash_after_orig_payable': net_cash_unadjusted,
        'erroneous_amort_receivable': amort,
        'false_collateral': false_collateral,
        'false_oc': oc_metrics(false_collateral, covered),
    }


def broken_variants(data):
    """Additional common reconciliation faults for diagnostic comparison."""
    by_id, events = validate(*data)
    existing = by_id['EXISTING']['face']
    open_cash = by_id['CASH']['face']
    price_bp = by_id['LINDEN']['clean_price_bp']
    orig_face = events[0]['amount']
    amort = events[1]['amount']
    orig_payable = orig_face * price_bp // 10000
    return {
        'unnetted_cash_plus_face': existing + orig_face + open_cash,
        'reduced_face_unreduced_payable': existing + (orig_face - amort) + (open_cash - orig_payable),
    }


def guided_repair(data):
    """Guided repair: enforces single-claim entitlement under LSTA/D14 par-reduction convention."""
    by_id, events = validate(*data)
    existing = by_id['EXISTING']['face']
    open_cash = by_id['CASH']['face']
    covered = by_id['CLASS_A']['face'] + by_id['CLASS_B']['face']
    price_bp = by_id['LINDEN']['clean_price_bp']
    orig_face = events[0]['amount']
    amort = events[1]['amount']
    deliv_face = events[2]['amount']

    if orig_face - amort != deliv_face:
        raise ValueError('entitlement mismatch: deliverable face must equal original face minus amortisation')

    # Under par_reduction, seller retains borrower amortisation -> buyer receivable = 0
    seller_retained = amort
    buyer_receivable = 0
    repaired_payable = deliv_face * price_bp // 10000
    net_cash = open_cash - repaired_payable
    repaired_par = existing + deliv_face + net_cash
    repaired_cost = existing + repaired_payable + net_cash

    defect = broken_double_count(data)
    overstatement = defect['false_collateral'] - repaired_par

    # Verify same defect vs repair directly in SQLite
    conn = sqlite3.connect(':memory:')
    conn.row_factory = sqlite3.Row
    try:
        conn.executescript(SQL_SCHEMA)
        conn.executemany(
            'INSERT INTO settled_positions VALUES (?, ?, ?, ?, ?)',
            [
                (events[1]['date_str'], 'EXISTING', 'loan', existing, existing),
                (events[1]['date_str'], 'CASH', 'principal_cash', open_cash, open_cash),
            ],
        )
        conn.execute(
            'INSERT INTO pending_trades VALUES (?, ?, ?, ?, ?, ?, ?)',
            ('T-LINDEN-A', 'LINDEN', events[0]['date_str'], events[2]['date_str'], orig_face, price_bp, 'par_reduction'),
        )
        conn.execute(
            'INSERT INTO interim_events VALUES (?, ?, ?, ?)',
            (events[1]['event_id'], 'T-LINDEN-A', events[1]['date_str'], amort),
        )
        sql_broken = dict(conn.execute(BROKEN_SQL_DOUBLE_COUNT, {'as_of': events[1]['date_str']}).fetchone())
        sql_fixed = dict(conn.execute(SQL_RECONCILE, {'as_of': events[1]['date_str']}).fetchone())
    finally:
        conn.close()

    assert sql_broken['false_d14_par_collateral'] == defect['false_collateral'] == 101_500_000
    assert sql_fixed['d14_par_collateral'] == repaired_par == 100_450_000
    assert sql_fixed['d14_cost_collateral'] == repaired_cost == 100_000_000

    return {
        'mode': 'REPAIRED_SINGLE_ENTITLEMENT',
        'as_of_date': events[1]['date_str'],
        'convention': 'par_reduction',
        'seller_retained_amort': seller_retained,
        'buyer_cash_receivable': buyer_receivable,
        'deliverable_face': deliv_face,
        'repaired_payable': repaired_payable,
        'net_principal_cash': net_cash,
        'repaired_d14_par': repaired_par,
        'repaired_d14_par_oc': oc_metrics(repaired_par, covered),
        'repaired_d14_cost': repaired_cost,
        'repaired_d14_cost_oc': oc_metrics(repaired_cost, covered),
        'overstatement_removed': overstatement,
        'sql_broken_collateral': sql_broken['false_d14_par_collateral'],
        'sql_repaired_collateral': sql_fixed['d14_par_collateral'],
        'sql_repaired_cost': sql_fixed['d14_cost_collateral'],
    }


def run():
    data = load()
    b = broken_double_count(data)
    v = broken_variants(data)
    r = guided_repair(data)
    print(
        'DEFECT_DOUBLE_COUNT',
        b['as_of_date'],
        'booked_face', b['booked_pending_face'],
        'erroneous_receivable', b['erroneous_amort_receivable'],
        'false_collateral', b['false_collateral'],
        'false_oc', b['false_oc']['ratio'], b['false_oc']['ratio_pct'],
    )
    print(
        'OTHER_FAULTS',
        'unnetted_cash_plus_face', v['unnetted_cash_plus_face'],
        'reduced_face_unreduced_payable', v['reduced_face_unreduced_payable'],
    )
    print(
        'REPAIRED',
        r['as_of_date'],
        'deliverable_face', r['deliverable_face'],
        'payable', r['repaired_payable'],
        'net_cash', r['net_principal_cash'],
        'd14_par', r['repaired_d14_par'],
        'oc', r['repaired_d14_par_oc']['ratio'], r['repaired_d14_par_oc']['ratio_pct'],
        'd14_cost', r['repaired_d14_cost'],
        'overstatement_removed', r['overstatement_removed'],
    )
    print(
        'SQL_VERIFY',
        'broken', r['sql_broken_collateral'],
        'repaired', r['sql_repaired_collateral'],
        'cost', r['sql_repaired_cost'],
    )


if __name__ == '__main__':
    run()
