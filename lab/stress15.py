"""Chapter 15 multi-period stress waterfall, exact correlation engine, and stochastic preview.

Standard-library Python with exact Fraction arithmetic. Approved S15 fixtures only.
"""
import csv
import json
import math
import sys
from fractions import Fraction as F
from pathlib import Path

NORTH_QUAY_TERMS = {
    "name": "North Quay 1 (S15)",
    "currency": "USD",
    "quarters": 8,
    "n_loans": 10,
    "loan_par": 10_000_000,
    "loan_coupon": F(2, 100),
    "reinvest_rate": F(2, 100),
    "carry_rate": F(40, 100),
    "recovery_rate": F(45, 100),
    "class_a_open": 80_000_000,
    "class_a_rate": F(125, 10_000),
    "class_b_open": 10_000_000,
    "class_b_rate": F(2, 100),
    "equity_open": 10_000_000,
    "senior_fee": 50_000,
    "oc_trigger": F(108, 100),
    "default_lag": 4,
}


def _int_field(val, name):
    if not isinstance(val, str) or not val.isascii() or not val.isdigit():
        raise ValueError(f"invalid integer for {name}: {val!r}")
    return int(val)


def load(folder=None):
    """Load and validate lab/s15/pool.csv and lab/s15/scenarios.csv."""
    root = Path(folder) if folder is not None else Path(__file__).parent / "s15"
    with (root / "pool.csv").open(newline="") as f:
        pool = list(csv.DictReader(f))
    with (root / "scenarios.csv").open(newline="") as f:
        scenarios = list(csv.DictReader(f))
    if len(pool) != 10:
        raise ValueError("pool must contain exactly 10 loans")
    ids = set()
    total_par = 0
    for row in pool:
        lid = row["id"]
        if lid in ids:
            raise ValueError(f"duplicate loan id: {lid}")
        ids.add(lid)
        par = _int_field(row["par"], "par")
        _int_field(row["coupon_bps"], "coupon_bps")
        carry = _int_field(row["carry_pct"], "carry_pct")
        rec = _int_field(row["recovery_pct"], "recovery_pct")
        pd = _int_field(row["marginal_pd_pct"], "marginal_pd_pct")
        if par <= 0 or carry > 100 or rec > 100 or pd > 100:
            raise ValueError("out-of-range loan field")
        total_par += par
    if total_par != 100_000_000:
        raise ValueError("pool par must sum to 100,000,000")
    return pool, scenarios


def _fstr(x):
    return str(x)


def _usd(x):
    return round(float(x), 2)


def _pct(x):
    return round(float(x * 100), 4)


