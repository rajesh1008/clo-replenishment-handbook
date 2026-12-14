"""Chapter 14 · Transfer case: Aldergate CLO (GBP).

Tests transfer of Chapter 14 mechanics under:
- Currency: GBP (whole pounds, exact Fractions)
- Discount Obligation cliff: 87.50% (8,750 bp) vs North Quay 1's 85.00%
- Quote: 82.00 (8,200 bp) -> triggers Discount Obligation purchase-price haircut
- Interim amortisation: buyer_credit convention (buyer credited full 1,000,000 paydown
  against settlement price) contrasted with standard par_reduction convention.
"""
from fractions import Fraction as F
from parbuild14 import oc_metrics, pct_str

M = 10 ** 6
CURRENCY = 'GBP'
EXISTING_LOANS = 80 * M
OPEN_CASH = 8 * M
CLASS_A = 72 * M
CLASS_B = 8 * M
COVERED_DEBT = CLASS_A + CLASS_B
EQUITY = 8 * M
OC_TRIGGER_BP = 10800
DISCOUNT_CLIFF_BP = 8750
LOT_SIZE = 250_000

THAMES_FACE = 8 * M
THAMES_QUOTE_BP = 8200
INTERIM_AMORT = 1 * M


def assess_aldergate(quote_bp=THAMES_QUOTE_BP, amort=INTERIM_AMORT, convention='buyer_credit',
                     recovery_bp=4500):
    if convention not in ('buyer_credit', 'par_reduction'):
        raise ValueError('convention must be buyer_credit or par_reduction')
    if not isinstance(quote_bp, int) or isinstance(quote_bp, bool) or quote_bp <= 0:
        raise ValueError('quote_bp must be positive int')
    if not isinstance(amort, int) or isinstance(amort, bool) or not 0 <= amort < THAMES_FACE:
        raise ValueError('amort must satisfy 0 <= amort < THAMES_FACE')

    opening_total = EXISTING_LOANS + OPEN_CASH
    opening_oc = oc_metrics(opening_total, COVERED_DEBT, OC_TRIGGER_BP)

    # Pre-amortisation trade at quote_bp
    orig_cost = THAMES_FACE * quote_bp // 10000
    orig_resid_cash = OPEN_CASH - orig_cost
    is_discount = quote_bp < DISCOUNT_CLIFF_BP
    orig_carrying = orig_cost if is_discount else THAMES_FACE
    gross_par_pre = EXISTING_LOANS + THAMES_FACE + orig_resid_cash
    contractual_pre = EXISTING_LOANS + orig_carrying + orig_resid_cash

    # Interim amortisation handling
    deliv_face = THAMES_FACE - amort
    deliv_allocated_cost = deliv_face * quote_bp // 10000

    if convention == 'buyer_credit':
        # Buyer owns economic upside from trade date: borrower's 1m principal paydown
        # credits directly against buyer's original 6.56m settlement cash -> pays 5.56m.
        settlement_cash = orig_cost - amort
        residual_cash = OPEN_CASH - settlement_cash
        realised_discount_cash = amort - (amort * quote_bp // 10000)
    else:
        # Standard LSTA par_reduction: seller retains borrower paydown; buyer pays
        # clean price only on reduced deliverable face (7m * 82% = 5.74m).
        settlement_cash = deliv_allocated_cost
        residual_cash = OPEN_CASH - settlement_cash
        realised_discount_cash = 0

    post_carrying = deliv_allocated_cost if is_discount else deliv_face
    gross_par_post = EXISTING_LOANS + deliv_face + residual_cash
    contractual_post = EXISTING_LOANS + post_carrying + residual_cash

    # Simple break-even PD at quote_bp and recovery_bp
    par_gain_unit = 10000 - quote_bp
    loss_vs_par_unit = 10000 - recovery_bp
    simple_be_pd = F(par_gain_unit, loss_vs_par_unit) if par_gain_unit > 0 else F(0, 1)

    return {
        'clo': 'Aldergate CLO',
        'currency': CURRENCY,
        'discount_cliff_bp': DISCOUNT_CLIFF_BP,
        'quote_bp': quote_bp,
        'is_discount_obligation': is_discount,
        'convention': convention,
        'opening': {
            'total_collateral': opening_total,
            'covered_debt': COVERED_DEBT,
            'oc': opening_oc,
        },
        'pre_amortisation': {
            'face': THAMES_FACE,
            'lots': THAMES_FACE // LOT_SIZE,
            'clean_cash': orig_cost,
            'residual_cash': orig_resid_cash,
            'gross_par_collateral': gross_par_pre,
            'gross_par_build': gross_par_pre - opening_total,
            'gross_par_oc': oc_metrics(gross_par_pre, COVERED_DEBT, OC_TRIGGER_BP),
            'contractual_carrying_value': orig_carrying,
            'contractual_collateral': contractual_pre,
            'contractual_par_build': contractual_pre - opening_total,
            'contractual_oc': oc_metrics(contractual_pre, COVERED_DEBT, OC_TRIGGER_BP),
        },
        'post_interim_amortisation': {
            'amort_amount': amort,
            'deliverable_face': deliv_face,
            'settlement_cash': settlement_cash,
            'residual_cash': residual_cash,
            'realised_discount_cash': realised_discount_cash,
            'gross_par_collateral': gross_par_post,
            'gross_par_oc': oc_metrics(gross_par_post, COVERED_DEBT, OC_TRIGGER_BP),
            'contractual_carrying_value': post_carrying,
            'contractual_collateral': contractual_post,
            'contractual_gain_vs_opening': contractual_post - opening_total,
            'contractual_oc': oc_metrics(contractual_post, COVERED_DEBT, OC_TRIGGER_BP),
        },
        'breakeven_pd_simple': {
            'exact': str(simple_be_pd),
            'pct': pct_str(simple_be_pd, 4),
        },
    }


def run():
    bc = assess_aldergate(8200, INTERIM_AMORT, 'buyer_credit')
    pr = assess_aldergate(8200, INTERIM_AMORT, 'par_reduction')
    above = assess_aldergate(8800, 0, 'buyer_credit')

    print(
        'ALDERGATE_OPENING', CURRENCY,
        bc['opening']['total_collateral'],
        bc['opening']['oc']['ratio'], bc['opening']['oc']['ratio_pct'],
    )
    print(
        'ALDERGATE_82_PRE_AMORT',
        'discount', bc['is_discount_obligation'],
        'gross_par', bc['pre_amortisation']['gross_par_collateral'], bc['pre_amortisation']['gross_par_oc']['ratio_pct'],
        'contractual', bc['pre_amortisation']['contractual_collateral'], bc['pre_amortisation']['contractual_oc']['ratio_pct'],
    )
    print(
        'ALDERGATE_88_ABOVE_CLIFF',
        'discount', above['is_discount_obligation'],
        'contractual', above['pre_amortisation']['contractual_collateral'], above['pre_amortisation']['contractual_oc']['ratio_pct'],
    )
    print(
        'ALDERGATE_AMORT_BUYER_CREDIT',
        'face', bc['post_interim_amortisation']['deliverable_face'],
        'settle_cash', bc['post_interim_amortisation']['settlement_cash'],
        'resid_cash', bc['post_interim_amortisation']['residual_cash'],
        'gross_par', bc['post_interim_amortisation']['gross_par_collateral'],
        'contractual', bc['post_interim_amortisation']['contractual_collateral'],
        'oc', bc['post_interim_amortisation']['contractual_oc']['ratio'],
        bc['post_interim_amortisation']['contractual_oc']['ratio_pct'],
    )
    print(
        'ALDERGATE_AMORT_PAR_REDUCTION',
        'face', pr['post_interim_amortisation']['deliverable_face'],
        'settle_cash', pr['post_interim_amortisation']['settlement_cash'],
        'resid_cash', pr['post_interim_amortisation']['residual_cash'],
        'gross_par', pr['post_interim_amortisation']['gross_par_collateral'],
        'contractual', pr['post_interim_amortisation']['contractual_collateral'],
        'oc', pr['post_interim_amortisation']['contractual_oc']['ratio'],
        pr['post_interim_amortisation']['contractual_oc']['ratio_pct'],
    )
    diff = bc['post_interim_amortisation']['contractual_collateral'] - pr['post_interim_amortisation']['contractual_collateral']
    print('RULE_DIFFERENCE_GBP', diff, 'BREAKEVEN_PD_82', bc['breakeven_pd_simple']['exact'], bc['breakeven_pd_simple']['pct'])


if __name__ == '__main__':
    run()
