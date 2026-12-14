"""Comprehensive unit, stress, filtration, clairvoyance, whipsaw, and oracle tests for Chapter 27."""
from __future__ import annotations

import ast
import csv
import json
import sys
import tempfile
import unittest
from fractions import Fraction as F
from pathlib import Path

LAB_DIR = Path(__file__).resolve().parent
P27_DIR = LAB_DIR / "p27"
EVIDENCE_DIR = LAB_DIR.parent / "evidence"
if str(LAB_DIR) not in sys.path:
    sys.path.insert(0, str(LAB_DIR))

import oracle27
import practicum27


class TestP27FixturesAndValidation(unittest.TestCase):
    def test_01_load_primary_and_alt_scenarios_and_blank_alignment(self):
        prim = practicum27.load_scenarios(P27_DIR / "states.csv")
        alt = practicum27.load_scenarios(P27_DIR / "alt_states.csv")
        self.assertEqual(len(prim), 4)
        self.assertEqual(len(alt), 4)
        self.assertEqual(sum((s["prob"] for s in prim), F(0)), 1)
        self.assertEqual(sum((s["prob"] for s in alt), F(0)), 1)

        with (P27_DIR / "blank.csv").open(encoding="utf-8", newline="") as f:
            blank_ids = [r["case_id"] for r in csv.DictReader(f)]
        with (EVIDENCE_DIR / "p27-key.csv").open(encoding="utf-8", newline="") as f:
            key_ids = [r["case_id"] for r in csv.DictReader(f)]
        self.assertEqual(len(blank_ids), 22)
        self.assertEqual(blank_ids, key_ids)

    def test_02_strict_parsers_reject_invalid_inputs(self):
        with self.assertRaises(ValueError):
            practicum27.parse_nonneg_int(-5, "prepay")
        with self.assertRaises(ValueError):
            practicum27.parse_nonneg_int(True, "prepay")
        with self.assertRaises(ValueError):
            practicum27.parse_pos_int(0, "price_bp")
        with self.assertRaises(ValueError):
            practicum27.parse_bool("yes", "flag")
        with self.assertRaises(ValueError):
            practicum27.parse_utc("2027-07-15T12:00:00")  # missing Z
        with self.assertRaises(ValueError):
            practicum27.evaluate_stressed_action(
                practicum27.STRESS_ENVIRONMENTS["ENV1_BENIGN_BASELINE"], "INVALID_ACTION"
            )
        with self.assertRaises(ValueError):
            practicum27.solve_practicum(
                practicum27.load_scenarios(), whipsaw_probs=[F(1, 2), F(1, 2), F(1, 2), F(1, 2)]
            )

    def test_03_filtration_leakage_detector_rejects_anticipative_pd1_csv(self):
        with (P27_DIR / "states.csv").open(encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
            fieldnames = list(rows[0].keys())
        # Corrupt S4_STRESS_PERSIST so its PD1 offer price differs from S3_STRESS_REBOUND (look-ahead leak!)
        rows[3]["pd1_offer_price_bp"] = "8800"
        with tempfile.TemporaryDirectory() as tmpdir:
            bad_csv = Path(tmpdir) / "leaky_states.csv"
            with bad_csv.open("w", encoding="utf-8", newline="") as f:
                w = csv.DictWriter(f, fieldnames=fieldnames)
                w.writeheader()
                w.writerows(rows)
            with self.assertRaises(ValueError) as ctx:
                practicum27.load_scenarios(bad_csv)
            self.assertIn("FILTRATION_LEAKAGE", str(ctx.exception))


class TestP27PartAStressedReinvestment(unittest.TestCase):
    def setUp(self):
        self.part_a = practicum27.run_stressed_reinvestment_comparison()

    def test_04_part_a_benign_baseline_equity_vs_senior_tradeoff(self):
        env = self.part_a["environments"]["ENV1_BENIGN_BASELINE"]
        cash = env["actions"]["HOLD_CASH"]
        buy = env["actions"]["PURCHASE_LOAN"]
        pay = env["actions"]["CONTRACTUAL_PAYDOWN"]

        self.assertEqual(F(buy["equity_total_exact"]), F(15_300_000))
        self.assertEqual(F(pay["equity_total_exact"]), F(14_500_000))
        self.assertEqual(F(cash["equity_total_exact"]), F(14_100_000))
        self.assertEqual(env["equity_winner"], "PURCHASE_LOAN")
        self.assertEqual(env["senior_safety_winner"], "CONTRACTUAL_PAYDOWN")
        self.assertTrue(env["equity_senior_conflict"])
        self.assertEqual(pay["min_oc_pct"], "112.50%")
        self.assertEqual(F(pay["senior_a_wal_exact"]), F(7, 2))
        self.assertEqual(F(buy["senior_a_wal_exact"]), F(4, 1))
        for r in (cash, buy, pay):
            self.assertTrue(r["cash_conserved"])
            self.assertEqual(F(r["senior_a_loss_exact"]), F(0))

    def test_05_part_a_coherent_stress_reversal_and_stranded_cash(self):
        env = self.part_a["environments"]["ENV2_COHERENT_STRESS"]
        cash = env["actions"]["HOLD_CASH"]
        buy = env["actions"]["PURCHASE_LOAN"]
        pay = env["actions"]["CONTRACTUAL_PAYDOWN"]

        # Reduced offer availability leaves USD 3m stranded under PURCHASE_LOAN (12m prepay - 9m cap)
        self.assertEqual(F(buy["deployed_purchase_cost_exact"]), F(9_000_000))
        self.assertEqual(F(buy["stranded_cash_exact"]), F(3_000_000))

        # Equity reverses under coherent stress: PAYDOWN > HOLD_CASH > PURCHASE_LOAN
        self.assertEqual(F(pay["equity_total_exact"]), F(7_357_810))
        self.assertEqual(F(cash["equity_total_exact"]), F(34_612_944, 5))
        self.assertEqual(F(buy["equity_total_exact"]), F(6_750_293))
        self.assertGreater(F(pay["equity_total_exact"]), F(cash["equity_total_exact"]))
        self.assertGreater(F(cash["equity_total_exact"]), F(buy["equity_total_exact"]))

        # Par-build masking: PURCHASE_LOAN temporarily avoids Period 1 OC breach then drops to worst min OC (100.89%)
        self.assertFalse(buy["periods"][0]["oc_breach"])
        self.assertTrue(cash["periods"][0]["oc_breach"])
        self.assertEqual(buy["min_oc_pct"], "100.89%")
        self.assertLess(F(buy["min_oc_exact"]), F(pay["min_oc_exact"]))
        self.assertLess(F(buy["min_oc_exact"]), F(cash["min_oc_exact"]))

    def test_06_part_a_tail_impairment_senior_risk_shifting(self):
        env = self.part_a["environments"]["ENV3_TAIL_IMPAIRMENT"]
        cash = env["actions"]["HOLD_CASH"]
        buy = env["actions"]["PURCHASE_LOAN"]
        pay = env["actions"]["CONTRACTUAL_PAYDOWN"]

        # Equity is wiped out (0) across all three -> classic asset-substitution indifference at zero floor
        self.assertEqual(env["equity_winner"], "TIE_AT_ZERO")
        self.assertEqual(F(cash["equity_total_exact"]), F(0))
        self.assertEqual(F(buy["equity_total_exact"]), F(0))
        self.assertEqual(F(pay["equity_total_exact"]), F(0))

        # Senior Class A suffers sharply higher principal impairment under PURCHASE_LOAN (+USD 1,160,000 vs PAYDOWN)
        self.assertEqual(F(pay["senior_a_loss_exact"]), F(2_155_000))
        self.assertEqual(F(cash["senior_a_loss_exact"]), F(2_275_000))
        self.assertEqual(F(buy["senior_a_loss_exact"]), F(3_315_000))
        self.assertEqual(F(env["switch_paydown_to_purchase"]["senior_a_loss_delta_exact"]), F(1_160_000))
        self.assertEqual(env["senior_safety_winner"], "CONTRACTUAL_PAYDOWN")

    def test_07_part_a_stress_with_rebound_equity_senior_conflict(self):
        env = self.part_a["environments"]["ENV4_STRESS_WITH_REBOUND"]
        buy = env["actions"]["PURCHASE_LOAN"]
        pay = env["actions"]["CONTRACTUAL_PAYDOWN"]
        cash = env["actions"]["HOLD_CASH"]

        # Same opening stress followed by rebound: Equity gains +1,960,000 from switching PAYDOWN -> BUY
        self.assertEqual(F(buy["equity_total_exact"]), F(14_084_000))
        self.assertEqual(F(pay["equity_total_exact"]), F(12_124_000))
        self.assertEqual(F(cash["equity_total_exact"]), F(11_695_000))
        self.assertEqual(F(env["switch_paydown_to_purchase"]["equity_delta_exact"]), F(1_960_000))
        self.assertTrue(env["equity_senior_conflict"])
        # Senior WAL lengthens (+0.60 periods) under PURCHASE_LOAN with zero upside participation
        self.assertGreater(F(buy["senior_a_wal_exact"]), F(pay["senior_a_wal_exact"]))
        self.assertEqual(F(env["switch_paydown_to_purchase"]["senior_a_wal_delta_exact"]), F(3, 5))

    def test_08_part_a_discount_obligation_threshold_carry_rule(self):
        # Buying at 80% (< 85% threshold) MUST carry at cost (9m), NOT par (11.25m), in Period 1 OC
        env_disc = dict(practicum27.STRESS_ENVIRONMENTS["ENV2_COHERENT_STRESS"])
        env_disc["offer_price_bp"] = 8_000
        env_parbuild = dict(practicum27.STRESS_ENVIRONMENTS["ENV2_COHERENT_STRESS"])
        env_parbuild["offer_price_bp"] = 9_000

        r_disc = practicum27.evaluate_stressed_action(env_disc, "PURCHASE_LOAN")
        r_pb = practicum27.evaluate_stressed_action(env_parbuild, "PURCHASE_LOAN")

        # At 80% price (< 85% discount rule), adjusted collateral carries new loan at 9m cost instead of 10m par
        adj_p1_disc = F(r_disc["periods"][0]["adjusted_collateral"])
        adj_p1_pb = F(r_pb["periods"][0]["adjusted_collateral"])
        self.assertEqual(adj_p1_pb - adj_p1_disc, F(1_000_000))
        self.assertTrue(r_disc["periods"][0]["oc_breach"])
        self.assertFalse(r_pb["periods"][0]["oc_breach"])


class TestP27PartBCommissionedPracticum(unittest.TestCase):
    def setUp(self):
        self.prim_scenarios = practicum27.load_scenarios(P27_DIR / "states.csv")
        self.alt_scenarios = practicum27.load_scenarios(P27_DIR / "alt_states.csv")
        self.prim = practicum27.solve_practicum(self.prim_scenarios, deal=practicum27.NORTH_QUAY_DEAL, dataset_name="states.csv")
        self.alt = practicum27.solve_practicum(self.alt_scenarios, deal=practicum27.SEVERN_BRIDGE_DEAL, dataset_name="alt_states.csv")

    def test_09_part_b_two_date_conservation_and_delayed_recovery_sensitivity(self):
        for sc in self.prim_scenarios:
            for a1 in practicum27.ACTIONS:
                for a2 in practicum27.ACTIONS:
                    r = practicum27.evaluate_two_date_path(sc, a1, a2, practicum27.NORTH_QUAY_DEAL)
                    self.assertTrue(r["conserved"])

        # Delaying PD1 workout recovery in S3_STRESS_REBOUND removes USD 2m of PD2 deployable cash
        s3 = dict(self.prim_scenarios[2])
        r_timely = practicum27.evaluate_two_date_path(s3, "PURCHASE_LOAN", "PURCHASE_LOAN")
        s3_delayed = dict(s3, pd1_workout_recovery_arrives_pd2=False)
        r_delayed = practicum27.evaluate_two_date_path(s3_delayed, "PURCHASE_LOAN", "PURCHASE_LOAN")
        self.assertEqual(r_timely["rec1_arrived_pd2"], F(2_000_000))
        self.assertEqual(r_delayed["rec1_arrived_pd2"], F(0))
        self.assertGreater(r_timely["eq_total"], r_delayed["eq_total"])

    def test_10_part_b_primary_fixed_vs_contingent_vs_perfect_foresight_hierarchy(self):
        pc = self.prim["policy_comparison"]
        dec = self.prim["decomposition"]

        ev_fixed = F(pc["optimal_fixed"]["expected_equity_exact"])
        ev_cont = F(pc["optimal_contingent"]["expected_equity_exact"])
        ev_pf = F(pc["perfect_foresight"]["expected_equity_exact"])

        self.assertEqual(ev_fixed, F(17_340_875, 2))
        self.assertEqual(ev_cont, F(17_642_225, 2))
        self.assertEqual(ev_pf, F(18_030_625, 2))
        self.assertGreater(ev_pf, ev_cont)
        self.assertGreater(ev_cont, ev_fixed)

        self.assertEqual(F(dec["value_of_adaptation_exact"]), F(150_675))
        self.assertEqual(F(dec["illusory_clairvoyance_premium_exact"]), F(194_200))
        self.assertEqual(F(dec["naive_hindsight_total_gain_exact"]), F(344_875))
        self.assertGreater(dec["clairvoyance_share_of_hindsight_pct"], 50.0)
        self.assertTrue(dec["inequality_verified"])

    def test_11_part_b_contingent_policy_respects_f1_non_anticipation(self):
        cont = self.prim["policy_comparison"]["optimal_contingent"]
        pf = self.prim["policy_comparison"]["perfect_foresight"]

        # Implementable policy MUST pick identical a1 across scenarios sharing a pd1_state
        self.assertEqual(
            cont["per_scenario"]["S1_CALM_BENIGN"]["a1"],
            cont["per_scenario"]["S2_CALM_LATE_SHOCK"]["a1"],
        )
        self.assertEqual(
            cont["per_scenario"]["S3_STRESS_REBOUND"]["a1"],
            cont["per_scenario"]["S4_STRESS_PERSIST"]["a1"],
        )
        self.assertEqual(cont["a1_by_pd1_state"], {"PD1_CALM": "PURCHASE_LOAN", "PD1_STRESS": "CONTRACTUAL_PAYDOWN"})

        # Perfect foresight cheats by splitting a1 within BOTH PD1_CALM and PD1_STRESS!
        self.assertNotEqual(
            pf["per_scenario"]["S1_CALM_BENIGN"]["a1"],
            pf["per_scenario"]["S2_CALM_LATE_SHOCK"]["a1"],
        )
        self.assertNotEqual(
            pf["per_scenario"]["S3_STRESS_REBOUND"]["a1"],
            pf["per_scenario"]["S4_STRESS_PERSIST"]["a1"],
        )

    def test_12_part_b_pd1_only_contingent_intermediate_bound(self):
        pc = self.prim["policy_comparison"]
        ev_fixed = F(pc["optimal_fixed"]["expected_equity_exact"])
        ev_pd1 = F(pc["pd1_only_contingent"]["expected_equity_exact"])
        ev_cont = F(pc["optimal_contingent"]["expected_equity_exact"])
        ev_pf = F(pc["perfect_foresight"]["expected_equity_exact"])
        self.assertLessEqual(ev_fixed, ev_pd1)
        self.assertLessEqual(ev_pd1, ev_cont)
        self.assertLessEqual(ev_cont, ev_pf)

    def test_13_part_b_whipsaw_false_signal_regime_contingent_strictly_loses(self):
        ws = self.prim["losing_regimes"]["whipsaw_false_signal"]
        cont_ev = F(ws["deployed_contingent_policy"]["expected_equity_exact"])
        fixed_ev = F(ws["simple_fixed_buy_buy"]["expected_equity_exact"])
        delta = F(ws["contingent_minus_fixed_exact"])

        self.assertEqual(cont_ev, F(10_747_575))
        self.assertEqual(fixed_ev, F(11_352_075))
        self.assertEqual(delta, F(-604_500))
        self.assertLess(cont_ev, fixed_ev)
        self.assertTrue(ws["contingent_loses_to_fixed"])

    def test_14_part_b_switching_friction_dominance_breakeven(self):
        sf = self.prim["losing_regimes"]["switching_friction_dominance"]
        self.assertEqual(F(sf["breakeven_flat_governance_cost_exact"]), F(150_675))
        self.assertEqual(F(sf["net_contingent_minus_fixed_exact"]), F(-50_000))
        self.assertTrue(sf["net_contingent_loses_to_fixed"])

    def test_15_independent_second_dataset_alt_states_reproducibility(self):
        pc = self.alt["policy_comparison"]
        dec = self.alt["decomposition"]
        ws = self.alt["losing_regimes"]["whipsaw_false_signal"]

        self.assertEqual(self.alt["currency"], "GBP")
        self.assertEqual(F(pc["optimal_fixed"]["expected_equity_exact"]), F(19_043_625, 2))
        self.assertEqual(F(pc["optimal_contingent"]["expected_equity_exact"]), F(19_333_675, 2))
        self.assertEqual(F(pc["perfect_foresight"]["expected_equity_exact"]), F(39_627_815, 4))
        self.assertEqual(F(dec["value_of_adaptation_exact"]), F(145_025))
        self.assertEqual(F(dec["illusory_clairvoyance_premium_exact"]), F(960_465, 4))
        self.assertTrue(dec["inequality_verified"])

        # HOLD_CASH emerges explicitly as optimal PF PD1 dry-powder strategy in ALT2_CALM_SUDDEN!
        self.assertEqual(pc["perfect_foresight"]["actions_by_scenario"]["ALT2_CALM_SUDDEN"], ["HOLD_CASH", "PURCHASE_LOAN"])

        # Whipsaw loss reproduced independently on Severn Bridge CLO GBP!
        self.assertEqual(F(ws["contingent_minus_fixed_exact"]), F(-474_525))
        self.assertTrue(ws["contingent_loses_to_fixed"])


class TestP27OracleIndependenceAndEvidenceTieOut(unittest.TestCase):
    def test_16_oracle_independence_no_practicum27_import(self):
        source = (LAB_DIR / "oracle27.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        imported: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported.add(alias.name)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module)
        self.assertNotIn("practicum27", imported)

    def test_17_independent_oracle_exhaustive_729_policy_census_and_tie_out(self):
        res = oracle27.run_oracle(write_report=False)
        self.assertEqual(res["part_a_cases"], 12)
        self.assertEqual(res["nq1_policies_checked"], 738)  # 9 fixed + 729 contingent
        self.assertEqual(res["alt_policies_checked"], 738)
        self.assertEqual(res["matched_rows"], 22)
        self.assertIn("ALL CHAPTER 27 ORACLE CHECKS PASSED", res["report"])

    def test_18_evidence_pack_files_exist_and_match_live_computation(self):
        json_path = EVIDENCE_DIR / "practicum27.json"
        key_path = EVIDENCE_DIR / "p27-key.csv"
        oracle_path = EVIDENCE_DIR / "oracle27.txt"
        self.assertTrue(json_path.is_file())
        self.assertTrue(key_path.is_file())
        self.assertTrue(oracle_path.is_file())

        disk_payload = json.loads(json_path.read_text(encoding="utf-8"))
        live_payload, live_rows = practicum27.build_evidence_pack()
        self.assertEqual(disk_payload, live_payload)

        with key_path.open(encoding="utf-8", newline="") as f:
            disk_rows = list(csv.DictReader(f))
        self.assertEqual(disk_rows, live_rows)
        self.assertIn("ALL CHAPTER 27 ORACLE CHECKS PASSED", oracle_path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
