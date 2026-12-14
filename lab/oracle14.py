"""Independent Chapter 14 arithmetic oracle using fractions.Fraction only.

Never imports parbuild14. Independently computes every ledger, lot count,
interim amortisation step, forward branch, break-even PD, and cliff sweep.
"""
from fractions import Fraction as F

M = 10 ** 6
EXISTING = 90 * M
OPEN_CASH = 10 * M
DEBT_A = 80 * M
DEBT_B = 10 * M
COVERED_DEBT = DEBT_A + DEBT_B
EQUITY = 10 * M
OC_TRIGGER = F(110, 100)

LINDEN_FACE = 10 * M
LINDEN_PRICE = F(95, 100)
LOT_SIZE = 250_000
ACCRUED_RATE = F(125, 10_000)
ASSIGNMENT_FEE = 3_500
COUPON_RATE = F(750, 10_000)
DISCOUNT_CLIFF = F(85, 100)


def opening():
    total = EXISTING + OPEN_CASH
    return {
        'total_collateral': total,
        'covered_debt': COVERED_DEBT,
        'oc_ratio': F(total, COVERED_DEBT),
        'pass_oc': F(total, COVERED_DEBT) >= OC_TRIGGER,
    }


def option_a(fee_capitalised=False):
    lots = LINDEN_FACE // LOT_SIZE
    assert lots * LOT_SIZE == LINDEN_FACE
    clean_cash = int(LINDEN_FACE * LINDEN_PRICE)
    accrued = int(LINDEN_FACE * ACCRUED_RATE)
    principal_spent = clean_cash + (ASSIGNMENT_FEE if fee_capitalised else 0)
    residual_cash = OPEN_CASH - principal_spent
    d14_par = EXISTING + LINDEN_FACE + residual_cash
    d14_cost_clean = EXISTING + clean_cash + residual_cash
    d14_cost_cap = EXISTING + principal_spent + residual_cash
    return {
        'lots': lots,
        'face': LINDEN_FACE,
        'clean_cash': clean_cash,
        'principal_spent': principal_spent,
        'residual_cash': residual_cash,
        'accrued_interest': accrued,
        'fee': ASSIGNMENT_FEE,
        'd14_par': d14_par,
        'd14_par_oc': F(d14_par, COVERED_DEBT),
        'd14_cost_clean': d14_cost_clean,
        'd14_cost_clean_oc': F(d14_cost_clean, COVERED_DEBT),
        'd14_cost_cap': d14_cost_cap,
        'd14_cost_cap_oc': F(d14_cost_cap, COVERED_DEBT),
        'par_build': d14_par - (EXISTING + OPEN_CASH),
    }


def option_b():
    lot_cost = LOT_SIZE * LINDEN_PRICE
    lots = int(F(OPEN_CASH, lot_cost))
    assert (lots + 1) * lot_cost > OPEN_CASH
    face = lots * LOT_SIZE
    clean_cash = int(lots * lot_cost)
    residual_cash = OPEN_CASH - clean_cash
    d14_par = EXISTING + face + residual_cash
    d14_cost = EXISTING + clean_cash + residual_cash
    cont_face = F(OPEN_CASH, LINDEN_PRICE)
    return {
        'lots': lots,
        'lot_cost': int(lot_cost),
        'face': face,
        'clean_cash': clean_cash,
        'residual_cash': residual_cash,
        'accrued_interest': int(face * ACCRUED_RATE),
        'd14_par': d14_par,
        'd14_par_oc': F(d14_par, COVERED_DEBT),
        'd14_cost': d14_cost,
        'd14_cost_oc': F(d14_cost, COVERED_DEBT),
        'par_build': d14_par - (EXISTING + OPEN_CASH),
        'continuous_face': cont_face,
        'continuous_par_build': cont_face - OPEN_CASH,
    }


