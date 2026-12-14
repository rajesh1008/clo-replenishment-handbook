"""Completely independent exact Fraction / 1,024-state-space / waterfall oracle for Chapter 15.

Does NOT import stress15. Independently verifies:
  1. Quarter-by-quarter and lifetime cash conservation across all S15 timing & lag scenarios
  2. Closed-form geometric recursion check on Class A amortisation during continuous diversion
  3. Brute-force 2^10 = 1,024 binary loan-state enumeration for Independent vs 2-Sector Clustered models
  4. Exact per-loan marginal p = 1/10, exact within-sector correlation rho = 27/47, cross-sector rho = 0
  5. Exact expected loss invariance (USD 5,500,000) and tranche expected-loss conservation
"""
import math
from fractions import Fraction as F


def oracle_waterfall(
    defaults_by_q,
    lag=4,
    quarters=8,
    n_loans=10,
    loan_par=10_000_000,
    loan_coupon=F(2, 100),
    reinvest_rate=F(2, 100),
    carry_rate=F(40, 100),
    rec_rate=F(45, 100),
    a_open=80_000_000,
    a_rate=F(125, 10_000),
    b_open=10_000_000,
    b_rate=F(2, 100),
    fee=50_000,
    oc_trigger=F(108, 100),
):
    """Independent exact Fraction ledger verifying per-quarter and lifetime cash conservation."""
    live = F(n_loans * loan_par)
    cash = F(0)
    a = F(a_open)
    b = F(b_open)
    # Track pending workouts as dict {arrival_quarter: par}
    pending = {}
    breaches = []
    tot_in = F(0)
    tot_fees = F(0)
    tot_a_int = F(0)
    tot_a_prin = F(0)
    tot_b_int = F(0)
    tot_b_prin = F(0)
    tot_eq_int = F(0)
    tot_div = F(0)
    oc_history = []

    for q in range(1, quarters + 1):
        d = defaults_by_q.get(q, 0)
        if d:
            d_par = F(d * loan_par)
            live -= d_par
            if lag == 0:
                cash += d_par * rec_rate
            else:
                pending[q + lag] = pending.get(q + lag, F(0)) + d_par
        if q in pending:
            cash += pending.pop(q) * rec_rate

        in_workout = sum(pending.values(), F(0))
        num = live + in_workout * carry_rate + cash
        den = a + b
        oc = num / den
        oc_history.append(oc)
        is_breach = oc < oc_trigger
        if is_breach:
            breaches.append(q)

        inc = live * loan_coupon + cash * reinvest_rate
        tot_in += inc
        rem = inc
        f_paid = min(rem, F(fee))
        rem -= f_paid
        ai = min(rem, a * a_rate)
        rem -= ai
        bi = min(rem, b * b_rate)
        rem -= bi

        da = db = eq = F(0)
        if is_breach:
            da = min(rem, a)
            a -= da
            rem -= da
            db = min(rem, b)
            b -= db
            rem -= db
            eq = rem
        else:
            eq = rem

        # Strict per-quarter conservation assertion
        assert f_paid + ai + bi + da + db + eq == inc, f"Q{q} cash conservation violation"

        tot_fees += f_paid
        tot_a_int += ai
        tot_a_prin += da
        tot_b_int += bi
        tot_b_prin += db
        tot_eq_int += eq
        tot_div += da + db

    term_val = live + cash + sum(pending.values(), F(0)) * rec_rate
    rem_t = term_val
    a_t = min(rem_t, a)
    rem_t -= a_t
    a_loss = a - a_t
    b_t = min(rem_t, b)
    rem_t -= b_t
    b_loss = b - b_t
    eq_t = rem_t

    tot_a_prin += a_t
    tot_b_prin += b_t

    # Strict lifetime conservation assertion
    assert tot_in + term_val == tot_fees + tot_a_int + tot_a_prin + tot_b_int + tot_b_prin + tot_eq_int + eq_t

    return {
        "breaches": breaches,
        "oc_history": oc_history,
        "total_diversion": tot_div,
        "a_pre_term": a,
        "b_pre_term": b,
        "a_loss": a_loss,
        "b_loss": b_loss,
        "eq_interim": tot_eq_int,
        "eq_terminal": eq_t,
        "eq_total": tot_eq_int + eq_t,
        "a_total_cash": tot_a_int + tot_a_prin,
        "b_total_cash": tot_b_int + tot_b_prin,
    }


