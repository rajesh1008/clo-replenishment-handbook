"""Chapter 14 · Branch D14 (noon UTC 5 April 2027). Whole USD integers and exact Fractions."""
import csv
import json
import sqlite3
from datetime import date
from fractions import Fraction as F
from pathlib import Path

BASE_DATE = date(2027, 4, 5)
OC_TRIGGER_BP = 11000
REQUIRED_IDS = {'EXISTING', 'CASH', 'LINDEN', 'CLASS_A', 'CLASS_B', 'EQUITY'}

SQL_SCHEMA = """
CREATE TABLE settled_positions (
    as_of_date TEXT NOT NULL,
    asset_id   TEXT NOT NULL,
    kind       TEXT NOT NULL CHECK (kind IN ('loan', 'principal_cash')),
    par_amount INTEGER NOT NULL CHECK (par_amount >= 0),
    cost_basis INTEGER NOT NULL CHECK (cost_basis >= 0),
    PRIMARY KEY (as_of_date, asset_id)
);

CREATE TABLE pending_trades (
    trade_id      TEXT PRIMARY KEY,
    asset_id      TEXT NOT NULL,
    trade_date    TEXT NOT NULL,
    settle_date   TEXT NOT NULL,
    contract_face INTEGER NOT NULL CHECK (contract_face > 0),
    price_bp      INTEGER NOT NULL CHECK (price_bp > 0),
    convention    TEXT NOT NULL CHECK (convention IN ('par_reduction', 'buyer_credit'))
);

CREATE TABLE interim_events (
    event_id     TEXT PRIMARY KEY,
    trade_id     TEXT NOT NULL REFERENCES pending_trades(trade_id),
    ex_date      TEXT NOT NULL,
    amort_amount INTEGER NOT NULL CHECK (amort_amount >= 0)
);
"""

SQL_RECONCILE = """
WITH settled AS (
    SELECT
        COALESCE(SUM(CASE WHEN kind = 'loan' THEN par_amount ELSE 0 END), 0) AS settled_loans_par,
        COALESCE(SUM(CASE WHEN kind = 'loan' THEN cost_basis ELSE 0 END), 0) AS settled_loans_cost,
        COALESCE(SUM(CASE WHEN kind = 'principal_cash' THEN par_amount ELSE 0 END), 0) AS cleared_principal_cash
    FROM settled_positions
    WHERE as_of_date = :as_of
),
open_trades AS (
    SELECT
        t.trade_id,
        t.contract_face,
        t.price_bp,
        t.convention,
        COALESCE((
            SELECT SUM(e.amort_amount)
            FROM interim_events e
            WHERE e.trade_id = t.trade_id AND e.ex_date <= :as_of
        ), 0) AS cum_amort
    FROM pending_trades t
    WHERE t.trade_date <= :as_of AND :as_of < t.settle_date
),
pending_agg AS (
    SELECT
        COALESCE(SUM(contract_face - cum_amort), 0) AS pending_face,
        COALESCE(SUM(
            CASE
                WHEN convention = 'par_reduction'
                    THEN ((contract_face - cum_amort) * price_bp) / 10000
                ELSE ((contract_face * price_bp) / 10000) - cum_amort
            END
        ), 0) AS pending_payable,
        COALESCE(SUM(((contract_face - cum_amort) * price_bp) / 10000), 0) AS pending_cost_basis
    FROM open_trades
)
SELECT
    :as_of AS as_of_date,
    s.settled_loans_par,
    s.settled_loans_cost,
    s.cleared_principal_cash,
    p.pending_face,
    p.pending_payable,
    s.cleared_principal_cash - p.pending_payable AS net_principal_cash,
    s.settled_loans_par + p.pending_face AS total_committed_loans_par,
    s.settled_loans_par + p.pending_face + (s.cleared_principal_cash - p.pending_payable) AS d14_par_collateral,
    s.settled_loans_cost + p.pending_cost_basis + (s.cleared_principal_cash - p.pending_payable) AS d14_cost_collateral
FROM settled s
CROSS JOIN pending_agg p;
"""


