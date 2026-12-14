"""Comprehensive unittest suite for Chapter 15 stress laboratory."""
import csv
import json
import subprocess
import sys
import unittest
from fractions import Fraction as F
from pathlib import Path

LAB_DIR = Path(__file__).resolve().parent
EVIDENCE_DIR = LAB_DIR.parent / "evidence"
if str(LAB_DIR) not in sys.path:
    sys.path.insert(0, str(LAB_DIR))

import oracle15
import repair15
import stress15
import transfer15


class TestStressFixturesAndValidation(unittest.TestCase):
    def test_01_load_fixtures(self):
        pool, scenarios = stress15.load()
        self.assertEqual(len(pool), 10)
        self.assertEqual(len(scenarios), 10)
        sectors = {r["sector"] for r in pool}
        self.assertEqual(sectors, {"Sector_A", "Sector_B"})
        self.assertEqual(sum(int(r["par"]) for r in pool), 100_000_000)

    def test_02_input_validation_bounds(self):
        with self.assertRaises(ValueError):
            stress15.run_waterfall({0: 1})
        with self.assertRaises(ValueError):
            stress15.run_waterfall({9: 1})
        with self.assertRaises(ValueError):
            stress15.run_waterfall({1: 11})
        with self.assertRaises(ValueError):
            stress15.run_waterfall({1: -1})
        with self.assertRaises(ValueError):
            stress15.run_waterfall({1: 1}, recovery_lag=-1)
        with self.assertRaises(ValueError):
            stress15.run_waterfall({1: 1}, recovery_lag=1.5)
        with self.assertRaises(ValueError):
            stress15.run_waterfall({1: 1}, reinvest_rate=F(-1, 100))

    def test_03_inclusive_oc_boundary(self):
        # Exact 108.00% OC must PASS (inclusive >= 108/100)
        terms = dict(stress15.NORTH_QUAY_TERMS)
        terms["class_a_open"] = 80_000_000
        terms["class_b_open"] = 10_000_000
        terms["oc_trigger"] = F(100, 90)  # 111.111...% exact opening OC
        res_pass = stress15.run_waterfall({}, terms=terms)
        self.assertEqual(res_pass["breach_quarters"], [])
        self.assertEqual(F(res_pass["summary"]["total_diversion"]), F(0))
        # One tiny epsilon above opening OC must BREACH
        terms["oc_trigger"] = F(100, 90) + F(1, 10_000)
        res_breach = stress15.run_waterfall({}, terms=terms)
        self.assertIn(1, res_breach["breach_quarters"])
        self.assertGreater(F(res_breach["summary"]["total_diversion"]), F(0))


