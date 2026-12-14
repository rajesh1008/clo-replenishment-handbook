"""Completely independent exhaustive 2^n enumerator and linearisation oracle for Chapter 18.

Does NOT import select18. Reads lab/s18 CSV fixtures directly and independently
verifies with exact Fraction arithmetic:
  1. Required Investigation 4 (universe5.csv, 2^5 = 32 subsets):
     - Exact global optimum vs greedy-by-spread and greedy-by-dollars
     - Every single subset's feasibility and binding constraints
  2. Hidden Acceptance Case (hidden_case.csv, 2^3 = 8 subsets):
     - Pair (A, B) rejected for healthcare cap breach (26m > 25m)
     - Unrated C referred (missing effective rating)
     - Feasible singletons (A), (B) retained; permitted cash value verified
  3. Exhaustive Infeasibility Proof (infeasible.csv, 2^5 = 32 subsets):
     - All 32/32 subsets fail at least one constraint with explicit witness
  4. Weighted-Average Linearisation Check:
     - Explicit denominator positivity check sum(w_i * x_i) > 0
     - Exact identity sum(w_i * (r_i - R_min) * x_i) == W * (WAS - R_min)
     - Exact identity sum(w_i * (L_max - l_i) * x_i) == W * (L_max - WAL)
     - Zero-denominator trap and negative-denominator sign-reversal check
"""
from __future__ import annotations

import csv
import sys
from fractions import Fraction as F
from pathlib import Path


