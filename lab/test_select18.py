"""Comprehensive unittest suite for Chapter 18 constrained selection laboratory."""
import csv
import json
import subprocess
import sys
import unittest
from dataclasses import replace
from fractions import Fraction as F
from pathlib import Path

LAB_DIR = Path(__file__).resolve().parent
S18_DIR = LAB_DIR / "s18"
EVIDENCE_DIR = LAB_DIR.parent / "evidence"
if str(LAB_DIR) not in sys.path:
    sys.path.insert(0, str(LAB_DIR))

import oracle18
import select18


class TestFixturesValidationAndBoundaries(unittest.TestCase):
    def test_01_load_fixtures_and_schema(self):
        fixtures = select18.load_all(S18_DIR)
        self.assertEqual(len(fixtures["universe5"]), 5)
        self.assertEqual(len(fixtures["hidden_case"]), 3)
        self.assertEqual(len(fixtures["infeasible"]), 5)
        self.assertEqual([x.loan_id for x in fixtures["universe5"]], ["G1", "P1", "P2", "D1", "D2"])
        self.assertEqual([x.loan_id for x in fixtures["hidden_case"]], ["A", "B", "C"])
        self.assertEqual([x.loan_id for x in fixtures["infeasible"]], ["I1", "I2", "I3", "I4", "I5"])
        self.assertFalse(fixtures["hidden_case"][2].has_effective_rating)

    def test_02_input_validation_guards(self):
        loans = select18.load_loans(S18_DIR / "universe5.csv")
        bad_terms = [
            dict(select18.NORTH_QUAY_S18_U5, test_base=0),
            dict(select18.NORTH_QUAY_S18_U5, cash_budget=-1),
            dict(select18.NORTH_QUAY_S18_U5, min_deploy=11_000_000),
            dict(select18.NORTH_QUAY_S18_U5, existing_healthcare=-100),
            dict(select18.NORTH_QUAY_S18_U5, healthcare_cap_pct=F(120, 100)),
            dict(select18.NORTH_QUAY_S18_U5, max_wal=F(0)),
            dict(select18.NORTH_QUAY_S18_U5, obligor_cap=0),
        ]
        for t in bad_terms:
            with self.assertRaises(ValueError):
                select18.evaluate_subset([], t)
        with self.assertRaises(ValueError):
            select18.greedy_select(loans, select18.NORTH_QUAY_S18_U5, rank_by="unknown")
        with self.assertRaises(ValueError):
            select18.budget_capped_search(loans, select18.NORTH_QUAY_S18_U5, max_nodes=0)
        with self.assertRaises(ValueError):
            select18.verify_outside_optimiser(loans, ["NO_SUCH_LOAN"], select18.NORTH_QUAY_S18_U5)
        with self.assertRaises(ValueError):
            select18.verify_outside_optimiser(loans, ["P1", "P1"], select18.NORTH_QUAY_S18_U5)

    def test_03_inclusive_constraint_boundaries(self):
        loans = {x.loan_id: x for x in select18.load_loans(S18_DIR / "universe5.csv")}
        terms = dict(select18.NORTH_QUAY_S18_U5)

        # Exact boundaries PASS:
        # G1 hits exact healthcare cap (19m + 6m = 25m) and exact obligor cap (6m)
        ev_g1 = select18.evaluate_subset([loans["G1"]], terms)
        self.assertTrue(ev_g1["feasible"])
        self.assertEqual(ev_g1["healthcare_total"], 25_000_000)
        self.assertEqual(ev_g1["max_obligor_exposure"], 6_000_000)

        # Raising existing healthcare by $1 breaks G1 on healthcare_cap
        ev_hc_breach = select18.evaluate_subset(
            [loans["G1"]], dict(terms, existing_healthcare=19_000_001)
        )
        self.assertFalse(ev_hc_breach["feasible"])
        self.assertEqual(ev_hc_breach["binding_constraints"], ["healthcare_cap"])

        # Raising G1 existing obligor by $1 breaks G1 on obligor_cap
        g1_plus1 = replace(loans["G1"], existing_obligor_par=1)
        ev_obl_breach = select18.evaluate_subset([g1_plus1], terms)
        self.assertFalse(ev_obl_breach["feasible"])
        self.assertEqual(ev_obl_breach["binding_constraints"], ["obligor_cap"])

        # P1;D1 hits exact WAL boundary 3.00 yrs -> PASS
        ev_p1d1 = select18.evaluate_subset([loans["P1"], loans["D1"]], terms)
        self.assertTrue(ev_p1d1["feasible"])
        self.assertEqual(F(ev_p1d1["wal_years"]), F(3, 1))
        # Tightening max_wal by 0.001 breaks P1;D1 on max_wal
        ev_wal_breach = select18.evaluate_subset(
            [loans["P1"], loans["D1"]], dict(terms, max_wal=F(2999, 1000))
        )
        self.assertFalse(ev_wal_breach["feasible"])
        self.assertEqual(ev_wal_breach["binding_constraints"], ["max_wal"])

        # Exact WAS boundary 380 bp passes; 380.01 fails
        ev_was_exact = select18.evaluate_subset(
            [loans["P1"], loans["D1"]], dict(terms, min_was_bps=F(400, 1))
        )
        self.assertTrue(ev_was_exact["feasible"])
        ev_was_fail = select18.evaluate_subset(
            [loans["P1"], loans["D1"]], dict(terms, min_was_bps=F(40001, 100))
        )
        self.assertFalse(ev_was_fail["feasible"])
        self.assertEqual(ev_was_fail["binding_constraints"], ["min_was"])