def run_waterfall(default_schedule=None, recovery_lag=None, terms=None, reinvest_rate=None):
    """Execute exact multi-period stress waterfall over Q1..Q8 with terminal settlement.

    default_schedule: dict mapping quarter (1..quarters) -> integer number of defaulting loans.
    recovery_lag: integer quarters between default quarter and arrival of 45% recovery cash (0 = immediate).
    """
    cfg = dict(NORTH_QUAY_TERMS)
    if terms is not None:
        cfg.update(terms)
    lag = cfg["default_lag"] if recovery_lag is None else recovery_lag
    if type(lag) is not int or lag < 0:
        raise ValueError("recovery_lag must be a non-negative integer")
    reinv = cfg["reinvest_rate"] if reinvest_rate is None else F(reinvest_rate)
    if reinv < 0:
        raise ValueError("reinvest_rate must be non-negative")

    sched = {} if default_schedule is None else dict(default_schedule)
    quarters = cfg["quarters"]
    n_loans = cfg["n_loans"]
    loan_par = F(cfg["loan_par"])
    loan_coupon = F(cfg["loan_coupon"])
    carry_rate = F(cfg["carry_rate"])
    rec_rate = F(cfg["recovery_rate"])
    a_rate = F(cfg["class_a_rate"])
    b_rate = F(cfg["class_b_rate"])
    fee_cap = F(cfg["senior_fee"])
    oc_trigger = F(cfg["oc_trigger"])

    total_defaults = 0
    for q, count in sched.items():
        if type(q) is not int or not (1 <= q <= quarters):
            raise ValueError(f"default quarter out of range: {q!r}")
        if type(count) is not int or count < 0:
            raise ValueError(f"default count invalid: {count!r}")
        total_defaults += count
    if total_defaults > n_loans:
        raise ValueError("cumulative defaults exceed pool loan count")

    perf_par = F(n_loans) * loan_par
    a_bal = F(cfg["class_a_open"])
    b_bal = F(cfg["class_b_open"])
    prin_cash = F(0)
    workouts = []  # list of (arrival_quarter, defaulted_par)

    a_int_tot = F(0)
    a_prin_tot = F(0)
    b_int_tot = F(0)
    b_prin_tot = F(0)
    eq_int_tot = F(0)
    fee_tot = F(0)
    div_tot = F(0)
    int_in_tot = F(0)
    breach_qs = []
    quarter_rows = []

    for q in range(1, quarters + 1):
        d_count = sched.get(q, 0)
        d_par = F(d_count) * loan_par
        perf_par -= d_par

        recovery_arrived = F(0)
        if d_par > 0:
            if lag == 0:
                recovery_arrived += d_par * rec_rate
            else:
                workouts.append((q + lag, d_par))

        still_in_workout = []
        for arr_q, w_par in workouts:
            if arr_q == q:
                recovery_arrived += w_par * rec_rate
            else:
                still_in_workout.append((arr_q, w_par))
        workouts = still_in_workout
        prin_cash += recovery_arrived

        workout_par = sum((w for _, w in workouts), F(0))
        workout_carry = workout_par * carry_rate
        adj_coll = perf_par + workout_carry + prin_cash
        a_open_q = a_bal
        b_open_q = b_bal
        debt = a_open_q + b_open_q
        oc_ratio = adj_coll / debt if debt > 0 else F(999, 1)
        breach = oc_ratio < oc_trigger
        if breach:
            breach_qs.append(q)

        # Interest collections: performing loans + reinvested recovered principal cash
        interest_in = perf_par * loan_coupon + prin_cash * reinv
        int_in_tot += interest_in
        rem = interest_in

        fee_paid = min(rem, fee_cap)
        rem -= fee_paid
        fee_tot += fee_paid

        a_due = a_open_q * a_rate
        a_int = min(rem, a_due)
        rem -= a_int
        a_int_tot += a_int

        b_due = b_open_q * b_rate
        b_int = min(rem, b_due)
        rem -= b_int
        b_int_tot += b_int

        div_a = F(0)
        div_b = F(0)
        eq_int = F(0)
        if breach and rem > 0:
            div_a = min(rem, a_bal)
            a_bal -= div_a
            a_prin_tot += div_a
            rem -= div_a
            if rem > 0 and b_bal > 0:
                div_b = min(rem, b_bal)
                b_bal -= div_b
                b_prin_tot += div_b
                rem -= div_b
            div_tot += div_a + div_b
            eq_int = rem
            eq_int_tot += eq_int
            rem = F(0)
        else:
            eq_int = rem
            eq_int_tot += eq_int
            rem = F(0)

        conserved = (interest_in == fee_paid + a_int + b_int + div_a + div_b + eq_int)
        if not conserved:
            raise AssertionError(f"quarter {q} interest conservation failed")

        quarter_rows.append(
            {
                "quarter": q,
                "defaults_count": d_count,
                "performing_par": _fstr(perf_par),
                "workout_par": _fstr(workout_par),
                "workout_carry": _fstr(workout_carry),
                "recovery_arrived": _fstr(recovery_arrived),
                "principal_cash": _fstr(prin_cash),
                "adjusted_collateral": _fstr(adj_coll),
                "a_opening": _fstr(a_open_q),
                "b_opening": _fstr(b_open_q),
                "total_debt": _fstr(debt),
                "oc_ratio": _fstr(oc_ratio),
                "oc_pct": _pct(oc_ratio),
                "oc_breach": breach,
                "interest_in": _fstr(interest_in),
                "interest_in_usd": _usd(interest_in),
                "senior_fee": _fstr(fee_paid),
                "a_interest": _fstr(a_int),
                "b_interest": _fstr(b_int),
                "diverted_to_a": _fstr(div_a),
                "diverted_to_a_usd": _usd(div_a),
                "diverted_to_b": _fstr(div_b),
                "equity_interest": _fstr(eq_int),
                "equity_interest_usd": _usd(eq_int),
                "a_closing": _fstr(a_bal),
                "a_closing_usd": _usd(a_bal),
                "b_closing": _fstr(b_bal),
                "interest_conserved": conserved,
            }
        )

    # Terminal Q8 liquidation: surviving par at 100%, principal cash at 100%, pending workouts at 45%
    pending_workout_par = sum((w for _, w in workouts), F(0))
    terminal_pool = perf_par + prin_cash + pending_workout_par * rec_rate
    rem_p = terminal_pool

    a_term = min(rem_p, a_bal)
    rem_p -= a_term
    a_loss = a_bal - a_term
    a_prin_tot += a_term

    b_term = min(rem_p, b_bal)
    rem_p -= b_term
    b_loss = b_bal - b_term
    b_prin_tot += b_term

    eq_term = rem_p
    eq_tot = eq_int_tot + eq_term

    # Global conservation: all cash generated by pool == all cash distributed to fees + A + B + Equity
    total_cash_in = int_in_tot + terminal_pool
    total_cash_out = fee_tot + (a_int_tot + a_prin_tot) + (b_int_tot + b_prin_tot) + eq_tot
    if total_cash_in != total_cash_out:
        raise AssertionError("lifetime cash conservation failed")

    return {
        "deal": cfg["name"],
        "currency": cfg["currency"],
        "recovery_lag": lag,
        "default_schedule": {str(k): v for k, v in sorted(sched.items())},
        "total_defaults": total_defaults,
        "breach_quarters": breach_qs,
        "breach_count": len(breach_qs),
        "quarters": quarter_rows,
        "summary": {
            "total_interest_in": _fstr(int_in_tot),
            "total_interest_in_usd": _usd(int_in_tot),
            "total_fees": _fstr(fee_tot),
            "total_diversion": _fstr(div_tot),
            "total_diversion_usd": _usd(div_tot),
            "a_closing_pre_term": _fstr(a_bal),
            "a_closing_pre_term_usd": _usd(a_bal),
            "b_closing_pre_term": _fstr(b_bal),
            "terminal_pool": _fstr(terminal_pool),
            "a_total_interest": _fstr(a_int_tot),
            "a_total_principal": _fstr(a_prin_tot),
            "a_total_cash": _fstr(a_int_tot + a_prin_tot),
            "a_total_cash_usd": _usd(a_int_tot + a_prin_tot),
            "a_principal_loss": _fstr(a_loss),
            "a_principal_loss_usd": _usd(a_loss),
            "b_total_interest": _fstr(b_int_tot),
            "b_total_principal": _fstr(b_prin_tot),
            "b_total_cash": _fstr(b_int_tot + b_prin_tot),
            "b_total_cash_usd": _usd(b_int_tot + b_prin_tot),
            "b_principal_loss": _fstr(b_loss),
            "b_principal_loss_usd": _usd(b_loss),
            "eq_interim_cash": _fstr(eq_int_tot),
            "eq_interim_cash_usd": _usd(eq_int_tot),
            "eq_terminal_cash": _fstr(eq_term),
            "eq_terminal_cash_usd": _usd(eq_term),
            "eq_total_cash": _fstr(eq_tot),
            "eq_total_cash_usd": _usd(eq_tot),
            "total_cash_in": _fstr(total_cash_in),
            "total_cash_out": _fstr(total_cash_out),
            "lifetime_conserved": total_cash_in == total_cash_out,
        },
    }