def _read_csv(path: Path) -> list[dict]:
    rows = []
    with path.open(newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            rows.append(
                {
                    "id": r["loan_id"].strip(),
                    "obl": r["obligor_id"].strip(),
                    "sector": r["sector"].strip(),
                    "par": int(r["par"]),
                    "price": F(r["price_pct"]),
                    "spread": F(r["spread_bps"]),
                    "wal": F(r["wal_years"]),
                    "obl_init": int(r["existing_obligor_par"]),
                    "rating": r["effective_rating"].strip(),
                    "r_status": r["rating_status"].strip(),
                    "eligible": r["eligible"].strip().lower() == "true",
                }
            )
    return rows


def oracle_eval(
    subset: list[dict],
    *,
    test_base: int,
    cash_budget: int,
    min_deploy: int,
    hc_init: int,
    hc_cap_pct: F,
    max_wal: F,
    min_was: F,
    obl_cap: int,
    cash_yield_bps: F,
) -> dict:
    """Independent exact Fraction evaluator for one binary subset."""
    cost = sum((F(x["par"]) * x["price"] / F(100) for x in subset), F(0))
    hc_tot = hc_init + sum((x["par"] for x in subset if x["sector"] == "Healthcare"), 0)
    hc_cap = F(test_base) * hc_cap_pct

    obl_map: dict[str, int] = {}
    for x in subset:
        if x["obl"] not in obl_map:
            obl_map[x["obl"]] = x["obl_init"]
        obl_map[x["obl"]] += x["par"]
    max_obl = max(obl_map.values(), default=0)

    unrated = [x["id"] for x in subset if not (x["rating"] and x["r_status"] == "EFFECTIVE")]
    inelig = [x["id"] for x in subset if not x["eligible"]]

    w_sum = sum((F(x["par"]) for x in subset), F(0))
    was_ratio = None
    wal_ratio = None
    was_lin_slack = sum((F(x["par"]) * (x["spread"] - min_was) for x in subset), F(0))
    wal_lin_slack = sum((F(x["par"]) * (max_wal - x["wal"]) for x in subset), F(0))

    fails = []
    if unrated:
        fails.append("missing_effective_rating")
    if inelig and not unrated:
        fails.append("ineligible_asset")
    if cost > F(cash_budget):
        fails.append("cash_budget")
    if cost < F(min_deploy):
        fails.append("min_deploy")
    if F(hc_tot) > hc_cap:
        fails.append("healthcare_cap")
    if max_obl > obl_cap:
        fails.append("obligor_cap")

    if w_sum > 0:
        was_ratio = sum((F(x["par"]) * x["spread"] for x in subset), F(0)) / w_sum
        wal_ratio = sum((F(x["par"]) * x["wal"] for x in subset), F(0)) / w_sum
        # Independent exact algebraic verification of cleared-denominator linearisation
        assert was_lin_slack == w_sum * (was_ratio - min_was)
        assert wal_lin_slack == w_sum * (max_wal - wal_ratio)
        assert (was_ratio >= min_was) == (was_lin_slack >= 0)
        assert (wal_ratio <= max_wal) == (wal_lin_slack >= 0)
        if was_ratio < min_was:
            fails.append("min_was")
        if wal_ratio > max_wal:
            fails.append("max_wal")
    else:
        assert was_lin_slack == 0 and wal_lin_slack == 0

    spread_usd = sum((F(x["par"]) * x["spread"] / F(10_000) for x in subset), F(0))
    rem_cash = max(F(0), F(cash_budget) - cost)
    cash_carry = rem_cash * cash_yield_bps / F(10_000)
    return {
        "ids": tuple(x["id"] for x in subset),
        "feasible": len(fails) == 0,
        "fails": fails,
        "cost": cost,
        "hc_tot": hc_tot,
        "max_obl": max_obl,
        "was": was_ratio,
        "wal": wal_ratio,
        "was_lin_slack": was_lin_slack,
        "wal_lin_slack": wal_lin_slack,
        "spread_usd": spread_usd,
        "cash_carry": cash_carry,
        "combined_carry": spread_usd + cash_carry,
    }


def oracle_enumerate(rows: list[dict], cfg: dict) -> list[dict]:
    n = len(rows)
    out = []
    for mask in range(1 << n):
        sub = [rows[i] for i in range(n) if (mask >> i) & 1]
        rec = oracle_eval(sub, **cfg)
        rec["mask"] = mask
        out.append(rec)
    return out


def oracle_greedy(rows: list[dict], cfg: dict, by: str = "spread") -> dict:
    if by == "spread":
        ordered = sorted(rows, key=lambda x: (x["spread"], x["par"] * x["spread"], x["id"]), reverse=True)
    else:
        ordered = sorted(rows, key=lambda x: (x["par"] * x["spread"], x["spread"], x["id"]), reverse=True)
    picked = []
    for item in ordered:
        trial = oracle_eval(picked + [item], **cfg)
        if trial["feasible"]:
            picked.append(item)
    return oracle_eval(picked, **cfg)


def verify_all(s18_dir: Path | None = None) -> dict:
    root = s18_dir if s18_dir is not None else Path(__file__).resolve().parent / "s18"

    cfg_u5 = dict(
        test_base=100_000_000,
        cash_budget=10_000_000,
        min_deploy=0,
        hc_init=19_000_000,
        hc_cap_pct=F(25, 100),
        max_wal=F(3, 1),
        min_was=F(380, 1),
        obl_cap=6_000_000,
        cash_yield_bps=F(250, 1),
    )
    cfg_hidden = dict(cfg_u5, hc_init=20_000_000)
    cfg_inf = dict(cfg_u5, min_deploy=5_000_000, hc_init=21_000_000, min_was=F(420, 1))

    u5_rows = _read_csv(root / "universe5.csv")
    h_rows = _read_csv(root / "hidden_case.csv")
    inf_rows = _read_csv(root / "infeasible.csv")

    u5_all = oracle_enumerate(u5_rows, cfg_u5)
    u5_feas = [r for r in u5_all if r["feasible"]]
    u5_opt = max(u5_feas, key=lambda r: (r["spread_usd"], r["ids"]))
    u5_greedy_bp = oracle_greedy(u5_rows, cfg_u5, by="spread")
    u5_greedy_usd = oracle_greedy(u5_rows, cfg_u5, by="dollars")

    assert len(u5_all) == 32
    assert len(u5_feas) == 8
    assert u5_opt["ids"] == ("P1", "P2")
    assert u5_opt["spread_usd"] == F(430_000)
    assert u5_greedy_bp["ids"] == ("G1",)
    assert u5_greedy_bp["spread_usd"] == F(294_000)
    assert u5_greedy_usd["ids"] == ("G1",)
    assert u5_opt["spread_usd"] - u5_greedy_bp["spread_usd"] == F(136_000)

    h_all = oracle_enumerate(h_rows, cfg_hidden)
    h_by_id = {r["ids"]: r for r in h_all}
    assert len(h_all) == 8
    assert h_by_id[("A",)]["feasible"] is True
    assert h_by_id[("B",)]["feasible"] is True
    assert h_by_id[()]["feasible"] is True
    assert h_by_id[("A", "B")]["feasible"] is False
    assert h_by_id[("A", "B")]["fails"] == ["healthcare_cap"]
    assert h_by_id[("C",)]["feasible"] is False
    assert h_by_id[("C",)]["fails"] == ["missing_effective_rating"]
    assert h_by_id[()]["cash_carry"] == F(250_000)
    assert h_by_id[("A",)]["combined_carry"] == F(310_000)
    assert h_by_id[("B",)]["combined_carry"] == F(304_000)

    inf_all = oracle_enumerate(inf_rows, cfg_inf)
    inf_feas = [r for r in inf_all if r["feasible"]]
    assert len(inf_all) == 32
    assert len(inf_feas) == 0
    for r in inf_all:
        assert len(r["fails"]) >= 1

    # Negative-denominator sign-reversal check
    w_neg = [F(-10), F(4)]
    r_neg = [F(500), F(350)]
    r_min = F(380)
    denom_neg = sum(w_neg)
    direct_neg = sum(w * r for w, r in zip(w_neg, r_neg)) / denom_neg
    lin_neg = sum(w * (r - r_min) for w, r in zip(w_neg, r_neg))
    assert denom_neg == F(-6)
    assert direct_neg == F(600) >= r_min
    assert lin_neg == F(-1320) < 0  # Reversed sign!

    return {
        "u5_all": u5_all,
        "u5_feas": u5_feas,
        "u5_opt": u5_opt,
        "u5_greedy_bp": u5_greedy_bp,
        "u5_greedy_usd": u5_greedy_usd,
        "h_all": h_all,
        "h_by_id": h_by_id,
        "inf_all": inf_all,
        "neg_denom_check": {
            "denom": denom_neg,
            "direct_ratio": direct_neg,
            "linear_slack": lin_neg,
        },
    }


def format_report(res: dict) -> str:
    lines = [
        "=== CHAPTER 18 INDEPENDENT EXACT ORACLE (oracle18.py) ===",
        "Branch: North Quay 1 S18 | As-of: 2027-05-03T12:00:00Z | Arithmetic: exact Fraction",
        "",
        "1. REQUIRED INVESTIGATION 4 (universe5.csv, 2^5 = 32 subsets)",
        f"   Feasible subsets : {len(res['u5_feas'])} / {len(res['u5_all'])} (7 non-empty + 1 hold-cash)",
        f"   Greedy (by bps)  : {res['u5_greedy_bp']['ids']} -> spread=${float(res['u5_greedy_bp']['spread_usd']):,.2f} "
        f"(HC={res['u5_greedy_bp']['hc_tot']:,}, cash=${float(res['u5_greedy_bp']['cost']):,.2f})",
        f"   Greedy (by USD)  : {res['u5_greedy_usd']['ids']} -> spread=${float(res['u5_greedy_usd']['spread_usd']):,.2f}",
        f"   Exact optimum    : {res['u5_opt']['ids']} -> spread=${float(res['u5_opt']['spread_usd']):,.2f} "
        f"(HC={res['u5_opt']['hc_tot']:,}, cash=${float(res['u5_opt']['cost']):,.2f}, "
        f"WAS={float(res['u5_opt']['was']):.2f} bp, WAL={float(res['u5_opt']['wal']):.2f} yrs)",
        f"   Optimum - Greedy : +${float(res['u5_opt']['spread_usd'] - res['u5_greedy_bp']['spread_usd']):,.2f}/yr (+46.26%)",
        "",
        "   All 8 feasible subsets (sorted by annual spread USD):",
    ]
    for r in sorted(res["u5_feas"], key=lambda x: (x["spread_usd"], x["ids"]), reverse=True):
        label = ";".join(r["ids"]) if r["ids"] else "NONE"
        was_s = "NA" if r["was"] is None else f"{float(r['was']):6.2f}"
        wal_s = "NA" if r["wal"] is None else f"{float(r['wal']):4.2f}"
        lines.append(
            f"     {label:10s} | cash={float(r['cost']):10,.0f} | HC={r['hc_tot']:10,} | "
            f"WAS={was_s} | WAL={wal_s} | spread=${float(r['spread_usd']):10,.2f}"
        )

    h = res["h_by_id"]
    lines.extend(
        [
            "",
            "2. HIDDEN ACCEPTANCE CASE (hidden_case.csv, 2^3 = 8 subsets, 5m HC room)",
            f"   Pair (A, B)      : REJECTED | HC={h[('A','B')]['hc_tot']:,} > 25,000,000 | fails={h[('A','B')]['fails']}",
            f"   Alternative (C)  : REFERRED | fails={h[('C',)]['fails']}",
            f"   Singleton (A)    : FEASIBLE | spread=${float(h[('A',)]['spread_usd']):,.2f} | "
            f"cash_carry=${float(h[('A',)]['cash_carry']):,.2f} | combined=${float(h[('A',)]['combined_carry']):,.2f}",
            f"   Singleton (B)    : FEASIBLE | spread=${float(h[('B',)]['spread_usd']):,.2f} | "
            f"cash_carry=${float(h[('B',)]['cash_carry']):,.2f} | combined=${float(h[('B',)]['combined_carry']):,.2f}",
            f"   Hold Cash ()     : FEASIBLE | spread=$0.00 | cash_carry=${float(h[()]['cash_carry']):,.2f} | "
            f"combined=${float(h[()]['combined_carry']):,.2f} (preserves 5m HC room)",
            "",
            "3. EXHAUSTIVE INFEASIBILITY PROOF (infeasible.csv, 2^5 = 32 subsets)",
            f"   Feasible subsets : 0 / {len(res['inf_all'])} -> PROVEN_INFEASIBLE (complete 32-subset witness):",
        ]
    )
    for r in res["inf_all"]:
        label = ";".join(r["ids"]) if r["ids"] else "NONE"
        lines.append(f"     mask={r['mask']:05b} | {label:16s} | fails={','.join(r['fails'])}")

    nd = res["neg_denom_check"]
    lines.extend(
        [
            "",
            "4. WEIGHTED-AVERAGE LINEARISATION VERIFICATION",
            "   universe5.csv    : 31/31 non-empty subsets exact WAS & WAL algebraic identity + equivalence PASS",
            "   hidden_case.csv  : 7/7 non-empty subsets exact WAS & WAL algebraic identity + equivalence PASS",
            "   infeasible.csv   : 31/31 non-empty subsets exact WAS & WAL algebraic identity + equivalence PASS",
            "   Zero-denom guard : W=0 -> linear slack 0 >= 0 vacuously, ratio 0/0 undefined (guarded PASS)",
            f"   Neg-denom trap   : W={nd['denom']} < 0 -> direct ratio {nd['direct_ratio']} >= 380 (PASS) "
            f"vs linear slack {nd['linear_slack']} < 0 (FAIL, sign reversed -> proves W > 0 mandatory)",
            "",
            "ALL ORACLE CHECKS PASSED (32 + 8 + 32 = 72 subsets, exact linearisation, greedy vs optimum, infeasibility witness).",
        ]
    )
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    res = verify_all()
    txt = format_report(res)
    if "--write-evidence" in args:
        ev_path = Path(__file__).resolve().parent.parent / "evidence" / "oracle18.txt"
        ev_path.parent.mkdir(parents=True, exist_ok=True)
        ev_path.write_text(txt, encoding="utf-8")
    sys.stdout.write(txt)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