def whole_int(value, label='value'):
    if isinstance(value, bool):
        raise ValueError(f'boolean not allowed for {label}')
    if isinstance(value, int):
        if value < 0:
            raise ValueError(f'negative integer for {label}')
        return value
    if not isinstance(value, str) or not value.isascii() or not value.isdigit():
        raise ValueError(f'whole nonnegative integer required for {label}: {value!r}')
    return int(value)


def pct_str(ratio, places=2):
    """Exact rounded percentage string from a Fraction without binary float surprises."""
    scale = 10 ** (places + 2)
    # Round half-to-even via Fraction scaling
    scaled = ratio * scale
    whole = scaled.numerator // scaled.denominator
    rem = scaled.numerator % scaled.denominator
    twice_rem = 2 * rem
    if twice_rem > scaled.denominator or (twice_rem == scaled.denominator and whole % 2 == 1):
        whole += 1
    int_part, frac_part = divmod(whole, 10 ** places)
    return f'{int_part}.{frac_part:0{places}d}%'


def money_str(amount):
    """Format Fraction or int to 2 decimal places exact."""
    val = F(amount)
    sign = '-' if val < 0 else ''
    val = abs(val)
    cents = val * 100
    whole = cents.numerator // cents.denominator
    rem = cents.numerator % cents.denominator
    if 2 * rem > cents.denominator or (2 * rem == cents.denominator and whole % 2 == 1):
        whole += 1
    dollars, c = divmod(whole, 100)
    return f'{sign}{dollars}.{c:02d}'


def load(root=None):
    base = Path(__file__).parent / 'd14' if root is None else Path(root)
    with (base / 'offers.csv').open(newline='') as f:
        offers = list(csv.DictReader(f))
    with (base / 'schedule.csv').open(newline='') as f:
        schedule = list(csv.DictReader(f))
    validate(offers, schedule)
    return offers, schedule


def validate(offers, schedule):
    ids = [r['id'] for r in offers]
    if len(ids) != len(set(ids)) or set(ids) != REQUIRED_IDS:
        raise ValueError('inventory mismatch in offers.csv')
    by_id = {}
    for row in offers:
        if row['currency'] != 'USD':
            raise ValueError('currency must be USD for North Quay 1 D14')
        parsed = {
            'id': row['id'],
            'role': row['role'],
            'currency': row['currency'],
            'face': whole_int(row['face'], f"{row['id']}.face"),
            'clean_price_bp': whole_int(row['clean_price_bp'], f"{row['id']}.clean_price_bp"),
            'lot_size': whole_int(row['lot_size'], f"{row['id']}.lot_size"),
            'accrued_bp': whole_int(row['accrued_bp'], f"{row['id']}.accrued_bp"),
            'assignment_fee': whole_int(row['assignment_fee'], f"{row['id']}.assignment_fee"),
            'coupon_bp': whole_int(row['coupon_bp'], f"{row['id']}.coupon_bp"),
            'discount_cliff_bp': whole_int(row['discount_cliff_bp'], f"{row['id']}.discount_cliff_bp"),
            'status': row['status'],
        }
        if parsed['lot_size'] == 0:
            raise ValueError('lot_size must be positive')
        by_id[row['id']] = parsed

    if by_id['EXISTING']['face'] + by_id['CASH']['face'] != (
        by_id['CLASS_A']['face'] + by_id['CLASS_B']['face'] + by_id['EQUITY']['face']
    ):
        raise ValueError('opening balance sheet does not balance')

    if by_id['LINDEN']['face'] % by_id['LINDEN']['lot_size'] != 0:
        raise ValueError('candidate face must be a whole multiple of lot_size')

    if len(schedule) != 3:
        raise ValueError('schedule.csv must contain exactly 3 dated events')
    events = []
    seen_types = set()
    for row in schedule:
        d = date.fromisoformat(row['date'])
        if d < BASE_DATE:
            raise ValueError('event date precedes D14 base date')
        if row['asset_id'] != 'LINDEN':
            raise ValueError('unexpected schedule asset_id')
        et = row['event_type']
        if et not in ('trade_commit', 'interim_amort', 'settlement') or et in seen_types:
            raise ValueError('invalid or duplicate event_type')
        seen_types.add(et)
        if row['convention'] != 'par_reduction':
            raise ValueError('D14 baseline schedule requires par_reduction convention')
        events.append({
            'event_id': row['event_id'],
            'date': d,
            'date_str': row['date'],
            'asset_id': row['asset_id'],
            'event_type': et,
            'amount': whole_int(row['amount'], f"{row['event_id']}.amount"),
            'convention': row['convention'],
            'notes': row['notes'],
        })
    events.sort(key=lambda e: e['date'])
    if [e['event_type'] for e in events] != ['trade_commit', 'interim_amort', 'settlement']:
        raise ValueError('schedule chronology must be trade_commit -> interim_amort -> settlement')
    if not (events[0]['date'] < events[1]['date'] < events[2]['date']):
        raise ValueError('schedule dates must be strictly increasing')
    if events[0]['amount'] != by_id['LINDEN']['face']:
        raise ValueError('trade_commit face does not match candidate face')
    if events[0]['amount'] - events[1]['amount'] != events[2]['amount']:
        raise ValueError('settlement face must equal trade_commit minus interim_amort')
    return by_id, events


