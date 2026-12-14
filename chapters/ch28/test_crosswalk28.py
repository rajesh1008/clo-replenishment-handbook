"""Comprehensive unit, crosswalk, decomposition, institutional-transfer, and oracle tests for Chapter 28."""
from __future__ import annotations

import csv
import json
import sys
import unittest
from fractions import Fraction as F
from pathlib import Path

LAB_DIR = Path(__file__).resolve().parent
T28_DIR = LAB_DIR / "t28"
EVIDENCE_DIR = LAB_DIR.parent / "evidence"
if str(LAB_DIR) not in sys.path:
    sys.path.insert(0, str(LAB_DIR))

import crosswalk28
import oracle28


class TestT28FixturesAndParsers(unittest.TestCase):
    def setUp(self):
        self.data = crosswalk28.load_fixture()

    def test_01_fixture_structure_and_blank_worksheet_alignment(self):
        self.assertEqual(self.data["metadata"]["branch"], "T28")
        self.assertEqual(set(self.data["deals"].keys()), {"NQ1", "SHC", "ALDER_CONDUIT"})
        self.assertEqual(len(self.data["portfolios"]["P_BASE"]["loans"]), 16)
        self.assertEqual(
            sum(ln["par_usd"] for ln in self.data["portfolios"]["P_BASE"]["loans"]),
            80_000_000,
        )
        self.assertEqual(self.data["portfolios"]["P_BASE"]["principal_cash_usd"], 20_000_000)

        with (T28_DIR / "blank.csv").open(encoding="utf-8", newline="") as f:
            reader = csv.DictReader(f)
            self.assertEqual(tuple(reader.fieldnames or ()), crosswalk28.KEY_CSV_COLUMNS)
            blank_ids = [r["scenario_id"] for r in reader]
        expected_ids = [s["scenario_id"] for s in crosswalk28.BENCHMARK_SCENARIOS]
        self.assertEqual(blank_ids, expected_ids)
        self.assertEqual(len(blank_ids), 18)

    def test_02_strict_parsers_reject_invalid_inputs(self):
        with self.assertRaises(ValueError):
            crosswalk28.parse_nonneg_int(-100, "par_usd")
        with self.assertRaises(ValueError):
            crosswalk28.parse_nonneg_int(True, "par_usd")
        with self.assertRaises(ValueError):
            crosswalk28.parse_nonneg_int("12.5", "par_usd")
        with self.assertRaises(ValueError):
            crosswalk28.parse_iso_date("2027/07/12", "trade_date")
        with self.assertRaises(ValueError):
            crosswalk28.parse_utc("2027-07-12T12:00:00", "as_of_utc")
        with self.assertRaises(ValueError):
            crosswalk28.evaluate_scenario(self.data, "UNKNOWN_DEAL", "P_BASE", "NO_TRADE")
        with self.assertRaises(ValueError):
            crosswalk28.evaluate_scenario(self.data, "NQ1", "UNKNOWN_POOL", "NO_TRADE")
        with self.assertRaises(ValueError):
            crosswalk28.evaluate_scenario(self.data, "NQ1", "P_BASE", "UNKNOWN_CAND")