def oracle_closed_form_a_balance(a0, constant_net_excess, a_rate, periods):
    """Exact geometric closed form for Class A under continuous diversion with constant net excess.

    Since A_t = A_{t-1} - (E - r * A_{t-1}) = (1 + r) * A_{t-1} - E,
    solving the linear recurrence gives:
      A_n = (1 + r)^n * A_0 - E * ((1 + r)^n - 1) / r
    """
    factor = (F(1) + a_rate) ** periods
    return factor * a0 - constant_net_excess * (factor - F(1)) / a_rate


def oracle_enumerate_1024(sector_shock=F(0), marginal_p=F(1, 10), recovery_rate=F(45, 100)):
    """Brute-force exact enumeration over all 2^10 = 1,024 binary loan-default vectors.

    Sector A = bits 0..4, Sector B = bits 5..9.
    """
    p = F(marginal_p)
    s = F(sector_shock)
    p_id = (p - s) / (F(1) - s)

    def sector_vec_prob(mask5):
        k5 = mask5.bit_count()
        prob = (F(1) - s) * (p_id ** k5) * ((F(1) - p_id) ** (5 - k5))
        if mask5 == 0b11111:
            prob += s
        return prob

    dist_k = [F(0)] * 11
    loan_marginals = [F(0)] * 10
    pair_joint = [[F(0)] * 10 for _ in range(10)]
    total_prob = F(0)

    for state in range(1024):
        m_a = state & 0b11111
        m_b = (state >> 5) & 0b11111
        prob = sector_vec_prob(m_a) * sector_vec_prob(m_b)
        total_prob += prob
        k = state.bit_count()
        dist_k[k] += prob
        for i in range(10):
            if (state >> i) & 1:
                loan_marginals[i] += prob
                for j in range(i + 1, 10):
                    if (state >> j) & 1:
                        pair_joint[i][j] += prob

    assert total_prob == F(1), f"probabilities summed to {total_prob}"
    for i in range(10):
        assert loan_marginals[i] == p, f"loan {i} marginal {loan_marginals[i]} != {p}"

    # Verify pairwise correlations: same-sector vs cross-sector
    same_rhos = set()
    cross_rhos = set()
    var_p = p * (F(1) - p)
    for i in range(10):
        for j in range(i + 1, 10):
            rho = (pair_joint[i][j] - p * p) / var_p
            if (i < 5 and j < 5) or (i >= 5 and j >= 5):
                same_rhos.add(rho)
            else:
                cross_rhos.add(rho)
    assert len(same_rhos) == 1 and len(cross_rhos) == 1
    within_rho = next(iter(same_rhos))
    cross_rho = next(iter(cross_rhos))
    assert cross_rho == F(0)

    loss_unit = F(10_000_000) * (F(1) - F(recovery_rate))
    exp_k = sum(F(k) * dist_k[k] for k in range(11))
    exp_loss = exp_k * loss_unit
    assert exp_k == F(1) and exp_loss == F(5_500_000)

    el_eq = sum(min(F(10_000_000), F(k) * loss_unit) * dist_k[k] for k in range(11))
    el_b = sum(min(F(10_000_000), max(F(0), F(k) * loss_unit - F(10_000_000))) * dist_k[k] for k in range(11))
    el_a = sum(max(F(0), F(k) * loss_unit - F(20_000_000)) * dist_k[k] for k in range(11))
    assert el_eq + el_b + el_a == exp_loss

    return {
        "states_enumerated": 1024,
        "dist_k": dist_k,
        "marginal_p_verified": p,
        "within_sector_rho": within_rho,
        "cross_sector_rho": cross_rho,
        "expected_loss": exp_loss,
        "p_zero": dist_k[0],
        "p_ge_1": sum(dist_k[1:], F(0)),
        "p_ge_2": sum(dist_k[2:], F(0)),
        "p_ge_4": sum(dist_k[4:], F(0)),
        "p_ge_5": sum(dist_k[5:], F(0)),
        "el_eq": el_eq,
        "el_b": el_b,
        "el_a": el_a,
    }