def compare_timing(terms=None, recovery_lag=None):
    """Compare Clean vs Early (Q1) vs Mid (Q4) vs Late (Q7) for identical 2-loan defaults."""
    cases = [
        ("clean", {}),
        ("early_q1", {1: 2}),
        ("mid_q4", {4: 2}),
        ("late_q7", {7: 2}),
    ]
    return {name: run_waterfall(sched, recovery_lag=recovery_lag, terms=terms) for name, sched in cases}


def compare_lags(default_count=2, default_q=1, lags=(0, 4, 8), terms=None):
    """Compare recovery lags (default: 0, 4, 8 quarters) on an identical default shock."""
    return {
        f"lag_{lag}": run_waterfall({default_q: default_count}, recovery_lag=lag, terms=terms)
        for lag in lags
    }


def correlation_analysis(sector_shock=F(3, 50), marginal_p=F(1, 10), recovery_rate=F(45, 100), terms=None):
    """Exact discrete state-space comparison: Independent vs 2-Sector Clustered Block Correlation.

    Two independent 5-loan sectors (Sector A: L01-L05, Sector B: L06-L10).
    Within each sector, with probability `sector_shock` all 5 loans default jointly;
    otherwise each loan defaults independently with idiosyncratic probability
    `p_id = (marginal_p - sector_shock) / (1 - sector_shock)`, preserving exact marginal `marginal_p`.
    """
    cfg = dict(NORTH_QUAY_TERMS)
    if terms is not None:
        cfg.update(terms)
    p = F(marginal_p)
    s = F(sector_shock)
    if not (F(0) <= s <= p <= F(1)):
        raise ValueError("require 0 <= sector_shock <= marginal_p <= 1")
    rec = F(recovery_rate)
    loan_par = F(cfg["loan_par"])
    loss_per_default = loan_par * (F(1) - rec)
    eq_sub = F(cfg["equity_open"])
    b_size = F(cfg["class_b_open"])
    a_size = F(cfg["class_a_open"])
    ab_debt = a_size + b_size
    oc_trigger = F(cfg["oc_trigger"])
    carry_rate = F(cfg["carry_rate"])
    open_par = F(cfg["n_loans"]) * loan_par

    def summarize_dist(dist, model_name, p_id, rho_within):
        if sum(dist) != F(1):
            raise AssertionError("probabilities do not sum to 1")
        exp_k = sum(F(k) * dist[k] for k in range(11))
        exp_loss = exp_k * loss_per_default

        # Static OC breach threshold (at 40% workout carry on k defaults)
        oc_breach_ks = [k for k in range(11) if (open_par - F(k) * loan_par * (F(1) - carry_rate)) / ab_debt < oc_trigger]
        b_loss_ks = [k for k in range(11) if F(k) * loss_per_default > eq_sub]
        a_loss_ks = [k for k in range(11) if F(k) * loss_per_default > eq_sub + b_size]

        p_zero = dist[0]
        p_oc_breach = sum((dist[k] for k in oc_breach_ks), F(0))
        p_b_loss = sum((dist[k] for k in b_loss_ks), F(0))
        p_a_loss = sum((dist[k] for k in a_loss_ks), F(0))
        p_ge_5 = sum(dist[5:], F(0))

        el_eq = sum(min(eq_sub, F(k) * loss_per_default) * dist[k] for k in range(11))
        el_b = sum(min(b_size, max(F(0), F(k) * loss_per_default - eq_sub)) * dist[k] for k in range(11))
        el_a = sum(min(a_size, max(F(0), F(k) * loss_per_default - eq_sub - b_size)) * dist[k] for k in range(11))
        if el_eq + el_b + el_a != exp_loss:
            raise AssertionError("expected tranche loss conservation failed")

        return {
            "model": model_name,
            "marginal_p": _fstr(p),
            "sector_shock": _fstr(F(0) if model_name == "independent" else s),
            "idiosyncratic_p": _fstr(p_id),
            "within_sector_rho": _fstr(rho_within),
            "within_sector_rho_float": round(float(rho_within), 6),
            "expected_defaults": _fstr(exp_k),
            "expected_portfolio_loss": _fstr(exp_loss),
            "expected_portfolio_loss_usd": _usd(exp_loss),
            "oc_breach_min_k": min(oc_breach_ks) if oc_breach_ks else None,
            "b_loss_min_k": min(b_loss_ks) if b_loss_ks else None,
            "a_loss_min_k": min(a_loss_ks) if a_loss_ks else None,
            "p_zero_defaults": _fstr(p_zero),
            "p_zero_defaults_pct": _pct(p_zero),
            "p_oc_breach": _fstr(p_oc_breach),
            "p_oc_breach_pct": _pct(p_oc_breach),
            "p_b_loss": _fstr(p_b_loss),
            "p_b_loss_pct": _pct(p_b_loss),
            "p_a_loss": _fstr(p_a_loss),
            "p_a_loss_pct": _pct(p_a_loss),
            "p_ge_5_defaults": _fstr(p_ge_5),
            "p_ge_5_defaults_pct": _pct(p_ge_5),
            "expected_loss_equity": _fstr(el_eq),
            "expected_loss_equity_usd": _usd(el_eq),
            "expected_loss_class_b": _fstr(el_b),
            "expected_loss_class_b_usd": _usd(el_b),
            "expected_loss_class_a": _fstr(el_a),
            "expected_loss_class_a_usd": _usd(el_a),
            "distribution": [
                {"k": k, "prob": _fstr(dist[k]), "prob_pct": _pct(dist[k]), "tail_pct": _pct(sum(dist[k:], F(0)))}
                for k in range(11)
            ],
        }

    # 1. Independent Binomial(10, p)
    ind_dist = [F(math.comb(10, k)) * (p ** k) * ((F(1) - p) ** (10 - k)) for k in range(11)]

    # 2. Clustered 2-sector block correlation (two independent 5-loan sectors)
    p_id = (p - s) / (F(1) - s) if s < F(1) else F(0)
    block5 = [F(0)] * 6
    for k in range(6):
        block5[k] += (F(1) - s) * F(math.comb(5, k)) * (p_id ** k) * ((F(1) - p_id) ** (5 - k))
    block5[5] += s
    clu_dist = [F(0)] * 11
    for i in range(6):
        for j in range(6):
            clu_dist[i + j] += block5[i] * block5[j]

    p11 = s + (F(1) - s) * (p_id ** 2)
    rho_within = (p11 - p * p) / (p * (F(1) - p))

    ind = summarize_dist(ind_dist, "independent", p, F(0))
    clu = summarize_dist(clu_dist, "clustered_2sector", p_id, rho_within)

    return {
        "independent": ind,
        "clustered": clu,
        "expected_loss_identical": ind["expected_portfolio_loss"] == clu["expected_portfolio_loss"],
        "class_a_impairment_ratio": round(float(F(clu["p_a_loss"]) / F(ind["p_a_loss"])), 4),
        "class_a_expected_loss_ratio": round(float(F(clu["expected_loss_class_a"]) / F(ind["expected_loss_class_a"])), 4),
    }