class TestT28SamePortfolioDocumentTermCrosswalk(unittest.TestCase):
    def setUp(self):
        self.data = crosswalk28.load_fixture()

    def test_03_baseline_same_portfolio_denominator_shift(self):
        r_nq1 = crosswalk28.evaluate_scenario(self.data, "NQ1", "P_BASE", "NO_TRADE")
        r_shc = crosswalk28.evaluate_scenario(self.data, "SHC", "P_BASE", "NO_TRADE")

        self.assertEqual(r_nq1["concentration_denom_usd"], 100_000_000)
        self.assertEqual(r_nq1["healthcare_share_exact"], "1/5")
        self.assertEqual(r_nq1["max_obligor_share_exact"], "1/20")
        self.assertEqual(r_nq1["overall_status"], "PASS")

        # Acceptance challenge: re-running exact same P_BASE on SHC's invested-only denominator
        self.assertEqual(r_shc["concentration_denom_usd"], 80_000_000)
        self.assertEqual(r_shc["healthcare_share_exact"], "1/4")
        self.assertEqual(r_shc["max_obligor_share_exact"], "1/16")
        self.assertEqual(r_shc["overall_status"], "PASS")

    def test_04_c1_healthcare_denominator_trap_flips_pass_to_fail(self):
        r_nq1 = crosswalk28.evaluate_scenario(self.data, "NQ1", "P_BASE", "C1_HC_DENOM_TRAP")
        r_shc = crosswalk28.evaluate_scenario(self.data, "SHC", "P_BASE", "C1_HC_DENOM_TRAP")

        self.assertEqual(r_nq1["overall_status"], "PASS")
        self.assertEqual(r_nq1["healthcare_share_exact"], "1/4")

        self.assertEqual(r_shc["overall_status"], "FAIL")
        self.assertEqual(r_shc["concentration_denom_usd"], 85_000_000)
        self.assertEqual(r_shc["healthcare_share_exact"], "5/17")
        self.assertIn("CONCENTRATION_BREACH:HEALTHCARE", r_shc["failure_codes"])

    def test_05_c2_clean_industrial_passes_and_dilutes_shc_healthcare(self):
        r_shc = crosswalk28.evaluate_scenario(self.data, "SHC", "P_BASE", "C2_IND_CLEAN")
        self.assertEqual(r_shc["overall_status"], "PASS")
        self.assertEqual(r_shc["concentration_denom_usd"], 85_000_000)
        self.assertEqual(r_shc["healthcare_share_exact"], "4/17")
        self.assertLess(F(r_shc["healthcare_share_exact"]), F(1, 4))

    def test_06_c3_wal_clock_date_trap_flips_pass_to_fail_by_exact_7_days(self):
        r_nq1 = crosswalk28.evaluate_scenario(self.data, "NQ1", "P_BASE", "C3_WAL_DATE_TRAP")
        r_shc = crosswalk28.evaluate_scenario(self.data, "SHC", "P_BASE", "C3_WAL_DATE_TRAP")

        self.assertEqual(r_nq1["wal_basis"], "settlement_date")
        self.assertEqual(r_nq1["wal_exact_years"], "1093/365")
        self.assertTrue(r_nq1["wal_pass"])
        self.assertEqual(r_nq1["overall_status"], "PASS")

        self.assertEqual(r_shc["wal_basis"], "trade_date")
        self.assertEqual(r_shc["wal_exact_years"], "220/73")  # 1100/365 reduced
        self.assertFalse(r_shc["wal_pass"])
        self.assertEqual(r_shc["overall_status"], "FAIL")
        self.assertIn("WAL_BREACH:TRADE_DATE", r_shc["failure_codes"])
        self.assertEqual(F(r_shc["wal_exact_years"]) - F(r_nq1["wal_exact_years"]), F(7, 365))

    def test_07_c4_domicile_whitelist_trap_blocks_de_in_shc_only(self):
        r_nq1 = crosswalk28.evaluate_scenario(self.data, "NQ1", "P_BASE", "C4_DOMICILE_TRAP")
        r_shc = crosswalk28.evaluate_scenario(self.data, "SHC", "P_BASE", "C4_DOMICILE_TRAP")

        self.assertTrue(r_nq1["eligibility_pass"])
        self.assertEqual(r_nq1["overall_status"], "PASS")

        self.assertFalse(r_shc["eligibility_pass"])
        self.assertEqual(r_shc["overall_status"], "FAIL")
        self.assertEqual(r_shc["failure_codes"], ["DOMICILE_INELIGIBLE:DE"])
        # All numeric tests still pass in SHC; domicile is the sole gate blocking the trade
        self.assertTrue(r_shc["healthcare_pass"])
        self.assertTrue(r_shc["obligor_pass"])
        self.assertTrue(r_shc["wal_pass"])
        self.assertTrue(r_shc["oc_detail"]["oc_pass"])

    def test_08_c5_obligor_denominator_trap_flips_pass_to_fail(self):
        r_nq1 = crosswalk28.evaluate_scenario(self.data, "NQ1", "P_BASE", "C5_OBLIGOR_DENOM_TRAP")
        r_shc = crosswalk28.evaluate_scenario(self.data, "SHC", "P_BASE", "C5_OBLIGOR_DENOM_TRAP")

        self.assertEqual(r_nq1["max_obligor_id"], "OBL_05")
        self.assertEqual(r_nq1["max_obligor_share_exact"], "3/50")
        self.assertEqual(r_nq1["overall_status"], "PASS")

        self.assertEqual(r_shc["max_obligor_id"], "OBL_05")
        self.assertEqual(r_shc["concentration_denom_usd"], 81_000_000)
        self.assertEqual(r_shc["max_obligor_share_exact"], "2/27")
        self.assertEqual(r_shc["overall_status"], "FAIL")
        self.assertIn("CONCENTRATION_BREACH:SINGLE_OBLIGOR:OBL_05", r_shc["failure_codes"])