def interim_amortisation(amort=1 * M):
    # Trade date (2027-04-05), ex-amort date (2027-04-09), settlement date (2027-04-12)
    orig_payable = int(LINDEN_FACE * LINDEN_PRICE)
    deliv_face = LINDEN_FACE - amort
    deliv_payable = int(deliv_face * LINDEN_PRICE)
    assert deliv_face % LOT_SIZE == 0

    t0 = {
        'date': '2027-04-05',
        'cleared_cash': OPEN_CASH,
        'pending_payable': -orig_payable,
        'net_cash': OPEN_CASH - orig_payable,
        'settled_loans': EXISTING,
        'pending_face': LINDEN_FACE,
        'd14_par': EXISTING + LINDEN_FACE + (OPEN_CASH - orig_payable),
        'd14_cost': EXISTING + orig_payable + (OPEN_CASH - orig_payable),
        'economic_value': EXISTING + orig_payable + (OPEN_CASH - orig_payable),
    }
    t1 = {
        'date': '2027-04-09',
        'cleared_cash': OPEN_CASH,
        'pending_payable': -deliv_payable,
        'net_cash': OPEN_CASH - deliv_payable,
        'settled_loans': EXISTING,
        'pending_face': deliv_face,
        'd14_par': EXISTING + deliv_face + (OPEN_CASH - deliv_payable),
        'd14_cost': EXISTING + deliv_payable + (OPEN_CASH - deliv_payable),
        'economic_value': EXISTING + deliv_payable + (OPEN_CASH - deliv_payable),
    }
    t2 = {
        'date': '2027-04-12',
        'cleared_cash': OPEN_CASH - deliv_payable,
        'pending_payable': 0,
        'net_cash': OPEN_CASH - deliv_payable,
        'settled_loans': EXISTING + deliv_face,
        'pending_face': 0,
        'd14_par': EXISTING + deliv_face + (OPEN_CASH - deliv_payable),
        'd14_cost': EXISTING + deliv_payable + (OPEN_CASH - deliv_payable),
        'economic_value': EXISTING + deliv_payable + (OPEN_CASH - deliv_payable),
    }
    return {
        'deliverable_face': deliv_face,
        'deliverable_lots': deliv_face // LOT_SIZE,
        'settlement_cash': deliv_payable,
        'residual_cash': OPEN_CASH - deliv_payable,
        'final_d14_par': t2['d14_par'],
        'final_d14_par_oc': F(t2['d14_par'], COVERED_DEBT),
        'final_par_gain': t2['d14_par'] - (EXISTING + OPEN_CASH),
        'final_d14_cost': t2['d14_cost'],
        'timeline': [t0, t1, t2],
    }


def branches(reprice=F(82, 100), recovery=F(45, 100), lag_months=12, discount_rate=F(5, 100)):
    cost = int(LINDEN_FACE * LINDEN_PRICE)
    residual = OPEN_CASH - cost
    par_gain = LINDEN_FACE - cost

    # Branch 1
    b1_coll = EXISTING + LINDEN_FACE + residual

    # Branch 2
    mv_reprice = int(LINDEN_FACE * reprice)
    mtm_loss = mv_reprice - cost
    mv_port = EXISTING + mv_reprice + residual

    # Branch 3
    rec_proceeds = int(LINDEN_FACE * recovery)
    principal_loss = rec_proceeds - cost
    swing = LINDEN_FACE - rec_proceeds
    b3_coll = EXISTING + rec_proceeds + residual

    pd_simple = F(par_gain, swing)
    lost_coupon = LINDEN_FACE * COUPON_RATE * F(lag_months, 12)
    pd_coupon = F(par_gain, swing + lost_coupon)
    pv_rec = F(rec_proceeds, 1 + discount_rate * F(lag_months, 12))
    pd_full = F(par_gain, swing + lost_coupon + (rec_proceeds - pv_rec))

    return {
        'b1_gain': par_gain,
        'b1_coll': b1_coll,
        'b1_oc': F(b1_coll, COVERED_DEBT),
        'b2_mtm_loss': mtm_loss,
        'b2_mv_port': mv_port,
        'b2_mv_ratio': F(mv_port, COVERED_DEBT),
        'b2_d14_par_oc': F(b1_coll, COVERED_DEBT),
        'b3_recovery': rec_proceeds,
        'b3_principal_loss': principal_loss,
        'b3_coll': b3_coll,
        'b3_oc': F(b3_coll, COVERED_DEBT),
        'b3_pass_oc': F(b3_coll, COVERED_DEBT) >= OC_TRIGGER,
        'pd_simple': pd_simple,
        'lost_coupon': lost_coupon,
        'pd_coupon': pd_coupon,
        'pv_recovery': pv_rec,
        'pd_full': pd_full,
    }