class TestMultiPeriodWaterfallAndTiming(unittest.TestCase):
    def test_04_clean_baseline_exact(self):
        res = stress15.run_waterfall({})
        s = res["summary"]
        self.assertEqual(res["breach_quarters"], [])
        self.assertEqual(F(s["total_diversion"]), F(0))
        self.assertEqual(F(s["eq_interim_cash"]), F(6_000_000))
        self.assertEqual(F(s["eq_terminal_cash"]), F(10_000_000))
        self.assertEqual(F(s["eq_total_cash"]), F(16_000_000))
        self.assertEqual(F(s["a_principal_loss"]), F(0))
        self.assertEqual(F(s["b_principal_loss"]), F(0))
        self.assertTrue(s["lifetime_conserved"])

    def test_05_early_vs_mid_vs_late_timing_divergence(self):
        t = stress15.compare_timing()
        early = t["early_q1"]
        mid = t["mid_q4"]
        late = t["late_q7"]

        # Q1 OC on early shock = (80 + 8) / 90 = 88/90 = 97.7778%
        self.assertEqual(F(early["quarters"][0]["oc_ratio"]), F(88, 90))
        self.assertEqual(early["breach_quarters"], [1, 2, 3, 4, 5, 6, 7, 8])
        self.assertEqual(mid["breach_quarters"], [4, 5, 6, 7, 8])
        self.assertEqual(late["breach_quarters"], [7, 8])

        # Early protects Class B completely; Late impairs Class B by exact USD 295,625!
        self.assertEqual(F(early["summary"]["b_principal_loss"]), F(0))
        self.assertEqual(F(mid["summary"]["b_principal_loss"]), F(0))
        self.assertEqual(F(late["summary"]["b_principal_loss"]), F(295_625))
        self.assertEqual(F(late["summary"]["a_principal_loss"]), F(0))

        # Equity total cash strictly rises as identical defaults arrive later: Early < Mid < Late
        self.assertEqual(F(early["summary"]["eq_interim_cash"]), F(0))
        self.assertEqual(F(mid["summary"]["eq_interim_cash"]), F(2_250_000))
        self.assertEqual(F(late["summary"]["eq_interim_cash"]), F(4_500_000))
        self.assertLess(F(early["summary"]["eq_total_cash"]), F(mid["summary"]["eq_total_cash"]))
        self.assertLess(F(mid["summary"]["eq_total_cash"]), F(late["summary"]["eq_total_cash"]))

    def test_06_recovery_lag_monotonicity_2def(self):
        lags = stress15.compare_lags(default_count=2, default_q=1, lags=(0, 4, 8))
        d0 = F(lags["lag_0"]["summary"]["total_diversion"])
        d4 = F(lags["lag_4"]["summary"]["total_diversion"])
        d8 = F(lags["lag_8"]["summary"]["total_diversion"])
        self.assertGreater(d0, d4)
        self.assertGreater(d4, d8)
        # Longer lag reduces Class A paydown (higher pre-terminal A balance) and lowers Equity total cash
        self.assertLess(F(lags["lag_0"]["summary"]["a_closing_pre_term"]), F(lags["lag_4"]["summary"]["a_closing_pre_term"]))
        self.assertLess(F(lags["lag_4"]["summary"]["a_closing_pre_term"]), F(lags["lag_8"]["summary"]["a_closing_pre_term"]))
        self.assertGreater(F(lags["lag_0"]["summary"]["eq_total_cash"]), F(lags["lag_4"]["summary"]["eq_total_cash"]))
        self.assertGreater(F(lags["lag_4"]["summary"]["eq_total_cash"]), F(lags["lag_8"]["summary"]["eq_total_cash"]))

    def test_07_recovery_lag_extends_breach_duration_1def(self):
        lags1 = stress15.compare_lags(default_count=1, default_q=1, lags=(0, 4, 8))
        self.assertEqual(lags1["lag_0"]["breach_quarters"], [1, 2, 3, 4])
        self.assertEqual(lags1["lag_4"]["breach_quarters"], [1, 2, 3, 4, 5])
        self.assertEqual(lags1["lag_8"]["breach_quarters"], [1, 2, 3, 4, 5, 6])

    def test_08_cash_conservation_every_quarter_and_lifetime(self):
        all_runs = stress15.run_scenarios_table()
        for name, res in all_runs.items():
            with self.subTest(scenario=name):
                self.assertTrue(res["summary"]["lifetime_conserved"])
                for qrow in res["quarters"]:
                    self.assertTrue(qrow["interest_conserved"])
                    lhs = F(qrow["interest_in"])
                    rhs = (
                        F(qrow["senior_fee"])
                        + F(qrow["a_interest"])
                        + F(qrow["b_interest"])
                        + F(qrow["diverted_to_a"])
                        + F(qrow["diverted_to_b"])
                        + F(qrow["equity_interest"])
                    )
                    self.assertEqual(lhs, rhs)