def oc_metrics(collateral, covered_debt, trigger_bp=OC_TRIGGER_BP):
    whole_int(collateral, 'collateral')
    whole_int(covered_debt, 'covered_debt')
    if covered_debt == 0:
        raise ValueError('covered_debt must be positive')
    ratio = F(collateral, covered_debt)
    required = covered_debt * trigger_bp // 10000
    cushion = collateral - required
    passes = collateral * 10000 >= covered_debt * trigger_bp
    return {
        'collateral': collateral,
        'covered_debt': covered_debt,
        'trigger_bp': trigger_bp,
        'required_collateral': required,
        'ratio': str(ratio),
        'ratio_pct': pct_str(ratio, 2),
        'cushion': cushion,
        'pass_oc': passes,
    }


def opening_state(data):
    by_id, _ = validate(*data)
    existing = by_id['EXISTING']['face']
    cash = by_id['CASH']['face']
    class_a = by_id['CLASS_A']['face']
    class_b = by_id['CLASS_B']['face']
    covered = class_a + class_b
    equity = by_id['EQUITY']['face']
    total = existing + cash
    oc = oc_metrics(total, covered)
    return {
        'as_of': BASE_DATE.isoformat(),
        'currency': 'USD',
        'existing_loans_par': existing,
        'principal_cash': cash,
        'total_collateral': total,
        'class_a_debt': class_a,
        'class_b_debt': class_b,
        'covered_debt': covered,
        'equity': equity,
        'oc_trigger_bp': OC_TRIGGER_BP,
        'd14_par': oc,
        'd14_cost': oc,
    }