class TestT28OCTriggerAndCureMechanics(unittest.TestCase):
    def setUp(self):
        self.data = crosswalk28.load_fixture()

    def test_09_stress_109_isolates_oc_trigger_110_vs_108(self):
        r_nq1 = crosswalk28.evaluate_scenario(self.data, "NQ1", "P_STRESS_109", "NO_TRADE")
        r_shc = crosswalk28.evaluate_scenario(self.data, "SHC", "P_STRESS_109", "NO_TRADE")

        self.assertEqual(r_nq1["oc_or_bb_ratio_exact"], "109/100")
        self.assertEqual(r_nq1["overall_status"], "FAIL")
        self.assertEqual(r_nq1["cure_diversion_or_call_usd"], 2_500_000)
        self.assertEqual(r_nq1["equity_payout_usd"], 0)
        self.assertEqual(r_nq1["oc_detail"]["post_cure_class_a_par_usd"], 77_500_000)

        self.assertEqual(r_shc["oc_or_bb_ratio_exact"], "109/100")
        self.assertEqual(r_shc["overall_status"], "PASS")
        self.assertEqual(r_shc["cure_diversion_or_call_usd"], 0)
        self.assertEqual(r_shc["equity_payout_usd"], 2_500_000)

    def test_10_stress_107_isolates_sweep_vs_par_flush_restore_cure(self):
        r_nq1 = crosswalk28.evaluate_scenario(self.data, "NQ1", "P_STRESS_107", "NO_TRADE")
        r_shc = crosswalk28.evaluate_scenario(self.data, "SHC", "P_STRESS_107", "NO_TRADE")

        # NQ1: full sweep cure deleverages Class A to 77.5m, pays 0 to equity
        self.assertEqual(r_nq1["overall_status"], "FAIL")
        self.assertEqual(r_nq1["cure_diversion_or_call_usd"], 2_500_000)
        self.assertEqual(r_nq1["equity_payout_usd"], 0)
        self.assertEqual(r_nq1["oc_detail"]["post_cure_class_a_par_usd"], 77_500_000)
        self.assertFalse(r_nq1["oc_detail"]["reinvestment_par_preserved"])
        self.assertTrue(r_nq1["oc_detail"]["post_cure_oc_restored"])

        # SHC: minimal par-flush cure diverts 900k into principal account, preserves 80m Class A, pays 1.6m equity
        self.assertEqual(r_shc["overall_status"], "FAIL")
        self.assertEqual(r_shc["cure_diversion_or_call_usd"], 900_000)
        self.assertEqual(r_shc["equity_payout_usd"], 1_600_000)
        self.assertEqual(r_shc["oc_detail"]["post_cure_class_a_par_usd"], 80_000_000)
        self.assertEqual(r_shc["oc_detail"]["post_cure_adjusted_collateral_usd"], 97_200_000)
        self.assertEqual(r_shc["oc_detail"]["post_cure_oc_ratio_exact"], "27/25")
        self.assertTrue(r_shc["oc_detail"]["reinvestment_par_preserved"])
        self.assertTrue(r_shc["oc_detail"]["post_cure_oc_restored"])

    def test_11_trigger_x_cure_2x2_matrix_proves_joint_effect(self):
        mat = crosswalk28.build_trigger_x_cure_matrix(self.data)
        cells = mat["cells"]
        self.assertEqual(cells["T110_SWEEP"]["equity_payout_usd"], 0)
        self.assertTrue(cells["T110_SWEEP"]["post_cure_oc_restored"])
        self.assertEqual(cells["T110_PAR_FLUSH"]["equity_payout_usd"], 0)
        self.assertFalse(cells["T110_PAR_FLUSH"]["post_cure_oc_restored"])
        self.assertEqual(cells["T108_SWEEP"]["equity_payout_usd"], 0)
        self.assertTrue(cells["T108_SWEEP"]["post_cure_oc_restored"])
        self.assertEqual(cells["T108_PAR_FLUSH"]["cure_diversion_usd"], 900_000)
        self.assertEqual(cells["T108_PAR_FLUSH"]["equity_payout_usd"], 1_600_000)
        self.assertTrue(cells["T108_PAR_FLUSH"]["post_cure_oc_restored"])