class TestInvestigation4GreedyVsExact(unittest.TestCase):
    def setUp(self):
        self.loans = select18.load_loans(S18_DIR / "universe5.csv")
        self.inv4 = select18.run_investigation4(self.loans)

    def test_04_investigation4_exhaustive_32_subsets(self):
        ex = self.inv4["exhaustive"]
        self.assertEqual(ex["total_subsets"], 32)
        self.assertEqual(ex["checked_subsets"], 32)
        self.assertEqual(ex["status"], "OPTIMAL")
        self.assertEqual(ex["feasible_count"], 8)
        self.assertEqual(ex["infeasible_count"], 24)

        opt = ex["optimum"]
        self.assertEqual(opt["subset_label"], "P1;P2")
        self.assertEqual(F(opt["spread_dollars"]), F(430_000))
        self.assertEqual(F(opt["cash_spent"]), F(10_000_000))
        self.assertEqual(opt["healthcare_total"], 24_000_000)
        self.assertEqual(F(opt["was_bps"]), F(430, 1))
        self.assertEqual(F(opt["wal_years"]), F(11, 4))  # 2.75 yrs exact

    def test_05_investigation4_greedy_failure_bps_and_dollars(self):
        gbp = self.inv4["greedy_by_spread_bps"]
        gusd = self.inv4["greedy_by_spread_dollars"]
        cmp_d = self.inv4["comparison"]

        self.assertEqual(gbp["result"]["subset_label"], "G1")
        self.assertEqual(F(gbp["result"]["spread_dollars"]), F(294_000))
        self.assertEqual(gusd["result"]["subset_label"], "G1")
        self.assertEqual(F(gusd["result"]["spread_dollars"]), F(294_000))
        self.assertTrue(cmp_d["greedy_blocked_optimal_pair"])
        self.assertEqual(F(cmp_d["spread_dollar_advantage"]), F(136_000))
        self.assertGreater(F(self.inv4["exhaustive"]["optimum"]["combined_carry_dollars"]),
                           F(gbp["result"]["combined_carry_dollars"]))

        # Verify greedy trace logs exact rejection causes after G1 consumes healthcare room
        trace_by_id = {step["loan_id"]: step for step in gbp["trace"]}
        self.assertEqual(trace_by_id["G1"]["action"], "ACCEPTED")
        self.assertEqual(trace_by_id["D2"]["binding_constraints"], ["healthcare_cap"])
        self.assertEqual(trace_by_id["P1"]["binding_constraints"], ["cash_budget", "healthcare_cap"])
        self.assertEqual(trace_by_id["P2"]["binding_constraints"], ["cash_budget"])
        self.assertEqual(trace_by_id["D1"]["binding_constraints"], ["max_wal"])

    def test_06_investigation4_sole_binding_constraints_coverage(self):
        by_label = {r["subset_label"]: r for r in self.inv4["exhaustive"]["all_subsets"]}
        self.assertEqual(by_label["G1;P2"]["binding_constraints"], ["cash_budget"])
        self.assertEqual(by_label["G1;D2"]["binding_constraints"], ["healthcare_cap"])
        self.assertEqual(by_label["P1;D2"]["binding_constraints"], ["healthcare_cap"])
        self.assertEqual(by_label["G1;D1"]["binding_constraints"], ["max_wal"])
        self.assertEqual(by_label["P2;D1"]["binding_constraints"], ["max_wal"])
        self.assertEqual(by_label["P2;D2"]["binding_constraints"], ["obligor_cap"])
        self.assertEqual(by_label["D1"]["binding_constraints"], ["min_was", "max_wal"])

    def test_07_external_verification_outside_optimiser(self):
        ext_opt = select18.verify_outside_optimiser(
            self.loans, ["P1", "P2"], select18.NORTH_QUAY_S18_U5
        )
        self.assertTrue(ext_opt["verified_outside_optimiser"])
        self.assertTrue(ext_opt["feasible"])
        self.assertEqual(F(ext_opt["spread_dollars"]), F(430_000))
        self.assertTrue(ext_opt["linearisation_was_exact"])
        self.assertTrue(ext_opt["linearisation_wal_exact"])

        ext_fail = select18.verify_outside_optimiser(
            self.loans, ["G1", "D1"], select18.NORTH_QUAY_S18_U5
        )
        self.assertFalse(ext_fail["feasible"])
        self.assertEqual(ext_fail["binding_constraints"], ["max_wal"])