def option_a(data, fee_capitalised=False):
    if not isinstance(fee_capitalised, bool):
        raise ValueError('fee_capitalised must be bool')
    by_id, _ = validate(*data)
    existing = by_id['EXISTING']['face']
    open_cash = by_id['CASH']['face']
    covered = by_id['CLASS_A']['face'] + by_id['CLASS_B']['face']
    linden = by_id['LINDEN']
    face = linden['face']
    price_bp = linden['clean_price_bp']
    lot_size = linden['lot_size']
    lots = face // lot_size
    clean_cash = face * price_bp // 10000
    accrued_interest = face * linden['accrued_bp'] // 10000
    fee = linden['assignment_fee']

    if fee_capitalised:
        principal_cash_spent = clean_cash + fee
        expense_account_outflow = 0
        residual_principal_cash = open_cash - principal_cash_spent
        d14_par_collateral = existing + face + residual_principal_cash
        # Two cost-basis sub-views when fee drains principal cash:
        # (1) clean purchase price basis -> 3,500 erosion; (2) fee capitalised into cost basis -> flat 100m
        d14_cost_clean_basis = existing + clean_cash + residual_principal_cash
        d14_cost_capitalised_basis = existing + (clean_cash + fee) + residual_principal_cash
        economic_principal_pnl = -fee
    else:
        principal_cash_spent = clean_cash
        expense_account_outflow = fee
        residual_principal_cash = open_cash - principal_cash_spent
        d14_par_collateral = existing + face + residual_principal_cash
        d14_cost_clean_basis = existing + clean_cash + residual_principal_cash
        d14_cost_capitalised_basis = d14_cost_clean_basis
        economic_principal_pnl = 0

    return {
        'option': 'A',
        'fee_treatment': 'capitalised_from_principal' if fee_capitalised else 'expense_account_d14_s2',
        'purchased_face': face,
        'lots': lots,
        'lot_size': lot_size,
        'clean_price_bp': price_bp,
        'clean_cash_spent': clean_cash,
        'principal_cash_spent': principal_cash_spent,
        'residual_principal_cash': residual_principal_cash,
        'accrued_interest_from_interest_account': accrued_interest,
        'assignment_fee': fee,
        'expense_account_outflow': expense_account_outflow,
        'nominal_par_build': d14_par_collateral - (existing + open_cash),
        'd14_par': oc_metrics(d14_par_collateral, covered),
        'd14_cost': oc_metrics(d14_cost_clean_basis, covered),
        'd14_cost_capitalised_basis': oc_metrics(d14_cost_capitalised_basis, covered),
        'economic_principal_pnl': economic_principal_pnl,
        'economic_net_of_expense_fee_pnl': -fee,
    }


def option_b(data):
    by_id, _ = validate(*data)
    existing = by_id['EXISTING']['face']
    open_cash = by_id['CASH']['face']
    covered = by_id['CLASS_A']['face'] + by_id['CLASS_B']['face']
    linden = by_id['LINDEN']
    price_bp = linden['clean_price_bp']
    lot_size = linden['lot_size']

    lot_clean_cost = F(lot_size * price_bp, 10000)
    lots = int(F(open_cash, lot_clean_cost))
    purchased_face = lots * lot_size
    clean_cash_spent = int(lots * lot_clean_cost)
    residual_principal_cash = open_cash - clean_cash_spent
    accrued_interest = purchased_face * linden['accrued_bp'] // 10000
    fee = linden['assignment_fee']

    d14_par_collateral = existing + purchased_face + residual_principal_cash
    d14_cost_collateral = existing + clean_cash_spent + residual_principal_cash

    # Disallowed continuous unrounded face comparison
    cont_face = F(open_cash * 10000, price_bp)
    cont_par_build = cont_face - open_cash
    cont_collateral = existing + cont_face

    return {
        'option': 'B',
        'lot_size': lot_size,
        'lot_clean_cost': int(lot_clean_cost),
        'lots': lots,
        'purchased_face': purchased_face,
        'clean_price_bp': price_bp,
        'clean_cash_spent': clean_cash_spent,
        'residual_principal_cash': residual_principal_cash,
        'accrued_interest_from_interest_account': accrued_interest,
        'assignment_fee_from_expense_account': fee,
        'nominal_par_build': d14_par_collateral - (existing + open_cash),
        'd14_par': oc_metrics(d14_par_collateral, covered),
        'd14_cost': oc_metrics(d14_cost_collateral, covered),
        'disallowed_continuous': {
            'allowed': False,
            'reason': 'Violates USD 250,000 whole-lot increment rule',
            'continuous_face_exact': str(cont_face),
            'continuous_face_cents': money_str(cont_face),
            'continuous_par_build_exact': str(cont_par_build),
            'continuous_par_build_cents': money_str(cont_par_build),
            'continuous_collateral_cents': money_str(cont_collateral),
            'excess_face_over_42_lots_cents': money_str(cont_face - purchased_face),
        },
    }