class TestT28AlderLeastSimilarTransferAndFailClosed(unittest.TestCase):
    def setUp(self):
        self.data = crosswalk28.load_fixture()

    def test_12_alder_conduit_baseline_and_c2_clean_pass_with_zero_derecognition(self):
        r_base = crosswalk28.evaluate_scenario(self.data, "ALDER_CONDUIT", "P_BASE", "NO_TRADE")
        r_c2 = crosswalk28.evaluate_scenario(self.data, "ALDER_CONDUIT", "P_BASE", "C2_IND_CLEAN")

        self.assertEqual(r_base["overall_status"], "PASS")
        self.assertEqual(r_base["gross_eligible_us_loans_usd"], 70_000_000)
        self.assertEqual(r_base["ineligible_zero_advance_usd"], 10_000_000)
        self.assertEqual(r_base["excess_concentration_detail"]["net_excess_concentration_usd"], 7_000_000)
        self.assertEqual(r_base["borrowing_base_usd"], 67_250_000)
        self.assertEqual(r_base["bank_rwa_retention_pct"], 100)
        self.assertFalse(r_base["cre40_derecognition_eligible"])

        self.assertEqual(r_c2["overall_status"], "PASS")
        self.assertEqual(r_c2["gross_eligible_us_loans_usd"], 75_000_000)
        self.assertEqual(r_c2["net_eligible_us_loans_usd"], 70_000_000)
        self.assertEqual(r_c2["borrowing_base_usd"], 67_500_000)
        self.assertEqual(r_c2["oc_or_bb_ratio_exact"], "27/26")

    def test_13_alder_conduit_c1_hc_and_c4_de_trigger_t_plus_2_margin_calls(self):
        r_c1 = crosswalk28.evaluate_scenario(self.data, "ALDER_CONDUIT", "P_BASE", "C1_HC_DENOM_TRAP")
        r_c4 = crosswalk28.evaluate_scenario(self.data, "ALDER_CONDUIT", "P_BASE", "C4_DOMICILE_TRAP")

        self.assertEqual(r_c1["overall_status"], "FAIL")
        self.assertEqual(r_c1["borrowing_base_usd"], 63_750_000)
        self.assertEqual(r_c1["oc_or_bb_ratio_exact"], "51/52")
        self.assertEqual(r_c1["cure_diversion_or_call_usd"], 1_250_000)
        self.assertEqual(r_c1["cure_window_business_days"], 2)
        self.assertIsNone(r_c1["equity_payout_usd"])

        self.assertEqual(r_c4["overall_status"], "FAIL")
        self.assertEqual(r_c4["gross_eligible_us_loans_usd"], 70_000_000)
        self.assertEqual(r_c4["ineligible_zero_advance_usd"], 15_000_000)
        self.assertEqual(r_c4["borrowing_base_usd"], 62_250_000)
        self.assertEqual(r_c4["oc_or_bb_ratio_exact"], "249/260")
        self.assertEqual(r_c4["cure_diversion_or_call_usd"], 2_750_000)

    def test_14_c6_missing_evidence_fails_closed_refer_across_all_three_institutions(self):
        for deal_id in ("NQ1", "SHC", "ALDER_CONDUIT"):
            r = crosswalk28.evaluate_scenario(self.data, deal_id, "P_BASE", "C6_MISSING_EVIDENCE")
            self.assertEqual(r["overall_status"], "REFER")
            self.assertIn("MISSING_EVIDENCE:domicile", r["refer_reasons"])
            self.assertIn("MISSING_EVIDENCE:rating", r["refer_reasons"])
            self.assertEqual(r["healthcare_share_exact"], "N/A")