def oracle_binomial_formula(n=10, p=F(1, 10)):
    return [F(math.comb(n, k)) * (p ** k) * ((F(1) - p) ** (n - k)) for k in range(n + 1)]


def run_oracle_checks():
    lines = ["=== CHAPTER 15 INDEPENDENT EXACT ORACLE (oracle15.py) ===", ""]

    # 1. Waterfall conservation & closed-form geometric check
    scenarios = [
        ("clean", {}, 4),
        ("early_q1", {1: 2}, 4),
        ("mid_q4", {4: 2}, 4),
        ("late_q7", {7: 2}, 4),
        ("lag_0_2def", {1: 2}, 0),
        ("lag_8_2def", {1: 2}, 8),
        ("single_q1_lag0", {1: 1}, 0),
        ("single_q1_lag4", {1: 1}, 4),
        ("single_q1_lag8", {1: 1}, 8),
    ]
    lines.append("1. WATERFALL CONSERVATION & EXACT OUTCOMES (all Q1-Q8 + terminal verified)")
    for name, sched, lag in scenarios:
        res = oracle_waterfall(sched, lag=lag)
        lines.append(
            f"  {name:15s} | breaches={res['breaches']} | div={float(res['total_diversion']):10,.2f} "
            f"| eq_tot={float(res['eq_total']):10,.2f} | b_loss={float(res['b_loss']):,.2f}"
        )

    # Closed-form verification on lag_8_2def (8 consecutive quarters with constant interest 1,600,000, net excess 1,350,000)
    a_cf_8 = oracle_closed_form_a_balance(F(80_000_000), F(1_350_000), F(125, 10_000), 8)
    lag8_res = oracle_waterfall({1: 2}, lag=8)
    assert a_cf_8 == lag8_res["a_pre_term"]
    # Closed-form verification on early_q1: first 4 quarters constant 1,350,000 net excess, then 4 quarters 1,530,000 net excess
    a_cf_q4 = oracle_closed_form_a_balance(F(80_000_000), F(1_350_000), F(125, 10_000), 4)
    a_cf_q8 = oracle_closed_form_a_balance(a_cf_q4, F(1_530_000), F(125, 10_000), 4)
    early_res = oracle_waterfall({1: 2}, lag=4)
    assert a_cf_q8 == early_res["a_pre_term"]
    lines.append(f"  Closed-form Class A check (lag_8 Q8)   : {float(a_cf_8):13,.2f} == exact ledger PASS")
    lines.append(f"  Closed-form Class A check (early_q1 Q8): {float(a_cf_q8):13,.2f} == exact ledger PASS")
    lines.append("")

    # 2. Brute-force 1,024-state enumeration vs exact Binomial formula
    ind = oracle_enumerate_1024(sector_shock=F(0))
    binom = oracle_binomial_formula(10, F(1, 10))
    assert ind["dist_k"] == binom
    clu = oracle_enumerate_1024(sector_shock=F(3, 50))
    assert ind["expected_loss"] == clu["expected_loss"] == F(5_500_000)

    lines.append("2. BRUTE-FORCE 1,024-STATE ENUMERATION VERIFICATION")
    for label, m in [("Independent (s=0)", ind), ("Clustered (s=3/50)", clu)]:
        lines.append(
            f"  {label:19s} | rho_in={str(m['within_sector_rho']):5s} | E[Loss]={int(m['expected_loss']):,} "
            f"| P(0)={float(m['p_zero']*100):7.4f}% | P(>=1)={float(m['p_ge_1']*100):7.4f}% "
            f"| P(>=2)={float(m['p_ge_2']*100):7.4f}% | P(>=4)={float(m['p_ge_4']*100):7.4f}% "
            f"| P(>=5)={float(m['p_ge_5']*100):7.4f}%"
        )
        lines.append(
            f"                      | EL_Eq={float(m['el_eq']):10,.2f} | EL_B={float(m['el_b']):10,.2f} "
            f"| EL_A={float(m['el_a']):10,.2f} | Sum={float(m['el_eq']+m['el_b']+m['el_a']):10,.2f}"
        )
    lines.append("")
    lines.append("ALL ORACLE CHECKS PASSED (1,024 states x 2 models, 9 waterfall runs, closed-form identities).")
    return "\n".join(lines)


if __name__ == "__main__":
    print(run_oracle_checks())
