"""Independent Chapter 17 exact arithmetic oracle using fractions.Fraction only.

Never imports prepost17. Independently verifies T+0, T+3 interim, and T+7 final
cash, par, OC, healthcare concentration, single-obligor concentration, and
3-valued collateral eligibility ledgers for North Quay 1 (branch P17,
noon UTC 26 April 2027).
"""
from datetime import date
from fractions import Fraction as F

M = 10 ** 6
OPEN_LOANS_PAR = 97 * M
OPEN_HEALTH_PAR = 20 * M
OPEN_MAX_OBLIGOR = 8 * M
OPEN_CASH = 3 * M
TARGET_BASE = 100 * M
COVERED_DEBT = 90 * M

OC_TRIGGER = F(110, 100)
HEALTH_CAP = F(25, 100)
OBLIGOR_CAP = F(10, 100)

T0 = date(2027, 4, 26)
T3 = date(2027, 4, 29)
T7 = date(2027, 5, 3)
MAX_MATURITY = date(2031, 6, 30)

# Atomic pair parameters
SALE_PAR = 8 * M
SALE_PRICE = F(9850, 10_000)   # 98.50
SALE_PROCEEDS = SALE_PAR * SALE_PRICE  # 7,880,000 exact

BUY_PAR = 10 * M
BUY_PRICE = F(9600, 10_000)    # 96.00
BUY_COST = BUY_PAR * BUY_PRICE         # 9,600,000 exact

CHALL_PAR = F(25, 10) * M      # 2,500,000
CHALL_PRICE = F(10_000, 10_000)
CHALL_COST = CHALL_PAR * CHALL_PRICE   # 2,500,000


def fmt_pct(ratio):
    scaled = ratio * 10_000
    q = scaled.numerator // scaled.denominator
    r = scaled.numerator % scaled.denominator
    if 2 * r > scaled.denominator or (2 * r == scaled.denominator and q % 2 == 1):
        q += 1
    whole, dec = divmod(q, 100)
    return f"{whole}.{dec:02d}%"


def fmt_usd(val):
    f = F(val)
    assert f.denominator == 1
    return f"{f.numerator:,}"


def kleene_elig(rank, country, currency, grade, maturity):
    states = []
    # rank
    if rank == "FIRST":
        states.append("pass")
    elif rank in ("SECOND", "SUBORDINATE"):
        states.append("fail")
    else:
        states.append("refer")
    # country
    if country in ("US", "CA"):
        states.append("pass")
    elif country in ("GB", "DE"):
        states.append("fail")
    else:
        states.append("refer")
    # currency
    if currency == "USD_ONLY":
        states.append("pass")
    elif currency in ("CHOICE", "OTHER"):
        states.append("fail")
    else:
        states.append("refer")
    # grade
    if grade in ("A", "B"):
        states.append("pass")
    elif grade in ("C", "D"):
        states.append("fail")
    else:
        states.append("refer")
    # maturity
    if not maturity:
        states.append("refer")
    else:
        d = date.fromisoformat(maturity)
        states.append("pass" if T0 < d <= MAX_MATURITY else "fail")

    if "fail" in states:
        return "fail"
    if "refer" in states:
        return "refer"
    return "pass"


def check_point(
    loans_par,
    loans_cost,
    cash,
    health_par,
    max_obligor,
    elig_status,
    check_elig,
    is_final,
):
    cpa_par = F(loans_par) + F(cash)
    cpa_cost = F(loans_cost) + F(cash)
    par_oc = cpa_par / F(COVERED_DEBT)
    cost_oc = cpa_cost / F(COVERED_DEBT)
    health_base = F(health_par, TARGET_BASE)
    health_cpa = F(health_par) / cpa_par
    obligor_ratio = F(max_obligor, TARGET_BASE)

    fails = []
    refers = []
    if cash < 0:
        fails.append("final_cash_deficit" if is_final else "interim_cash_deficit")
    if health_base > HEALTH_CAP:
        fails.append("healthcare_concentration")
    if obligor_ratio > OBLIGOR_CAP:
        fails.append("single_obligor_concentration")
    if par_oc < OC_TRIGGER:
        fails.append("par_oc_breach")
    if cost_oc < OC_TRIGGER:
        fails.append("cost_oc_breach")
    if check_elig:
        if elig_status == "fail":
            fails.append("collateral_eligibility_fail")
        elif elig_status == "refer":
            refers.append("collateral_eligibility_refer")

    status = "fail" if fails else "refer" if refers else "pass"
    return {
        "loans_par": F(loans_par),
        "loans_cost": F(loans_cost),
        "cash": F(cash),
        "cpa_par": cpa_par,
        "cpa_cost": cpa_cost,
        "par_oc": par_oc,
        "cost_oc": cost_oc,
        "health_par": F(health_par),
        "health_base": health_base,
        "health_cpa": health_cpa,
        "max_obligor": F(max_obligor),
        "obligor_ratio": obligor_ratio,
        "fails": fails,
        "refers": refers,
        "status": status,
    }