class TestT28DecompositionClassificationAndOracle(unittest.TestCase):
    def setUp(self):
        self.data = crosswalk28.load_fixture()

    def test_15_2x2_factorial_decomposition_zero_residual_and_shapley_symmetry(self):
        fac = crosswalk28.build_2x2_factorial_decomposition(self.data)
        self.assertEqual(fac["cells"]["NQ1_P_BASE"]["status"], "PASS")
        self.assertEqual(fac["cells"]["SHC_P_BASE"]["status"], "PASS")
        self.assertEqual(fac["cells"]["NQ1_P_SHIFTED_COMP"]["status"], "PASS")
        self.assertEqual(fac["cells"]["SHC_P_SHIFTED_COMP"]["status"], "FAIL")

        ba = fac["baseline_anchored_decomposition"]
        self.assertEqual(ba["document_term_effect_at_p_base_exact"], "1/20")
        self.assertEqual(ba["portfolio_composition_effect_at_nq1_exact"], "1/20")
        self.assertEqual(ba["interaction_doc_x_comp_exact"], "-1/170")
        self.assertEqual(
            F(ba["document_term_effect_at_p_base_exact"])
            + F(ba["portfolio_composition_effect_at_nq1_exact"])
            + F(ba["interaction_doc_x_comp_exact"]),
            F(fac["total_change_exact"]),
        )
        self.assertEqual(ba["residual_exact"], "0/1")

        sh = fac["shapley_symmetric_decomposition"]
        self.assertEqual(sh["document_term_effect_exact"], "4/85")
        self.assertEqual(sh["portfolio_composition_effect_exact"], "4/85")
        self.assertEqual(
            F(sh["document_term_effect_exact"]) + F(sh["portfolio_composition_effect_exact"]),
            F(fac["total_change_exact"]),
        )

    def test_16_same_portfolio_pairs_prove_zero_composition_effect(self):
        pairs = crosswalk28.build_same_portfolio_crosswalk_decompositions(self.data)
        self.assertEqual(len(pairs), 7)
        for p in pairs:
            self.assertEqual(p["portfolio_composition_effect_exact"], "0/1")
        flipped_ids = {p["pair_id"] for p in pairs if p["outcome_flipped"]}
        self.assertEqual(
            flipped_ids,
            {"PAIR_02_C1_HC", "PAIR_03_C3_WAL", "PAIR_04_C4_DOM", "PAIR_05_C5_OBL", "PAIR_06_STRESS109"},
        )

    def test_17_module_portability_classification_complete_and_disjoint(self):
        mc = crosswalk28.summarize_module_classification()
        self.assertEqual(mc["total_modules"], 12)
        self.assertEqual(
            mc["counts_nq1_to_shc"],
            {"REUSED_VERBATIM": 6, "CONFIGURATION_CHANGED": 5, "FRESH_DESIGN_REQUIRED": 1},
        )
        self.assertEqual(
            mc["counts_nq1_to_alder"],
            {"REUSED_VERBATIM": 4, "CONFIGURATION_CHANGED": 1, "FRESH_DESIGN_REQUIRED": 7},
        )
        ids = [m["module_id"] for m in mc["modules"]]
        self.assertEqual(len(ids), len(set(ids)))

    def test_18_independent_oracle_tie_out_and_evidence_pack_parity(self):
        crosswalk28.write_evidence_pack()
        summary = oracle28.run_oracle(write_report=True)
        self.assertEqual(summary["status"], "VERIFIED_ZERO_RESIDUAL")
        self.assertEqual(summary["scenarios_verified"], 18)
        self.assertEqual(summary["csv_mismatches"], 0)
        self.assertEqual(summary["json_mismatches"], 0)
        self.assertTrue((EVIDENCE_DIR / "crosswalk28.json").exists())
        self.assertTrue((EVIDENCE_DIR / "t28-key.csv").exists())
        self.assertTrue((EVIDENCE_DIR / "oracle28.txt").exists())


if __name__ == "__main__":
    unittest.main()