def stochastic_preview():
    """Two-payment-date stochastic allocation preview (PD1 -> State {G, S} -> PD2 -> Terminal).

    Models scheduled paydowns (10m at PD2), downgrades (B- Spread haircut to 80% OC carry / 85% exit in Stress),
    and delayed recoveries (10m default in Stress: 40% OC carry, 45% delayed terminal recovery).
    Compares:
      1. Pre-committed fixed policies (naive Spread/Spread and optimal fixed Cash/Buy_Defensive)
      2. Optimal state-contingent policy (causal dynamic program)
      3. Impossible perfect-foresight upper bound (clairvoyant hindsight benchmark)
    """
    p_good = F(3, 4)
    p_stress = F(1, 4)
    a1_choices = ("Spread", "Quality", "Cash")
    a2_choices = ("Buy_Spread", "Buy_Defensive", "Paydown_A")

    def eval_path(a1, a2, state):
        perf_par = F(90_000_000)
        a_bal = F(80_000_000)
        b_bal = F(10_000_000)
        cash = F(10_000_000)
        fee = F(50_000)
        a_rate = F(125, 10_000)
        b_rate = F(2, 100)
        oc_trig = F(108, 100)

        spread1 = F(0)
        qual1 = F(0)
        if a1 == "Spread":
            spread1 = cash
            cash = F(0)
        elif a1 == "Quality":
            qual1 = cash
            cash = F(0)

        int1 = perf_par * F(2, 100) + spread1 * F(25, 1000) + qual1 * F(175, 10_000) + cash * F(75, 10_000)
        eq1 = int1 - fee - a_bal * a_rate - b_bal * b_rate

        # Scheduled 10m paydown at PD2
        perf_par -= F(10_000_000)
        cash += F(10_000_000)

        workout_par = F(0)
        s_carry = F(1)
        s_term = F(1)
        if state == "Stress":
            perf_par -= F(10_000_000)
            workout_par = F(10_000_000)
            s_carry = F(80, 100)
            s_term = F(85, 100)

        spread2 = F(0)
        def2 = F(0)
        if a2 == "Buy_Spread":
            spread2 = cash
            cash = F(0)
        elif a2 == "Buy_Defensive":
            def2 = cash if state == "Good" else cash * F(5, 4)
            cash = F(0)
        elif a2 == "Paydown_A":
            pay = min(cash, a_bal)
            a_bal -= pay
            cash -= pay

        adj2 = perf_par + (spread1 + spread2) * s_carry + qual1 + def2 + cash + workout_par * F(40, 100)
        oc2 = adj2 / (a_bal + b_bal)
        breach2 = oc2 < oc_trig

        int2 = (
            perf_par * F(2, 100)
            + (spread1 + spread2) * F(25, 1000)
            + (qual1 + def2) * F(175, 10_000)
            + cash * F(75, 10_000)
        )
        rem2 = int2 - fee - a_bal * a_rate - b_bal * b_rate
        div2 = F(0)
        if breach2 and rem2 > 0:
            div2 = min(rem2, a_bal)
            a_bal -= div2
            eq2 = rem2 - div2
        else:
            eq2 = rem2

        term_pool = perf_par + (spread1 + spread2) * s_term + qual1 + def2 + cash + workout_par * F(45, 100)
        a_term = min(term_pool, a_bal)
        rem_t = term_pool - a_term
        b_term = min(rem_t, b_bal)
        rem_t -= b_term
        eq_term = rem_t
        eq_tot = eq1 + eq2 + eq_term
        return {
            "pd2_oc_pct": _pct(oc2),
            "pd2_breach": breach2,
            "pd2_diversion_usd": _usd(div2),
            "eq_pd1": _fstr(eq1),
            "eq_pd2": _fstr(eq2),
            "eq_terminal": _fstr(eq_term),
            "eq_total": _fstr(eq_tot),
            "eq_total_usd": _usd(eq_tot),
            "b_loss_usd": _usd(b_bal - b_term),
        }

    matrix = {}
    for a1 in a1_choices:
        for a2 in a2_choices:
            g = eval_path(a1, a2, "Good")
            s = eval_path(a1, a2, "Stress")
            ev = p_good * F(g["eq_total"]) + p_stress * F(s["eq_total"])
            matrix[f"{a1}|{a2}"] = {
                "a1": a1,
                "a2": a2,
                "good": g,
                "stress": s,
                "expected_equity": _fstr(ev),
                "expected_equity_usd": _usd(ev),
            }

    naive_fixed = matrix["Spread|Buy_Spread"]
    best_fixed_key = max(matrix, key=lambda k: F(matrix[k]["expected_equity"]))
    best_fixed = matrix[best_fixed_key]

    # Optimal state-contingent (causal): pick a1 first, then optimal a2(state)
    best_cont = None
    for a1 in a1_choices:
        a2_g = max(a2_choices, key=lambda a2: F(matrix[f"{a1}|{a2}"]["good"]["eq_total"]))
        a2_s = max(a2_choices, key=lambda a2: F(matrix[f"{a1}|{a2}"]["stress"]["eq_total"]))
        val_g = F(matrix[f"{a1}|{a2_g}"]["good"]["eq_total"])
        val_s = F(matrix[f"{a1}|{a2_s}"]["stress"]["eq_total"])
        ev = p_good * val_g + p_stress * val_s
        if best_cont is None or ev > F(best_cont["expected_equity"]):
            best_cont = {
                "a1": a1,
                "a2_good": a2_g,
                "a2_stress": a2_s,
                "good_eq_usd": _usd(val_g),
                "stress_eq_usd": _usd(val_s),
                "stress_oc_pct": matrix[f"{a1}|{a2_s}"]["stress"]["pd2_oc_pct"],
                "stress_breach": matrix[f"{a1}|{a2_s}"]["stress"]["pd2_breach"],
                "expected_equity": _fstr(ev),
                "expected_equity_usd": _usd(ev),
            }

    # Impossible perfect foresight (non-causal upper bound)
    best_g_key = max(matrix, key=lambda k: F(matrix[k]["good"]["eq_total"]))
    best_s_key = max(matrix, key=lambda k: F(matrix[k]["stress"]["eq_total"]))
    pf_g = F(matrix[best_g_key]["good"]["eq_total"])
    pf_s = F(matrix[best_s_key]["stress"]["eq_total"])
    pf_ev = p_good * pf_g + p_stress * pf_s

    val_flex = F(best_cont["expected_equity"]) - F(best_fixed["expected_equity"])
    val_flex_vs_naive = F(best_cont["expected_equity"]) - F(naive_fixed["expected_equity"])
    evpi = pf_ev - F(best_cont["expected_equity"])

    return {
        "probabilities": {"Good": _fstr(p_good), "Stress": _fstr(p_stress)},
        "matrix": matrix,
        "naive_fixed": {
            "policy": ["Spread", "Buy_Spread"],
            "expected_equity": naive_fixed["expected_equity"],
            "expected_equity_usd": naive_fixed["expected_equity_usd"],
        },
        "best_fixed": {
            "policy": [best_fixed["a1"], best_fixed["a2"]],
            "expected_equity": best_fixed["expected_equity"],
            "expected_equity_usd": best_fixed["expected_equity_usd"],
        },
        "optimal_state_contingent": best_cont,
        "perfect_foresight_upper_bound": {
            "good_policy": [matrix[best_g_key]["a1"], matrix[best_g_key]["a2"]],
            "stress_policy": [matrix[best_s_key]["a1"], matrix[best_s_key]["a2"]],
            "good_eq_usd": _usd(pf_g),
            "stress_eq_usd": _usd(pf_s),
            "expected_equity": _fstr(pf_ev),
            "expected_equity_usd": _usd(pf_ev),
        },
        "value_of_state_contingency": _fstr(val_flex),
        "value_of_state_contingency_usd": _usd(val_flex),
        "value_vs_naive_fixed": _fstr(val_flex_vs_naive),
        "value_vs_naive_fixed_usd": _usd(val_flex_vs_naive),
        "evpi_hindsight_gap": _fstr(evpi),
        "evpi_hindsight_gap_usd": _usd(evpi),
    }