def evaluate_oracle_scenarios():
    assert SALE_PROCEEDS == F(7_880_000)
    assert BUY_COST == F(9_600_000)
    assert OPEN_CASH - BUY_COST == F(-6_600_000)
    assert OPEN_CASH - BUY_COST + SALE_PROCEEDS == F(1_280_000)

    # Opening T+0 identical across all scenarios
    t0_base = check_point(
        OPEN_LOANS_PAR, OPEN_LOANS_PAR, OPEN_CASH, OPEN_HEALTH_PAR, OPEN_MAX_OBLIGOR, "pass", False, False
    )
    assert t0_base["par_oc"] == F(10, 9)
    assert t0_base["health_base"] == F(1, 5)
    assert t0_base["status"] == "pass"

    elig_p1 = kleene_elig("FIRST", "US", "USD_ONLY", "B", "2030-12-31")
    assert elig_p1 == "pass"

    elig_p2_fail = kleene_elig("", "US", "USD_ONLY", "B", "2033-09-30")
    assert elig_p2_fail == "fail"

    elig_p2_refer = kleene_elig("", "US", "USD_ONLY", "B", "2030-06-30")
    assert elig_p2_refer == "refer"

    elig_p3_fail = kleene_elig("SECOND", "US", "USD_ONLY", "B", "2033-09-30")
    assert elig_p3_fail == "fail"

    scenarios = {}

    # (a) P17_ATOMIC_MISMATCH: buy 10m @ 96 T+3, sell 8m @ 98.50 T+7
    a_t3 = check_point(
        OPEN_LOANS_PAR + BUY_PAR,
        OPEN_LOANS_PAR + BUY_COST,
        OPEN_CASH - BUY_COST,
        OPEN_HEALTH_PAR + BUY_PAR,
        max(OPEN_MAX_OBLIGOR, BUY_PAR),
        elig_p1,
        True,
        False,
    )
    a_t7 = check_point(
        OPEN_LOANS_PAR - SALE_PAR + BUY_PAR,
        OPEN_LOANS_PAR - SALE_PAR + BUY_COST,
        OPEN_CASH - BUY_COST + SALE_PROCEEDS,
        OPEN_HEALTH_PAR - SALE_PAR + BUY_PAR,
        BUY_PAR,
        elig_p1,
        True,
        True,
    )
    # Exact algebraic conservation checks
    assert a_t3["cash"] == F(-6_600_000)
    assert a_t3["health_base"] == F(3, 10)
    assert a_t3["status"] == "fail"
    assert a_t7["cash"] == F(1_280_000)
    assert a_t7["cpa_par"] == F(100_280_000)
    assert a_t7["cpa_cost"] == F(99_880_000)
    assert a_t7["par_oc"] == F(2507, 2250)
    assert a_t7["cost_oc"] == F(2497, 2250)
    assert a_t7["health_base"] == F(11, 50)
    assert a_t7["status"] == "pass"
    # Net par build identity: (10m - 9.6m) - (8m - 7.88m) = +400k - 120k = +280k
    assert a_t7["cpa_par"] - F(TARGET_BASE) == (BUY_PAR - BUY_COST) - (SALE_PAR - SALE_PROCEEDS)
    scenarios["P17_ATOMIC_MISMATCH"] = {
        "t0": t0_base, "t3": a_t3, "t7": a_t7, "elig": elig_p1, "decision": "FAIL"
    }

    # (a2) P17_ATOMIC_ALIGNED: both settle T+7
    scenarios["P17_ATOMIC_ALIGNED"] = {
        "t0": t0_base, "t3": t0_base, "t7": a_t7, "elig": elig_p1, "decision": "PASS"
    }

    # (a3) P17_SALE_FIRST: sell 8m @ 98.50 T+3, buy 10m @ 96 T+7
    sf_t3 = check_point(
        OPEN_LOANS_PAR - SALE_PAR,
        OPEN_LOANS_PAR - SALE_PAR,
        OPEN_CASH + SALE_PROCEEDS,
        OPEN_HEALTH_PAR - SALE_PAR,
        7 * M,  # 8m healthcare loan sold; largest remaining obligor is 7m
        elig_p1,
        False,
        False,
    )
    assert sf_t3["cash"] == F(10_880_000)
    assert sf_t3["cpa_par"] == F(99_880_000)
    assert sf_t3["par_oc"] == F(2497, 2250)
    assert sf_t3["health_base"] == F(3, 25)
    assert sf_t3["status"] == "pass"
    scenarios["P17_SALE_FIRST"] = {
        "t0": t0_base, "t3": sf_t3, "t7": a_t7, "elig": elig_p1, "decision": "PASS"
    }

    # (b) P17_NO_SALE: remove sale S1 -> final T+7 cash deficit & concentration breach
    ns_t3 = a_t3
    ns_t7 = check_point(
        OPEN_LOANS_PAR + BUY_PAR,
        OPEN_LOANS_PAR + BUY_COST,
        OPEN_CASH - BUY_COST,
        OPEN_HEALTH_PAR + BUY_PAR,
        BUY_PAR,
        elig_p1,
        True,
        True,
    )
    assert ns_t7["cash"] == F(-6_600_000)
    assert ns_t7["health_base"] == F(3, 10)
    assert ns_t7["status"] == "fail"
    assert set(ns_t7["fails"]) == {"final_cash_deficit", "healthcare_concentration"}
    scenarios["P17_NO_SALE"] = {
        "t0": t0_base, "t3": ns_t3, "t7": ns_t7, "elig": elig_p1, "decision": "FAIL"
    }

    # (c) P17_CHALLENGE_INELIGIBLE: 2.5m non-health @ par T+3, missing rank + maturity 2033-09-30
    c_t3 = check_point(
        OPEN_LOANS_PAR + CHALL_PAR,
        OPEN_LOANS_PAR + CHALL_COST,
        OPEN_CASH - CHALL_COST,
        OPEN_HEALTH_PAR,
        OPEN_MAX_OBLIGOR,
        elig_p2_fail,
        True,
        False,
    )
    c_t7 = check_point(
        OPEN_LOANS_PAR + CHALL_PAR,
        OPEN_LOANS_PAR + CHALL_COST,
        OPEN_CASH - CHALL_COST,
        OPEN_HEALTH_PAR,
        OPEN_MAX_OBLIGOR,
        elig_p2_fail,
        True,
        True,
    )
    assert c_t7["cash"] == F(500_000)
    assert c_t7["health_base"] == F(1, 5)  # 20.00% -> 20.00% unchanged!
    assert c_t7["health_cpa"] == F(1, 5)   # 20.00% -> 20.00% unchanged on CPA too!
    assert c_t7["par_oc"] == F(10, 9)      # 111.11% unchanged!
    assert c_t7["fails"] == ["collateral_eligibility_fail"]
    scenarios["P17_CHALLENGE_INELIGIBLE"] = {
        "t0": t0_base, "t3": c_t3, "t7": c_t7, "elig": elig_p2_fail, "decision": "FAIL"
    }

    # (c2) P17_CHALLENGE_MISSING_RANK: unchanged 20% -> 20%, compliant maturity, missing seniority -> REFER
    cr_t3 = check_point(
        OPEN_LOANS_PAR + CHALL_PAR,
        OPEN_LOANS_PAR + CHALL_COST,
        OPEN_CASH - CHALL_COST,
        OPEN_HEALTH_PAR,
        OPEN_MAX_OBLIGOR,
        elig_p2_refer,
        True,
        False,
    )
    cr_t7 = check_point(
        OPEN_LOANS_PAR + CHALL_PAR,
        OPEN_LOANS_PAR + CHALL_COST,
        OPEN_CASH - CHALL_COST,
        OPEN_HEALTH_PAR,
        OPEN_MAX_OBLIGOR,
        elig_p2_refer,
        True,
        True,
    )
    assert cr_t7["health_base"] == F(1, 5)
    assert cr_t7["fails"] == []
    assert cr_t7["refers"] == ["collateral_eligibility_refer"]
    assert cr_t7["status"] == "refer"
    scenarios["P17_CHALLENGE_MISSING_RANK"] = {
        "t0": t0_base, "t3": cr_t3, "t7": cr_t7, "elig": elig_p2_refer, "decision": "REFER"
    }

    # (c3) P17_CHALLENGE_HC_SWAP_INELIG: sell 8m HC @ par T+3 + buy 8m ineligible HC @ par T+3
    cs_t3 = check_point(
        OPEN_LOANS_PAR,
        OPEN_LOANS_PAR,
        OPEN_CASH,
        OPEN_HEALTH_PAR,
        OPEN_MAX_OBLIGOR,
        elig_p3_fail,
        True,
        False,
    )
    cs_t7 = check_point(
        OPEN_LOANS_PAR,
        OPEN_LOANS_PAR,
        OPEN_CASH,
        OPEN_HEALTH_PAR,
        OPEN_MAX_OBLIGOR,
        elig_p3_fail,
        True,
        True,
    )
    assert cs_t7["health_base"] == F(1, 5)
    assert cs_t7["health_cpa"] == F(1, 5)
    assert cs_t7["cash"] == F(3_000_000)
    assert cs_t7["fails"] == ["collateral_eligibility_fail"]
    scenarios["P17_CHALLENGE_HC_SWAP_INELIG"] = {
        "t0": t0_base, "t3": cs_t3, "t7": cs_t7, "elig": elig_p3_fail, "decision": "FAIL"
    }

    return scenarios