def interim_amortisation_ledgers(data):
    by_id, events = validate(*data)
    existing = by_id['EXISTING']['face']
    open_cash = by_id['CASH']['face']
    covered = by_id['CLASS_A']['face'] + by_id['CLASS_B']['face']
    linden = by_id['LINDEN']
    price_bp = linden['clean_price_bp']
    lot_size = linden['lot_size']
    fee = linden['assignment_fee']
    accrued_full = linden['face'] * linden['accrued_bp'] // 10000

    e_trade, e_amort, e_settle = events
    orig_face = e_trade['amount']
    amort = e_amort['amount']
    deliv_face = e_settle['amount']
    orig_payable = orig_face * price_bp // 10000
    deliv_payable = deliv_face * price_bp // 10000

    def build_snapshot(d_str, stage, settled_loans, settled_cost, cleared_cash, pending_face, pending_payable,
                       interest_delta, expense_delta):
        net_cash = cleared_cash - pending_payable
        committed_loans = settled_loans + pending_face
        d14_par_coll = committed_loans + net_cash
        pending_mv = pending_face * price_bp // 10000
        settled_linden_mv = (settled_loans - existing) * price_bp // 10000
        loans_mv = existing + settled_linden_mv + pending_mv
        d14_cost_coll = settled_cost + pending_mv + net_cash
        total_econ = loans_mv + net_cash
        return {
            'date': d_str,
            'stage': stage,
            'cash_ledger': {
                'cleared_principal_cash': cleared_cash,
                'pending_settlement_payable': -pending_payable,
                'net_committed_principal_cash': net_cash,
                'interest_account_cash_delta': interest_delta,
                'expense_account_cash_delta': expense_delta,
            },
            'nominal_par_ledger': {
                'settled_loans_par': settled_loans,
                'pending_purchase_par': pending_face,
                'total_committed_loans_par': committed_loans,
                'total_par_plus_net_cash': d14_par_coll,
                'par_gain_vs_opening': d14_par_coll - (existing + open_cash),
            },
            'market_economic_ledger': {
                'mark_price_bp': price_bp,
                'loans_market_value': loans_mv,
                'net_principal_cash': net_cash,
                'total_economic_value': total_econ,
                'cumulative_principal_pnl': total_econ - (existing + open_cash),
            },
            'contractual_oc_ledger': {
                'd14_par': oc_metrics(d14_par_coll, covered),
                'd14_cost': oc_metrics(d14_cost_coll, covered),
            },
        }

    timeline = [
        build_snapshot(
            e_trade['date_str'], 'trade_date_T',
            settled_loans=existing, settled_cost=existing,
            cleared_cash=open_cash, pending_face=orig_face, pending_payable=orig_payable,
            interest_delta=0, expense_delta=0,
        ),
        build_snapshot(
            e_amort['date_str'], 'ex_amortisation_date',
            settled_loans=existing, settled_cost=existing,
            cleared_cash=open_cash, pending_face=deliv_face, pending_payable=deliv_payable,
            interest_delta=0, expense_delta=0,
        ),
        build_snapshot(
            e_settle['date_str'], 'settlement_date_T_plus_7',
            settled_loans=existing + deliv_face, settled_cost=existing + deliv_payable,
            cleared_cash=open_cash - deliv_payable, pending_face=0, pending_payable=0,
            interest_delta=-accrued_full, expense_delta=-fee,
        ),
    ]

    return {
        'convention': 'LSTA / D14 par_reduction',
        'seller_retained_amort': amort,
        'buyer_cash_receivable': 0,
        'original_committed_face': orig_face,
        'deliverable_face': deliv_face,
        'deliverable_lots': deliv_face // lot_size,
        'original_clean_payable': orig_payable,
        'settlement_clean_cash': deliv_payable,
        'residual_principal_cash': open_cash - deliv_payable,
        'final_d14_par_collateral': existing + deliv_face + (open_cash - deliv_payable),
        'final_par_gain': (existing + deliv_face + (open_cash - deliv_payable)) - (existing + open_cash),
        'par_gain_reduction_from_amort': (orig_face - orig_payable) - (deliv_face - deliv_payable),
        'final_d14_cost_collateral': existing + open_cash,
        'timeline': timeline,
    }