class TestHiddenAcceptanceCase(unittest.TestCase):
    def setUp(self):
        self.loans = select18.load_loans(S18_DIR / "hidden_case.csv")
        self.hidden = select18.run_hidden_case(self.loans)
        self.by_label = {r["subset_label"]: r for r in self.hidden["exhaustive"]["all_subsets"]}

    def test_08_hidden_case_pair_ab_rejected_no_silent_relaxation(self):
        self.assertTrue(self.by_label["A"]["feasible"])
        self.assertTrue(self.by_label["B"]["feasible"])
        self.assertFalse(self.by_label["A;B"]["feasible"])
        self.assertEqual(self.by_label["A;B"]["healthcare_total"], 26_000_000)
        self.assertEqual(self.by_label["A;B"]["binding_constraints"], ["healthcare_cap"])
        self.assertEqual(self.hidden["dispositions"]["pair_ab"]["action"], "REJECT")
        self.assertTrue(self.hidden["no_silent_sector_relaxation"])

    def test_09_hidden_case_unrated_c_referred_never_admitted(self):
        for label in ("C", "A;C", "B;C"):
            self.assertFalse(self.by_label[label]["feasible"])
            self.assertEqual(self.by_label[label]["disposition"], "REFER_UNRATED")
            self.assertEqual(self.by_label[label]["binding_constraints"], ["missing_effective_rating"])
        self.assertEqual(self.by_label["A;B;C"]["disposition"], "REJECT_AND_REFER_UNRATED")
        self.assertEqual(
            self.by_label["A;B;C"]["binding_constraints"],
            ["missing_effective_rating", "cash_budget", "healthcare_cap"],
        )

        # Even if an upstream feed erroneously sets eligible=True on unrated C,
        # missing effective rating MUST still block admission!
        c_spoofed = replace(self.loans[2], eligible=True)
        ev_spoof = select18.evaluate_subset([c_spoofed], select18.NORTH_QUAY_S18_HIDDEN)
        self.assertFalse(ev_spoof["feasible"])
        self.assertEqual(ev_spoof["disposition"], "REFER_UNRATED")
        self.assertEqual(ev_spoof["binding_constraints"], ["missing_effective_rating"])

    def test_10_hidden_case_retained_singletons_and_cash_value(self):
        disp = self.hidden["dispositions"]
        singletons = {r["subset"]: r for r in disp["retained_singletons"]}
        self.assertEqual(set(singletons.keys()), {"A", "B"})

        self.assertEqual(F(singletons["A"]["spread_dollars"]), F(135_000))
        self.assertEqual(F(singletons["A"]["cash_carry_dollars"]), F(175_000))
        self.assertEqual(F(singletons["A"]["combined_carry_dollars"]), F(310_000))
        self.assertEqual(F(singletons["A"]["incremental_carry_over_all_cash"]), F(60_000))

        self.assertEqual(F(singletons["B"]["spread_dollars"]), F(129_000))
        self.assertEqual(F(singletons["B"]["cash_carry_dollars"]), F(175_000))
        self.assertEqual(F(singletons["B"]["combined_carry_dollars"]), F(304_000))
        self.assertEqual(F(singletons["B"]["incremental_carry_over_all_cash"]), F(54_000))

        cash_bench = disp["hold_permitted_cash"]
        self.assertEqual(F(cash_bench["held_cash"]), F(10_000_000))
        self.assertEqual(F(cash_bench["cash_carry_dollars"]), F(250_000))
        self.assertEqual(cash_bench["healthcare_room_preserved"], 5_000_000)