def format_report(scenarios):
    lines = [
        "=== CHAPTER 17 INDEPENDENT EXACT ORACLE (oracle17.py) ===",
        "Branch: P17 | Deal: NQ1 | Trade Date: 2027-04-26T12:00Z | Interim: T+3 (2027-04-29) | Final: T+7 (2027-05-03)",
        "",
        "1. OPENING BASELINE (T+0)",
        f"  Loans Par: {fmt_usd(OPEN_LOANS_PAR)} | Cleared Cash: {fmt_usd(OPEN_CASH)} | CPA: {fmt_usd(TARGET_BASE)} | Covered Debt: {fmt_usd(COVERED_DEBT)}",
        f"  Opening OC: 10/9 ({fmt_pct(F(10, 9))}) >= 110.00% PASS | Opening Health: {fmt_usd(OPEN_HEALTH_PAR)} (20.00%) <= 25.00% PASS",
        "",
        "2. SCENARIO LEDGER VERIFICATION (T+0 -> T+3 INTERIM -> T+7 FINAL)",
    ]
    for name, sc in scenarios.items():
        t3 = sc["t3"]
        t7 = sc["t7"]
        lines.append(
            f"  {name:29s} | T+3 cash={fmt_usd(t3['cash']):>11s} health={fmt_pct(t3['health_base']):>6s} ({t3['status']:5s})"
            f" | T+7 cash={fmt_usd(t7['cash']):>10s} health={fmt_pct(t7['health_base']):>6s} parOC={fmt_pct(t7['par_oc']):>7s} costOC={fmt_pct(t7['cost_oc']):>7s} ({t7['status']:5s})"
            f" | elig={sc['elig']:5s} | FINAL={sc['decision']}"
        )

    lines.extend([
        "",
        "3. KEY THEOREMS & CONSERVATION IDENTITIES",
        "  (a) Settlement-mismatch trap: T+3 cash = 3,000,000 - 9,600,000 = -6,600,000 (FAIL) while T+7 cash = +1,280,000 (PASS).",
        "      Net par build identity: (10,000,000 - 9,600,000) - (8,000,000 - 7,880,000) = +280,000 -> CPA 100,280,000 PASS.",
        "  (b) Sale-removal ablation: dropping S1 turns both cash (-6,600,000) and healthcare (30.00% > 25.00%) into permanent T+7 failures PASS.",
        "  (c) Acceptance challenge: P17_CHALLENGE_INELIGIBLE holds healthcare at 20.00% -> 20.00% (1/5) on both Base and CPA, cash +500,000, OC 111.11%,",
        "      yet FAILS collateral eligibility (missing rank -> refer; maturity 2033-09-30 > 2031-06-30 -> fail). Unchanged ratios never prove eligibility PASS.",
        "",
        "ALL CHAPTER 17 ORACLE CHECKS PASSED (7 scenarios, T+0/T+3/T+7 ledgers, Kleene 3-valued eligibility, exact conservation identities).",
    ])
    return "\n".join(lines)


if __name__ == "__main__":
    print(format_report(evaluate_oracle_scenarios()))