def forward_branches(data, reprice_bp=8200, default_month=18, recovery_lag_months=12,
                     recovery_bp=4500, discount_rate_bp=500):
    by_id, _ = validate(*data)
    whole_int(reprice_bp, 'reprice_bp')
    whole_int(default_month, 'default_month')
    whole_int(recovery_lag_months, 'recovery_lag_months')
    whole_int(recovery_bp, 'recovery_bp')
    whole_int(discount_rate_bp, 'discount_rate_bp')
    if recovery_bp > 10000:
        raise ValueError('recovery_bp cannot exceed 10000')

    existing = by_id['EXISTING']['face']
    open_cash = by_id['CASH']['face']
    covered = by_id['CLASS_A']['face'] + by_id['CLASS_B']['face']
    linden = by_id['LINDEN']
    face = linden['face']
    price_bp = linden['clean_price_bp']
    coupon_bp = linden['coupon_bp']

    cost = face * price_bp // 10000
    residual_cash = open_cash - cost
    par_gain = face - cost

    # Branch 1: Full performance to maturity
    b1_coll = existing + face + residual_cash
    b1 = {
        'branch': '1_full_performance',
        'repayment_received': face,
        'principal_gain_vs_cost': par_gain,
        'total_collateral': b1_coll,
        'd14_par': oc_metrics(b1_coll, covered),
        'd14_cost_at_maturity': oc_metrics(b1_coll, covered),
    }

    # Branch 2: Secondary-market repricing to 82.00 without default
    reprice_mv = face * reprice_bp // 10000
    mtm_pnl = reprice_mv - cost
    mv_portfolio = existing + reprice_mv + residual_cash
    b2 = {
        'branch': '2_reprice_no_default',
        'reprice_bp': reprice_bp,
        'linden_market_value': reprice_mv,
        'mtm_economic_pnl': mtm_pnl,
        'portfolio_mv_plus_cash': mv_portfolio,
        'mv_to_debt_ratio': str(F(mv_portfolio, covered)),
        'mv_to_debt_pct': pct_str(F(mv_portfolio, covered), 2),
        'd14_par': oc_metrics(existing + face + residual_cash, covered),
        'd14_cost': oc_metrics(existing + cost + residual_cash, covered),
    }

    # Branch 3: Default at month 18 with 12-month lag and 45% recovery
    recovery_proceeds = face * recovery_bp // 10000
    principal_loss_vs_cost = recovery_proceeds - cost
    loss_vs_par_repayment = face - recovery_proceeds
    b3_coll = existing + recovery_proceeds + residual_cash

    # Break-even PD calculations (exact Fractions)
    # 1. Zero-discounting principal check: (1 - PD) * par_gain + PD * (recovery_proceeds - cost) = 0
    #    => PD = par_gain / (face - recovery_proceeds) = 500,000 / 5,500,000 = 1/11
    simple_pd = F(par_gain, loss_vs_par_repayment)

    # 2. Coupon-loss adjusted (lost coupon during recovery lag of recovery_lag_months)
    lost_coupon = F(face * coupon_bp * recovery_lag_months, 10000 * 12)
    coupon_adj_pd = F(par_gain, loss_vs_par_repayment + lost_coupon)

    # 3. Coupon-loss + recovery-lag discounting (simple annual discount factor over lag)
    lag_discount_factor = 1 + F(discount_rate_bp * recovery_lag_months, 10000 * 12)
    pv_recovery = F(recovery_proceeds, lag_discount_factor)
    discount_haircut = recovery_proceeds - pv_recovery
    full_adj_pd = F(par_gain, loss_vs_par_repayment + lost_coupon + discount_haircut)

    b3 = {
        'branch': '3_default_lag_recovery',
        'default_month': default_month,
        'recovery_lag_months': recovery_lag_months,
        'recovery_arrival_month': default_month + recovery_lag_months,
        'recovery_bp': recovery_bp,
        'recovery_proceeds': recovery_proceeds,
        'principal_loss_vs_cost': principal_loss_vs_cost,
        'loss_vs_par_repayment': loss_vs_par_repayment,
        'post_recovery_collateral': b3_coll,
        'post_recovery_oc': oc_metrics(b3_coll, covered),
        'breakeven_pd': {
            'simple_exact': str(simple_pd),
            'simple_pct': pct_str(simple_pd, 4),
            'coupon_bp': coupon_bp,
            'lost_coupon_during_lag': int(lost_coupon) if lost_coupon.denominator == 1 else str(lost_coupon),
            'coupon_adjusted_exact': str(coupon_adj_pd),
            'coupon_adjusted_pct': pct_str(coupon_adj_pd, 4),
            'discount_rate_bp': discount_rate_bp,
            'discounted_recovery_pv_exact': str(pv_recovery),
            'discounted_recovery_pv_cents': money_str(pv_recovery),
            'coupon_and_discount_adjusted_exact': str(full_adj_pd),
            'coupon_and_discount_adjusted_pct': pct_str(full_adj_pd, 4),
        },
    }

    return {
        'branch_1_full_performance': b1,
        'branch_2_reprice_82': b2,
        'branch_3_default_45_rec': b3,
    }


