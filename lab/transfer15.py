"""Chapter 15 transfer case: Severn Bridge CLO (GBP 100m, 78m Senior / 10m Mezz / 12m Equity).

Changed structural parameters relative to North Quay 1:
  - Currency          : GBP (vs USD)
  - Senior (Class A)  : GBP 78,000,000 (vs 80,000,000)
  - Mezzanine (Class B): GBP 10,000,000
  - Equity            : GBP 12,000,000 (vs 10,000,000) -> opening OC = 100/88 = 113.6364%
  - Combined OC trigger: 110.00% inclusive (vs 108.00%)
  - Contractual lag   : 6 quarters (vs 4 quarters)
"""
from fractions import Fraction as F
from stress15 import compare_lags, compare_timing, correlation_analysis, run_waterfall

SEVERN_BRIDGE_TERMS = {
    "name": "Severn Bridge CLO",
    "currency": "GBP",
    "quarters": 8,
    "n_loans": 10,
    "loan_par": 10_000_000,
    "loan_coupon": F(2, 100),
    "reinvest_rate": F(2, 100),
    "carry_rate": F(40, 100),
    "recovery_rate": F(45, 100),
    "class_a_open": 78_000_000,
    "class_a_rate": F(125, 10_000),
    "class_b_open": 10_000_000,
    "class_b_rate": F(2, 100),
    "equity_open": 12_000_000,
    "senior_fee": 50_000,
    "oc_trigger": F(110, 100),
    "default_lag": 6,
}


def run_severn_bridge():
    timing_2def = compare_timing(terms=SEVERN_BRIDGE_TERMS, recovery_lag=6)
    timing_3def = {
        "early_q1_3def": run_waterfall({1: 3}, recovery_lag=6, terms=SEVERN_BRIDGE_TERMS),
        "late_q7_3def": run_waterfall({7: 3}, recovery_lag=6, terms=SEVERN_BRIDGE_TERMS),
    }
    lags_2def = compare_lags(default_count=2, default_q=1, lags=(0, 6, 8), terms=SEVERN_BRIDGE_TERMS)
    corr = correlation_analysis(sector_shock=F(3, 50), marginal_p=F(1, 10), recovery_rate=F(45, 100), terms=SEVERN_BRIDGE_TERMS)
    return {
        "terms": {
            "name": SEVERN_BRIDGE_TERMS["name"],
            "currency": SEVERN_BRIDGE_TERMS["currency"],
            "class_a_open": SEVERN_BRIDGE_TERMS["class_a_open"],
            "class_b_open": SEVERN_BRIDGE_TERMS["class_b_open"],
            "equity_open": SEVERN_BRIDGE_TERMS["equity_open"],
            "opening_oc_pct": round(float(F(100_000_000, 88_000_000) * 100), 4),
            "oc_trigger_pct": 110.0,
            "default_lag": 6,
        },
        "timing_2def": timing_2def,
        "timing_3def": timing_3def,
        "lags_2def": lags_2def,
        "correlation": corr,
    }


def format_transfer_report(res):
    t = res["terms"]
    lines = [
        f"=== CHAPTER 15 TRANSFER CASE: {t['name']} ({t['currency']} 100m) ===",
        f"Structure: Senior {t['currency']} 78m / Mezz 10m / Equity 12m | Opening OC {t['opening_oc_pct']:.2f}% | Trigger {t['oc_trigger_pct']:.2f}% | Lag {t['default_lag']}q",
        "",
        "1. TIMING COMPARISON — 2 DEFAULTS (GBP 20m par, 6q lag)",
    ]
    for name in ("clean", "early_q1", "mid_q4", "late_q7"):
        r = res["timing_2def"][name]
        s = r["summary"]
        lines.append(
            f"  {name:14s} | breaches={r['breach_quarters']} | div={s['total_diversion_usd']:10,.2f} "
            f"| eq_int={s['eq_interim_cash_usd']:10,.2f} | eq_term={s['eq_terminal_cash_usd']:10,.2f} "
            f"| eq_tot={s['eq_total_cash_usd']:10,.2f} | B_loss={s['b_principal_loss_usd']:,.2f}"
        )
    lines.append("")
    lines.append("2. TIMING COMPARISON — 3 DEFAULTS (GBP 30m par, 16.5m loss > 12m Equity, 6q lag)")
    for name in ("early_q1_3def", "late_q7_3def"):
        r = res["timing_3def"][name]
        s = r["summary"]
        lines.append(
            f"  {name:14s} | breaches={r['breach_quarters']} | div={s['total_diversion_usd']:10,.2f} "
            f"| eq_int={s['eq_interim_cash_usd']:10,.2f} | eq_term={s['eq_terminal_cash_usd']:10,.2f} "
            f"| eq_tot={s['eq_total_cash_usd']:10,.2f} | B_loss={s['b_principal_loss_usd']:,.2f}"
        )
    lines.append("")
    lines.append("3. RECOVERY LAG COMPARISON — 2 DEFAULTS AT Q1 (0q vs 6q contractual vs 8q)")
    for lag in (0, 6, 8):
        r = res["lags_2def"][f"lag_{lag}"]
        s = r["summary"]
        lines.append(
            f"  lag_{lag:1d}          | breaches={r['breach_quarters']} | div={s['total_diversion_usd']:10,.2f} "
            f"| eq_tot={s['eq_total_cash_usd']:10,.2f} | A_pre={s['a_closing_pre_term_usd']:13,.2f}"
        )
    lines.append("")
    lines.append("4. CORRELATION IMPACT ON 78/10/12 TRANCHING (p=10%, 45% recovery)")
    c = res["correlation"]
    for key in ("independent", "clustered"):
        m = c[key]
        lines.append(
            f"  {m['model']:17s} | E[Loss]={m['expected_portfolio_loss_usd']:10,.2f} "
            f"| P(OC<110%, k>={m['oc_breach_min_k']})={m['p_oc_breach_pct']:7.4f}% "
            f"| P(Mezz loss, k>={m['b_loss_min_k']})={m['p_b_loss_pct']:7.4f}% "
            f"| P(Senior loss, k>={m['a_loss_min_k']})={m['p_a_loss_pct']:7.4f}% "
            f"| EL_Eq={m['expected_loss_equity_usd']:10,.2f} | EL_B={m['expected_loss_class_b_usd']:10,.2f} "
            f"| EL_A={m['expected_loss_class_a_usd']:10,.2f}"
        )
    return "\n".join(lines)


if __name__ == "__main__":
    print(format_transfer_report(run_severn_bridge()))