class TestInfeasibilityAndTimeoutDistinction(unittest.TestCase):
    def setUp(self):
        self.inf_loans = select18.load_loans(S18_DIR / "infeasible.csv")
        self.u5_loans = select18.load_loans(S18_DIR / "universe5.csv")
        self.inf_res = select18.run_infeasibility_proof(self.inf_loans)

    def test_11_infeasibility_proof_all_32_subsets_fail(self):
        ex = self.inf_res["exhaustive"]
        self.assertEqual(ex["total_subsets"], 32)
        self.assertEqual(ex["checked_subsets"], 32)
        self.assertEqual(ex["feasible_count"], 0)
        self.assertEqual(ex["infeasible_count"], 32)
        self.assertEqual(ex["status"], "PROVEN_INFEASIBLE")
        self.assertIsNone(ex["optimum"])
        for rec in ex["all_subsets"]:
            self.assertFalse(rec["feasible"])
            self.assertGreaterEqual(len(rec["binding_constraints"]), 1)

    def test_12_monotone_upper_bound_failure_property(self):
        # Property: adding any loan to a subset already breaching cash_budget,
        # healthcare_cap, obligor_cap, or missing_effective_rating cannot restore feasibility.
        monotone_constraints = {
            "cash_budget",
            "healthcare_cap",
            "obligor_cap",
            "missing_effective_rating",
        }
        for loans, terms in (
            (self.u5_loans, select18.NORTH_QUAY_S18_U5),
            (self.inf_loans, select18.NORTH_QUAY_S18_INFEASIBLE),
        ):
            ex = select18.enumerate_all_subsets(loans, terms)
            by_mask = {r["index"]: r for r in ex["all_subsets"]}
            n = len(loans)
            for mask, rec in by_mask.items():
                if monotone_constraints.intersection(rec["binding_constraints"]):
                    for bit in range(n):
                        sup = mask | (1 << bit)
                        self.assertFalse(by_mask[sup]["feasible"])

    def test_13_proven_infeasibility_vs_solver_timeout(self):
        tvp = self.inf_res["timeout_vs_proof"]
        self.assertEqual(tvp["partial_8_nodes"]["status"], "TIMEOUT_NO_INCUMBENT")
        self.assertEqual(tvp["partial_8_nodes"]["unchecked_nodes"], 24)
        self.assertEqual(tvp["partial_16_nodes"]["status"], "TIMEOUT_NO_INCUMBENT")
        self.assertEqual(tvp["partial_16_nodes"]["unchecked_nodes"], 16)
        self.assertEqual(tvp["complete_32_nodes"]["status"], "PROVEN_INFEASIBLE")
        self.assertTrue(tvp["complete_32_nodes"]["exhausted"])

        # Crucial contrast: on FEASIBLE universe5.csv, stopping after 7 dense masks
        # (31..25) returns TIMEOUT_NO_INCUMBENT even though 8 feasible subsets exist,
        # and stopping after 8 dense masks (reaching 24 = D1;D2) returns a SUBOPTIMAL
        # incumbent (TIMEOUT_INCUMBENT_NOT_PROVEN_OPTIMAL, $324k vs $430k optimum)!
        u5_timeout_no_inc = select18.budget_capped_search(
            self.u5_loans, select18.NORTH_QUAY_S18_U5, max_nodes=7, start_order="desc_mask"
        )
        self.assertEqual(u5_timeout_no_inc["status"], "TIMEOUT_NO_INCUMBENT")
        self.assertFalse(u5_timeout_no_inc["exhausted"])

        u5_timeout_subopt = select18.budget_capped_search(
            self.u5_loans, select18.NORTH_QUAY_S18_U5, max_nodes=8, start_order="desc_mask"
        )
        self.assertEqual(u5_timeout_subopt["status"], "TIMEOUT_INCUMBENT_NOT_PROVEN_OPTIMAL")
        self.assertEqual(u5_timeout_subopt["incumbent_subset"], "D1;D2")
        self.assertEqual(F(u5_timeout_subopt["incumbent_spread_dollars"]), F(324_000))