def discount_cliff_sweep(data, min_price=70, max_price=102, cliff_bp=8500):
    by_id, _ = validate(*data)
    whole_int(min_price, 'min_price')
    whole_int(max_price, 'max_price')
    whole_int(cliff_bp, 'cliff_bp')
    if min_price == 0 or min_price > max_price:
        raise ValueError('invalid price sweep range')

    existing = by_id['EXISTING']['face']
    open_cash = by_id['CASH']['face']
    covered = by_id['CLASS_A']['face'] + by_id['CLASS_B']['face']
    face = by_id['LINDEN']['face']
    lot_size = by_id['LINDEN']['lot_size']

    rows = []
    for p in range(min_price, max_price + 1):
        p_bp = p * 100
        clean_cost = face * p_bp // 10000
        residual_cash = open_cash - clean_cost
        shortfall = max(0, clean_cost - open_cash)
        is_discount = p_bp < cliff_bp

        # Carrying value under indenture Discount Obligation cliff rule:
        #   - P < cliff_bp  -> carried at purchase price (clean_cost)
        #   - P >= cliff_bp -> carried at par (face), even for premium P > 100
        cliff_carrying = clean_cost if is_discount else face
        cliff_collateral = existing + cliff_carrying + residual_cash
        d14_par_collateral = existing + face + residual_cash
        # Strict D14-Cost caps carrying value at min(face, clean_cost)
        d14_cost_carrying = min(face, clean_cost)
        d14_cost_collateral = existing + d14_cost_carrying + residual_cash

        # Cash-capped lot view (spending <= 10,000,000 in 250,000 lots)
        lot_cost = F(lot_size * p_bp, 10000)
        capped_lots = int(F(open_cash, lot_cost))
        capped_face = capped_lots * lot_size
        capped_cost = int(capped_lots * lot_cost)
        capped_resid = open_cash - capped_cost
        capped_carrying = capped_cost if is_discount else capped_face
        capped_collateral = existing + capped_carrying + capped_resid

        rows.append({
            'price': p,
            'price_bp': p_bp,
            'is_discount_obligation': is_discount,
            'clean_cost_10m': clean_cost,
            'cash_shortfall_10m': shortfall,
            'd14_par_collateral': d14_par_collateral,
            'd14_par_gain': d14_par_collateral - (existing + open_cash),
            'cliff_carrying_value': cliff_carrying,
            'cliff_collateral': cliff_collateral,
            'cliff_par_build': cliff_collateral - (existing + open_cash),
            'cliff_oc_ratio': str(F(cliff_collateral, covered)),
            'cliff_oc_pct': pct_str(F(cliff_collateral, covered), 2),
            'd14_cost_collateral': d14_cost_collateral,
            'd14_cost_par_build': d14_cost_collateral - (existing + open_cash),
            'cash_capped_lots': capped_lots,
            'cash_capped_face': capped_face,
            'cash_capped_cliff_collateral': capped_collateral,
        })

    by_price = {r['price']: r for r in rows}
    cliff_below = cliff_bp // 100 - 1
    cliff_at = cliff_bp // 100
    jump = None
    if cliff_below in by_price and cliff_at in by_price:
        jump = {
            'price_below': cliff_below,
            'price_at': cliff_at,
            'collateral_below': by_price[cliff_below]['cliff_collateral'],
            'collateral_at': by_price[cliff_at]['cliff_collateral'],
            'cliff_jump_usd': by_price[cliff_at]['cliff_collateral'] - by_price[cliff_below]['cliff_collateral'],
            'oc_below_pct': by_price[cliff_below]['cliff_oc_pct'],
            'oc_at_pct': by_price[cliff_at]['cliff_oc_pct'],
        }

    return {
        'cliff_bp': cliff_bp,
        'min_price': min_price,
        'max_price': max_price,
        'cliff_jump': jump,
        'rows': rows,
    }