def cliff_sweep(lo=70, hi=102, cliff=DISCOUNT_CLIFF):
    out = {}
    for p in range(lo, hi + 1):
        px = F(p, 100)
        cost = int(LINDEN_FACE * px)
        resid = OPEN_CASH - cost
        is_disc = px < cliff
        carrying = cost if is_disc else LINDEN_FACE
        cliff_coll = EXISTING + carrying + resid
        d14_cost_coll = EXISTING + min(LINDEN_FACE, cost) + resid
        out[p] = {
            'is_discount': is_disc,
            'cost': cost,
            'cliff_coll': cliff_coll,
            'cliff_build': cliff_coll - (EXISTING + OPEN_CASH),
            'cliff_oc': F(cliff_coll, COVERED_DEBT),
            'd14_cost_coll': d14_cost_coll,
        }
    return out


def verify_invariants():
    op = opening()
    oa = option_a(False)
    oa_cap = option_a(True)
    ob = option_b()
    ia = interim_amortisation()
    br = branches()
    sw = cliff_sweep()

    assert op['oc_ratio'] == F(10, 9) and op['pass_oc']
    assert oa['d14_par'] == 100_500_000 and oa['d14_par_oc'] == F(67, 60)
    assert oa['d14_cost_clean'] == 100_000_000 and oa['d14_cost_clean_oc'] == F(10, 9)
    assert oa_cap['d14_par'] == 100_496_500 and oa_cap['d14_cost_clean'] == 99_996_500
    assert ob['lots'] == 42 and ob['face'] == 10_500_000 and ob['clean_cash'] == 9_975_000
    assert ob['residual_cash'] == 25_000 and ob['d14_par'] == 100_525_000
    assert ob['continuous_face'] == F(200_000_000, 19)
    assert ia['deliverable_face'] == 9_000_000 and ia['settlement_cash'] == 8_550_000
    assert ia['residual_cash'] == 1_450_000 and ia['final_d14_par'] == 100_450_000
    assert ia['timeline'][1]['d14_par'] == ia['timeline'][2]['d14_par'] == 100_450_000
    assert all(s['d14_cost'] == 100_000_000 for s in ia['timeline'])
    assert br['b1_gain'] == 500_000 and br['b2_mtm_loss'] == -1_300_000
    assert br['b3_principal_loss'] == -5_000_000 and not br['b3_pass_oc']
    assert br['pd_simple'] == F(1, 11)
    assert br['pd_coupon'] == F(2, 25)
    assert br['pd_full'] == F(14, 181)
    assert br['pd_simple'] > br['pd_coupon'] > br['pd_full']
    # Verify discount cliff jump between 84 and 85
    assert sw[84]['is_discount'] and sw[84]['cliff_coll'] == 100_000_000
    assert (not sw[85]['is_discount']) and sw[85]['cliff_coll'] == 101_500_000
    assert sw[85]['cliff_coll'] - sw[84]['cliff_coll'] == 1_500_000
    assert sw[101]['cliff_build'] == -100_000 and sw[102]['cliff_build'] == -200_000
    return op, oa, oa_cap, ob, ia, br, sw


if __name__ == '__main__':
    op, oa, oa_cap, ob, ia, br, sw = verify_invariants()
    print('OPENING', op['total_collateral'], op['oc_ratio'], op['pass_oc'])
    print('OPTION_A_EXPENSE', oa['face'], oa['clean_cash'], oa['residual_cash'], oa['d14_par'], oa['d14_par_oc'], oa['d14_cost_clean'], oa['d14_cost_clean_oc'])
    print('OPTION_A_CAPFEE', oa_cap['principal_spent'], oa_cap['residual_cash'], oa_cap['d14_par'], oa_cap['d14_cost_clean'], oa_cap['d14_cost_cap'])
    print('OPTION_B', ob['lots'], ob['face'], ob['clean_cash'], ob['residual_cash'], ob['d14_par'], ob['d14_par_oc'], ob['continuous_face'])
    print('INTERIM_AMORT', ia['deliverable_face'], ia['settlement_cash'], ia['residual_cash'], ia['final_d14_par'], ia['final_d14_par_oc'], ia['final_par_gain'])
    print('BRANCHES', br['b1_gain'], br['b2_mtm_loss'], br['b3_principal_loss'], br['b3_oc'], br['pd_simple'], br['pd_coupon'], br['pd_full'])
    print('CLIFF_JUMP', 84, sw[84]['cliff_coll'], '->', 85, sw[85]['cliff_coll'], 'delta', sw[85]['cliff_coll'] - sw[84]['cliff_coll'])
    print('PREMIUM_EROSION', 101, sw[101]['cliff_build'], 102, sw[102]['cliff_build'])
    print('ORACLE_INVARIANTS_OK', len(sw), 'prices_checked')