def run_scenarios_table(folder=None):
    """Run every scenario listed in lab/s15/scenarios.csv."""
    _, scenarios = load(folder)
    out = {}
    for row in scenarios:
        name = row["scenario"]
        dq = _int_field(row["default_q"], "default_q")
        dc = _int_field(row["default_count"], "default_count")
        lag = _int_field(row["recovery_lag_q"], "recovery_lag_q")
        reinv_bps = _int_field(row["reinvest_bps"], "reinvest_bps")
        sched = {} if dc == 0 else {dq: dc}
        out[name] = run_waterfall(sched, recovery_lag=lag, reinvest_rate=F(reinv_bps, 10_000))
    return out


def full_report():
    return {
        "timing_comparison": compare_timing(),
        "lag_comparison_2def": compare_lags(default_count=2, default_q=1, lags=(0, 4, 8)),
        "lag_comparison_1def": compare_lags(default_count=1, default_q=1, lags=(0, 4, 8)),
        "correlation": correlation_analysis(),
        "stochastic_preview": stochastic_preview(),
        "scenarios": {k: v["summary"] for k, v in run_scenarios_table().items()},
    }


def format_text_report(rep):
    lines = ["=== CHAPTER 15 STRESS LAB: NORTH QUAY 1 (S15) ===", ""]
    lines.append("1. DEFAULT TIMING COMPARISON (2 defaults = 20m par, 4q lag, 45% recovery)")
    for name in ("clean", "early_q1", "mid_q4", "late_q7"):
        r = rep["timing_comparison"][name]
        s = r["summary"]
        lines.append(
            f"  {name:9s} | breaches={r['breach_quarters']} | div={s['total_diversion_usd']:10,.2f} "
            f"| eq_int={s['eq_interim_cash_usd']:10,.2f} | eq_term={s['eq_terminal_cash_usd']:10,.2f} "
            f"| eq_tot={s['eq_total_cash_usd']:10,.2f} | A_pre={s['a_closing_pre_term_usd']:13,.2f} "
            f"| B_loss={s['b_principal_loss_usd']:,.2f}"
        )
    lines.append("")
    lines.append("2. RECOVERY LAG COMPARISON (2 defaults in Q1)")
    for lag in (0, 4, 8):
        r = rep["lag_comparison_2def"][f"lag_{lag}"]
        s = r["summary"]
        lines.append(
            f"  lag_{lag}     | breaches={r['breach_quarters']} | div={s['total_diversion_usd']:10,.2f} "
            f"| eq_tot={s['eq_total_cash_usd']:10,.2f} | A_pre={s['a_closing_pre_term_usd']:13,.2f}"
        )
    lines.append("")
    lines.append("3. RECOVERY LAG COMPARISON (1 default in Q1 - breach duration & cure quarter)")
    for lag in (0, 4, 8):
        r = rep["lag_comparison_1def"][f"lag_{lag}"]
        s = r["summary"]
        lines.append(
            f"  lag_{lag}     | breaches={r['breach_quarters']} | div={s['total_diversion_usd']:10,.2f} "
            f"| eq_int={s['eq_interim_cash_usd']:10,.2f} | eq_tot={s['eq_total_cash_usd']:10,.2f}"
        )
    lines.append("")
    c = rep["correlation"]
    lines.append("4. EXACT DISCRETE STATE-SPACE CORRELATION (10 loans, p=10%, 45% recovery)")
    for key in ("independent", "clustered"):
        m = c[key]
        lines.append(
            f"  {m['model']:17s} | E[Loss]={m['expected_portfolio_loss_usd']:10,.2f} "
            f"| P(0)={m['p_zero_defaults_pct']:7.4f}% | P(OC breach)={m['p_oc_breach_pct']:7.4f}% "
            f"| P(B loss)={m['p_b_loss_pct']:7.4f}% | P(A loss)={m['p_a_loss_pct']:7.4f}% "
            f"| EL_Eq={m['expected_loss_equity_usd']:10,.2f} | EL_B={m['expected_loss_class_b_usd']:10,.2f} "
            f"| EL_A={m['expected_loss_class_a_usd']:10,.2f}"
        )
    lines.append("")
    sp = rep["stochastic_preview"]
    lines.append("5. TWO-PAYMENT-DATE STOCHASTIC ALLOCATION PREVIEW (PD1 -> {Good 75%, Stress 25%} -> PD2)")
    lines.append(f"  Naive Fixed (Spread, Buy_Spread)      : E[Eq] = {sp['naive_fixed']['expected_equity_usd']:11,.2f}")
    lines.append(
        f"  Best Fixed ({sp['best_fixed']['policy'][0]}, {sp['best_fixed']['policy'][1]})       : "
        f"E[Eq] = {sp['best_fixed']['expected_equity_usd']:11,.2f}"
    )
    sc = sp["optimal_state_contingent"]
    lines.append(
        f"  State-Contingent ({sc['a1']} -> G:{sc['a2_good']} / S:{sc['a2_stress']}): "
        f"E[Eq] = {sc['expected_equity_usd']:11,.2f} (+{sp['value_of_state_contingency_usd']:,.2f} vs best fixed)"
    )
    pf = sp["perfect_foresight_upper_bound"]
    lines.append(
        f"  Perfect Foresight (Impossible Upper)  : "
        f"E[Eq] = {pf['expected_equity_usd']:11,.2f} (+{sp['evpi_hindsight_gap_usd']:,.2f} EVPI gap)"
    )
    return "\n".join(lines)


if __name__ == "__main__":
    report = full_report()
    if "--json" in sys.argv:
        print(json.dumps(report, indent=2))
    else:
        print(format_text_report(report))