def sqlite_reconcile(data, db_path=':memory:'):
    by_id, events = validate(*data)
    existing = by_id['EXISTING']['face']
    open_cash = by_id['CASH']['face']
    linden = by_id['LINDEN']
    price_bp = linden['clean_price_bp']
    e_trade, e_amort, e_settle = events

    deliv_face = e_settle['amount']
    deliv_cost = deliv_face * price_bp // 10000

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        conn.executescript(SQL_SCHEMA)
        # Settled snapshots for each of the 3 dates
        settled_rows = [
            (e_trade['date_str'], 'EXISTING', 'loan', existing, existing),
            (e_trade['date_str'], 'CASH', 'principal_cash', open_cash, open_cash),
            (e_amort['date_str'], 'EXISTING', 'loan', existing, existing),
            (e_amort['date_str'], 'CASH', 'principal_cash', open_cash, open_cash),
            (e_settle['date_str'], 'EXISTING', 'loan', existing, existing),
            (e_settle['date_str'], 'LINDEN', 'loan', deliv_face, deliv_cost),
            (e_settle['date_str'], 'CASH', 'principal_cash', open_cash - deliv_cost, open_cash - deliv_cost),
        ]
        conn.executemany(
            'INSERT INTO settled_positions (as_of_date, asset_id, kind, par_amount, cost_basis) VALUES (?, ?, ?, ?, ?)',
            settled_rows,
        )
        conn.execute(
            'INSERT INTO pending_trades (trade_id, asset_id, trade_date, settle_date, contract_face, price_bp, convention) '
            'VALUES (?, ?, ?, ?, ?, ?, ?)',
            ('T-LINDEN-A', 'LINDEN', e_trade['date_str'], e_settle['date_str'], e_trade['amount'], price_bp, 'par_reduction'),
        )
        conn.execute(
            'INSERT INTO interim_events (event_id, trade_id, ex_date, amort_amount) VALUES (?, ?, ?, ?)',
            (e_amort['event_id'], 'T-LINDEN-A', e_amort['date_str'], e_amort['amount']),
        )

        results = []
        for ev in events:
            row = dict(conn.execute(SQL_RECONCILE, {'as_of': ev['date_str']}).fetchone())
            row['double_count_free'] = (
                row['d14_cost_collateral'] == existing + open_cash
                and row['d14_par_collateral'] <= existing + open_cash + (e_trade['amount'] - e_trade['amount'] * price_bp // 10000)
            )
            results.append(row)
        return results
    finally:
        conn.close()


def run_all(data=None):
    data = load() if data is None else data
    return {
        'opening': opening_state(data),
        'option_a_expense_fee': option_a(data, fee_capitalised=False),
        'option_a_capitalised_fee': option_a(data, fee_capitalised=True),
        'option_b': option_b(data),
        'interim_amortisation': interim_amortisation_ledgers(data),
        'forward_branches': forward_branches(data),
        'discount_cliff_sweep': discount_cliff_sweep(data),
        'sqlite_reconciliation': sqlite_reconcile(data),
    }


if __name__ == '__main__':
    print(json.dumps(run_all(), indent=2))