class TestIndependentOracleCrossCheck(unittest.TestCase):
    def test_09_oracle_does_not_import_stress15(self):
        import ast

        tree = ast.parse((LAB_DIR / "oracle15.py").read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    self.assertNotEqual(alias.name, "stress15")
            elif isinstance(node, ast.ImportFrom):
                self.assertNotEqual(node.module, "stress15")

    def test_10_oracle_matches_waterfall_exact_fractions(self):
        cases = [
            ({}, 4),
            ({1: 2}, 4),
            ({4: 2}, 4),
            ({7: 2}, 4),
            ({1: 2}, 0),
            ({1: 2}, 8),
            ({1: 1}, 0),
            ({1: 1}, 4),
            ({1: 1}, 8),
        ]
        for sched, lag in cases:
            with self.subTest(sched=sched, lag=lag):
                eng = stress15.run_waterfall(sched, recovery_lag=lag)
                ora = oracle15.oracle_waterfall(sched, lag=lag)
                self.assertEqual(eng["breach_quarters"], ora["breaches"])
                self.assertEqual(F(eng["summary"]["total_diversion"]), ora["total_diversion"])
                self.assertEqual(F(eng["summary"]["a_closing_pre_term"]), ora["a_pre_term"])
                self.assertEqual(F(eng["summary"]["eq_total_cash"]), ora["eq_total"])
                self.assertEqual(F(eng["summary"]["b_principal_loss"]), ora["b_loss"])
                self.assertEqual(F(eng["summary"]["a_principal_loss"]), ora["a_loss"])

    def test_11_closed_form_geometric_amortisation(self):
        # Lag 8 (2 defaults Q1): 8 quarters of continuous diversion with constant net excess 1,350,000
        eng = stress15.run_waterfall({1: 2}, recovery_lag=8)
        cf = oracle15.oracle_closed_form_a_balance(F(80_000_000), F(1_350_000), F(125, 10_000), 8)
        self.assertEqual(F(eng["summary"]["a_closing_pre_term"]), cf)


class TestExactCorrelationStateSpace(unittest.TestCase):
    def test_12_expected_loss_invariance_and_tail_shift(self):
        corr = stress15.correlation_analysis()
        ind = corr["independent"]
        clu = corr["clustered"]

        # Exact expected portfolio loss invariance
        self.assertTrue(corr["expected_loss_identical"])
        self.assertEqual(F(ind["expected_portfolio_loss"]), F(5_500_000))
        self.assertEqual(F(clu["expected_portfolio_loss"]), F(5_500_000))

        # Exact Binomial(10, 0.1) benchmarks
        self.assertEqual(F(ind["p_zero_defaults"]), F(9, 10) ** 10)
        self.assertAlmostEqual(ind["p_zero_defaults_pct"], 34.8678, places=4)
        self.assertAlmostEqual(ind["p_b_loss_pct"], 26.3901, places=4)
        self.assertAlmostEqual(ind["p_a_loss_pct"], 1.2795, places=4)

        # Correlation shifts: P(0) rises, P(OC breach) falls, P(Class A impairment) jumps >9x!
        self.assertGreater(F(clu["p_zero_defaults"]), F(ind["p_zero_defaults"]))
        self.assertLess(F(clu["p_oc_breach"]), F(ind["p_oc_breach"]))
        self.assertGreater(F(clu["p_a_loss"]), F(ind["p_a_loss"]) * 9)

        # Tranche expected loss conservation & upward transfer from Equity to B & A
        self.assertEqual(
            F(ind["expected_loss_equity"]) + F(ind["expected_loss_class_b"]) + F(ind["expected_loss_class_a"]),
            F(5_500_000),
        )
        self.assertEqual(
            F(clu["expected_loss_equity"]) + F(clu["expected_loss_class_b"]) + F(clu["expected_loss_class_a"]),
            F(5_500_000),
        )
        self.assertLess(F(clu["expected_loss_equity"]), F(ind["expected_loss_equity"]))
        self.assertGreater(F(clu["expected_loss_class_b"]), F(ind["expected_loss_class_b"]))
        self.assertGreater(F(clu["expected_loss_class_a"]), F(ind["expected_loss_class_a"]))

    def test_13_1024_state_oracle_agrees_with_stress15(self):
        corr = stress15.correlation_analysis()
        ora_ind = oracle15.oracle_enumerate_1024(sector_shock=F(0))
        ora_clu = oracle15.oracle_enumerate_1024(sector_shock=F(3, 50))

        self.assertEqual(ora_ind["within_sector_rho"], F(0))
        self.assertEqual(ora_clu["within_sector_rho"], F(27, 47))
        self.assertEqual(ora_clu["cross_sector_rho"], F(0))

        for k in range(11):
            self.assertEqual(F(corr["independent"]["distribution"][k]["prob"]), ora_ind["dist_k"][k])
            self.assertEqual(F(corr["clustered"]["distribution"][k]["prob"]), ora_clu["dist_k"][k])

        self.assertEqual(F(corr["clustered"]["expected_loss_class_a"]), ora_clu["el_a"])
        self.assertEqual(F(corr["clustered"]["expected_loss_class_b"]), ora_clu["el_b"])
        self.assertEqual(F(corr["clustered"]["expected_loss_equity"]), ora_clu["el_eq"])


class TestStochasticPreviewRepairAndTransfer(unittest.TestCase):
    def test_14_two_date_stochastic_strict_ordering(self):
        sp = stress15.stochastic_preview()
        v_naive = F(sp["naive_fixed"]["expected_equity"])
        v_fixed = F(sp["best_fixed"]["expected_equity"])
        v_cont = F(sp["optimal_state_contingent"]["expected_equity"])
        v_pf = F(sp["perfect_foresight_upper_bound"]["expected_equity"])

        self.assertEqual(v_naive, F(9_475_000))
        self.assertEqual(v_fixed, F(11_171_875))
        self.assertEqual(v_cont, F(11_284_375))
        self.assertEqual(v_pf, F(11_415_625))
        self.assertLess(v_naive, v_fixed)
        self.assertLess(v_fixed, v_cont)
        self.assertLess(v_cont, v_pf)
        self.assertEqual(F(sp["value_of_state_contingency"]), F(112_500))
        self.assertEqual(F(sp["evpi_hindsight_gap"]), F(131_250))
        self.assertFalse(sp["optimal_state_contingent"]["stress_breach"])

    def test_15_repair15_catches_masked_breach_and_equity_leak(self):
        d1 = repair15.diagnose_repair(default_count=1, default_q=1, contractual_lag=4)
        self.assertEqual(d1["buggy_breach_quarters"], [1, 2, 3, 4])
        self.assertEqual(d1["repaired_breach_quarters"], [1, 2, 3, 4, 5])
        self.assertEqual(d1["masked_breach_quarters"], [5])
        q5 = d1["quarter_diffs"][4]
        self.assertTrue(q5["masked_breach"])
        self.assertGreater(q5["equity_cash_leaked_usd"], 600_000)
        self.assertGreater(q5["diversion_missed_usd"], 600_000)
        self.assertGreater(F(d1["cumulative_interim_equity_leaked"]), F(0))
        with self.assertRaises(ValueError):
            repair15.repaired_waterfall({1: 1}, recovery_lag=0)

    def test_16_transfer15_severn_bridge_clo(self):
        sb = transfer15.run_severn_bridge()
        self.assertEqual(sb["terms"]["currency"], "GBP")
        self.assertEqual(sb["terms"]["default_lag"], 6)
        self.assertEqual(sb["terms"]["oc_trigger_pct"], 110.0)
        # Extra GBP 2m Equity shields Mezzanine from 2-default Late Q7 loss
        self.assertEqual(F(sb["timing_2def"]["late_q7"]["summary"]["b_principal_loss"]), F(0))
        # On 3 defaults (16.5m loss > 12m Equity), Late Q7 impairs Mezzanine far more than Early Q1
        b_loss_early3 = F(sb["timing_3def"]["early_q1_3def"]["summary"]["b_principal_loss"])
        b_loss_late3 = F(sb["timing_3def"]["late_q7_3def"]["summary"]["b_principal_loss"])
        self.assertGreater(b_loss_late3, b_loss_early3)
        # 78/10/12 tranching shifts static attachment points: Mezz k>=3, Senior k>=5
        self.assertEqual(sb["correlation"]["independent"]["b_loss_min_k"], 3)
        self.assertEqual(sb["correlation"]["independent"]["a_loss_min_k"], 5)
        self.assertTrue(sb["correlation"]["expected_loss_identical"])

    def test_17_notebook_checker_executes_cleanly(self):
        proc = subprocess.run(
            [sys.executable, str(LAB_DIR / "check_stress15.py")],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        self.assertIn("repair & transfer verified", proc.stdout)

    def test_18_evidence_key_csv_matches_engine(self):
        key_path = EVIDENCE_DIR / "s15-key.csv"
        self.assertTrue(key_path.exists(), "evidence/s15-key.csv must exist")
        runs = stress15.run_scenarios_table()
        with key_path.open(newline="") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), len(runs))
        for row in rows:
            name = row["scenario"]
            res = runs[name]
            s = res["summary"]
            self.assertEqual(row["breach_quarters"], ";".join(map(str, res["breach_quarters"])))
            self.assertEqual(row["total_diversion"], f"{s['total_diversion_usd']:.2f}")
            self.assertEqual(row["eq_interim_cash"], f"{s['eq_interim_cash_usd']:.2f}")
            self.assertEqual(row["eq_terminal_cash"], f"{s['eq_terminal_cash_usd']:.2f}")
            self.assertEqual(row["eq_total_cash"], f"{s['eq_total_cash_usd']:.2f}")
            self.assertEqual(row["a_closing_pre_term"], f"{s['a_closing_pre_term_usd']:.2f}")
            self.assertEqual(row["b_principal_loss"], f"{s['b_principal_loss_usd']:.2f}")
            self.assertEqual(row["a_principal_loss"], f"{s['a_principal_loss_usd']:.2f}")


if __name__ == "__main__":
    unittest.main()