class TestLinearisationOracleAndEvidence(unittest.TestCase):
    def test_14_linearisation_exact_identity_all_nonempty_subsets(self):
        fixtures = select18.load_all(S18_DIR)
        pairs = [
            (fixtures["universe5"], select18.NORTH_QUAY_S18_U5, 31),
            (fixtures["hidden_case"], select18.NORTH_QUAY_S18_HIDDEN, 7),
            (fixtures["infeasible"], select18.NORTH_QUAY_S18_INFEASIBLE, 31),
        ]
        for loans, terms, expected_nonempty in pairs:
            ver = select18.verify_weighted_average_linearisation(loans, terms)
            self.assertEqual(ver["non_empty_subsets_verified"], expected_nonempty)
            self.assertTrue(ver["all_identities_exact"])
            self.assertTrue(ver["all_equivalences_hold"])

    def test_15_linearisation_zero_and_negative_denominator_guards(self):
        # Zero denominator (empty basket): raw linear slack is 0 >= 0, yet ratio is undefined!
        zero_was = select18.check_linearised_weighted_average([], [], F(380), direction="ge")
        self.assertFalse(zero_was["denominator_positive"])
        self.assertFalse(zero_was["ratio_defined"])
        self.assertIsNone(zero_was["direct_ratio"])
        self.assertTrue(zero_was["raw_linear_passes_if_unguarded"])

        # Negative denominator counterexample reverses the inequality sign!
        neg = select18.negative_denominator_counterexample()
        self.assertEqual(F(neg["denominator"]), F(-6))
        self.assertFalse(neg["denominator_positive"])
        self.assertEqual(F(neg["direct_ratio"]), F(600))
        self.assertTrue(neg["direct_passes"])
        self.assertEqual(F(neg["linear_slack"]), F(-1320))
        self.assertFalse(neg["linear_passes"])
        self.assertFalse(neg["equivalence_holds"])

    def test_16_oracle18_independent_cross_check_all_72_subsets(self):
        orc = oracle18.verify_all(S18_DIR)
        rep = select18.build_full_report(S18_DIR)

        checks = [
            (rep["investigation4"]["exhaustive"]["all_subsets"], orc["u5_all"]),
            (rep["hidden_case"]["exhaustive"]["all_subsets"], orc["h_all"]),
            (rep["infeasibility_proof"]["exhaustive"]["all_subsets"], orc["inf_all"]),
        ]
        total_checked = 0
        for s_list, o_list in checks:
            self.assertEqual(len(s_list), len(o_list))
            for s_rec, o_rec in zip(s_list, o_list):
                total_checked += 1
                self.assertEqual(tuple(s_rec["loan_ids"]), o_rec["ids"])
                self.assertEqual(s_rec["feasible"], o_rec["feasible"])
                self.assertEqual(s_rec["binding_constraints"], o_rec["fails"])
                self.assertEqual(F(s_rec["spread_dollars"]), o_rec["spread_usd"])
                self.assertEqual(F(s_rec["cash_carry_dollars"]), o_rec["cash_carry"])
                self.assertEqual(s_rec["healthcare_total"], o_rec["hc_tot"])
                if o_rec["was"] is None:
                    self.assertIsNone(s_rec["was_bps"])
                    self.assertIsNone(s_rec["wal_years"])
                else:
                    self.assertEqual(F(s_rec["was_bps"]), o_rec["was"])
                    self.assertEqual(F(s_rec["wal_years"]), o_rec["wal"])
        self.assertEqual(total_checked, 72)

    def test_17_evidence_files_reproducible_and_match_blank(self):
        json_path = EVIDENCE_DIR / "select18.json"
        orc_path = EVIDENCE_DIR / "oracle18.txt"
        key_path = EVIDENCE_DIR / "s18-key.csv"
        blank_path = S18_DIR / "blank.csv"

        self.assertTrue(json_path.exists())
        self.assertTrue(orc_path.exists())
        self.assertTrue(key_path.exists())
        self.assertTrue(blank_path.exists())

        saved_json = json.loads(json_path.read_text(encoding="utf-8"))
        fresh_json = select18.build_full_report(S18_DIR)
        self.assertEqual(saved_json, fresh_json)

        saved_orc = orc_path.read_text(encoding="utf-8")
        fresh_orc = oracle18.format_report(oracle18.verify_all(S18_DIR))
        self.assertEqual(saved_orc, fresh_orc)

        with blank_path.open(newline="", encoding="utf-8") as bf:
            blank_rows = list(csv.DictReader(bf))
        with key_path.open(newline="", encoding="utf-8") as kf:
            key_rows = list(csv.DictReader(kf))
        self.assertEqual(len(blank_rows), len(key_rows))
        self.assertEqual(
            [(r["case_id"], r["subset"]) for r in blank_rows],
            [(r["case_id"], r["subset"]) for r in key_rows],
        )

    def test_18_cli_entrypoints_exit_zero(self):
        for script, marker in (
            (LAB_DIR / "select18.py", "exact=P1;P2"),
            (LAB_DIR / "oracle18.py", "ALL ORACLE CHECKS PASSED"),
        ):
            proc = subprocess.run(
                [sys.executable, str(script)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn(marker, proc.stdout)


if __name__ == "__main__":
    unittest.main()
