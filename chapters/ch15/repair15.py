"""Chapter 15 repair lab: planted recovery-lag defect and guided repair.

Planted defect:
  `buggy_waterfall` credits 45% workout recovery cash immediately on the default quarter
  (0-quarter lag) instead of carrying the defaulted loan at 40% during the contractual
  4-quarter workout lag (Q1..Q4) and crediting 45% recovery cash only at Q5.

Consequence on a 1-loan Q1 default (North Quay 1, 108% OC trigger):
  - Buggy model falsely reports Q5 OC = 108.13% (>= 108.00% PASS), avoiding Q5 diversion
    and leaking USD 672,605.02 of excess interest to Equity in Q5 (USD 661,309.51 cumulative
    over-distribution of interim equity cash across Q5..Q8).
  - Repaired model enforces the 4-quarter workout queue: true Q5 OC = 107.68% (< 108.00% BREACH),
    diverting USD 668,019.94 to Class A in Q5 and curing OC legitimately only in Q6 (108.51%).
"""
from fractions import Fraction as F
from stress15 import NORTH_QUAY_TERMS, run_waterfall


def buggy_waterfall(default_schedule, terms=None):
    """PLANTED DEFECT: forces recovery_lag=0, crediting 45% recovery immediately on default date."""
    # Defect: ignores contractual 4-quarter workout queue and treats defaulted loan as immediate cash.
    return run_waterfall(default_schedule, recovery_lag=0, terms=terms)


def repaired_waterfall(default_schedule, recovery_lag=4, terms=None):
    """REPAIRED ENGINE: enforces contractual workout lag (40% carry during lag, 45% cash at q + lag)."""
    if type(recovery_lag) is not int or recovery_lag < 1:
        raise ValueError("contractual workout lag must be >= 1 quarter in repaired mode")
    return run_waterfall(default_schedule, recovery_lag=recovery_lag, terms=terms)


def diagnose_repair(default_count=1, default_q=1, contractual_lag=4, terms=None):
    """Compare buggy (lag=0) vs repaired (lag=contractual_lag) quarter by quarter."""
    sched = {default_q: default_count}
    buggy = buggy_waterfall(sched, terms=terms)
    repaired = repaired_waterfall(sched, recovery_lag=contractual_lag, terms=terms)

    masked_breach_quarters = [
        q for q in repaired["breach_quarters"] if q not in buggy["breach_quarters"]
    ]
    q_diffs = []
    for b_row, r_row in zip(buggy["quarters"], repaired["quarters"]):
        eq_leak = F(b_row["equity_interest"]) - F(r_row["equity_interest"])
        div_missed = F(r_row["diverted_to_a"]) - F(b_row["diverted_to_a"])
        q_diffs.append(
            {
                "quarter": b_row["quarter"],
                "buggy_oc_pct": b_row["oc_pct"],
                "repaired_oc_pct": r_row["oc_pct"],
                "buggy_breach": b_row["oc_breach"],
                "repaired_breach": r_row["oc_breach"],
                "masked_breach": r_row["oc_breach"] and not b_row["oc_breach"],
                "equity_cash_leaked_usd": round(float(eq_leak), 2),
                "diversion_missed_usd": round(float(div_missed), 2),
            }
        )

    cum_eq_leak = F(buggy["summary"]["eq_interim_cash"]) - F(repaired["summary"]["eq_interim_cash"])
    cum_eq_tot_over = F(buggy["summary"]["eq_total_cash"]) - F(repaired["summary"]["eq_total_cash"])
    a_bal_diff = F(repaired["summary"]["a_closing_pre_term"]) - F(buggy["summary"]["a_closing_pre_term"])
    return {
        "default_schedule": sched,
        "contractual_lag": contractual_lag,
        "buggy_breach_quarters": buggy["breach_quarters"],
        "repaired_breach_quarters": repaired["breach_quarters"],
        "masked_breach_quarters": masked_breach_quarters,
        "buggy_eq_interim_usd": buggy["summary"]["eq_interim_cash_usd"],
        "repaired_eq_interim_usd": repaired["summary"]["eq_interim_cash_usd"],
        "cumulative_interim_equity_leaked": str(cum_eq_leak),
        "cumulative_interim_equity_leaked_usd": round(float(cum_eq_leak), 2),
        "total_equity_overstatement": str(cum_eq_tot_over),
        "total_equity_overstatement_usd": round(float(cum_eq_tot_over), 2),
        "class_a_pre_term_understatement_usd": round(float(a_bal_diff), 2),
        "quarter_diffs": q_diffs,
        "buggy": buggy,
        "repaired": repaired,
    }


def format_repair_report():
    lines = ["=== CHAPTER 15 REPAIR LAB (repair15.py) ===", ""]
    d1 = diagnose_repair(default_count=1, default_q=1, contractual_lag=4)
    lines.append("CASE A: 1 LOAN DEFAULT AT Q1 (CONTRACTUAL 4-QUARTER WORKOUT LAG)")
    lines.append(f"  Buggy (lag=0) breach quarters   : {d1['buggy_breach_quarters']}")
    lines.append(f"  Repaired (lag=4) breach quarters: {d1['repaired_breach_quarters']}")
    lines.append(f"  Masked OC breach quarter(s)     : {d1['masked_breach_quarters']}")
    for row in d1["quarter_diffs"]:
        flag = "  <-- FALSE PASS / EQUITY LEAK!" if row["masked_breach"] else ""
        lines.append(
            f"  Q{row['quarter']}: buggy_OC={row['buggy_oc_pct']:6.2f}% (br={str(row['buggy_breach']):5s}) "
            f"| repaired_OC={row['repaired_oc_pct']:6.2f}% (br={str(row['repaired_breach']):5s}) "
            f"| eq_leak={row['equity_cash_leaked_usd']:10,.2f} | div_missed={row['diversion_missed_usd']:10,.2f}{flag}"
        )
    lines.append(
        f"  Buggy interim equity cash   : {d1['buggy_eq_interim_usd']:10,.2f}"
    )
    lines.append(
        f"  Repaired interim equity cash: {d1['repaired_eq_interim_usd']:10,.2f}"
    )
    lines.append(
        f"  Excess interim equity leaked: {d1['cumulative_interim_equity_leaked_usd']:10,.2f}"
    )
    lines.append("")

    d2 = diagnose_repair(default_count=2, default_q=1, contractual_lag=4)
    lines.append("CASE B: 2 LOAN DEFAULTS AT Q1 (EARLY SHOCK, CONTRACTUAL 4-QUARTER LAG)")
    lines.append(
        f"  Buggy (lag=0) diversion  : {d2['buggy']['summary']['total_diversion_usd']:10,.2f} "
        f"| A_pre={d2['buggy']['summary']['a_closing_pre_term_usd']:13,.2f} "
        f"| eq_tot={d2['buggy']['summary']['eq_total_cash_usd']:10,.2f}"
    )
    lines.append(
        f"  Repaired (lag=4) diversion: {d2['repaired']['summary']['total_diversion_usd']:10,.2f} "
        f"| A_pre={d2['repaired']['summary']['a_closing_pre_term_usd']:13,.2f} "
        f"| eq_tot={d2['repaired']['summary']['eq_total_cash_usd']:10,.2f}"
    )
    lines.append(
        f"  Overstated Class A paydown / Equity residual from lag=0 bug: "
        f"{d2['total_equity_overstatement_usd']:10,.2f}"
    )
    return "\n".join(lines)


if __name__ == "__main__":
    print(format_repair_report())
