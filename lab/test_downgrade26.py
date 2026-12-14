"""Comprehensive unit, bitemporal, CCC excess, OC cure, look-ahead bias, and oracle tests for Chapter 26."""
import csv
import json
import sys
import tempfile
import unittest
from fractions import Fraction as F
from pathlib import Path

LAB_DIR = Path(__file__).resolve().parent
D26_DIR = LAB_DIR / "d26"
EVIDENCE_DIR = LAB_DIR.parent / "evidence"
if str(LAB_DIR) not in sys.path:
    sys.path.insert(0, str(LAB_DIR))

import downgrade26
import oracle26


class TestD26FixturesAndStrictValidation(unittest.TestCase):
    def setUp(self):
        self.vintages_core = downgrade26.load_vintages(include_backdate_stress=False)
        self.vintages_all = downgrade26.load_vintages(include_backdate_stress=True)

    def test_01_load_vintages_and_blank_worksheet_alignment(self):
        self.assertEqual(len(self.vintages_core), 14)
        self.assertEqual(len(self.vintages_all), 15)

        v11 = next(v for v in self.vintages_core if v["vintage_id"] == "V26-011")
        self.assertEqual(v11["facility_id"], "NQ1-TRADE-09")
        self.assertEqual(v11["rating_band"], "CCC+")
        self.assertTrue(v11["is_ccc"])
        self.assertEqual(v11["effective_to_receipt_hours"], 15)
        self.assertEqual(v11["trustee_lag_hours"], 72)

        with (D26_DIR / "blank.csv").open(encoding="utf-8", newline="") as f:
            blank_ids = [r["scenario_id"] for r in csv.DictReader(f)]
        expected_ids = [s["scenario_id"] for s in downgrade26.BENCHMARK_SCENARIOS]
        self.assertEqual(blank_ids, expected_ids)

    def test_02_strict_parsers_reject_invalid_inputs(self):
        with self.assertRaises(ValueError):
            downgrade26.parse_nonneg_int(-100, "par_usd")
        with self.assertRaises(ValueError):
            downgrade26.parse_nonneg_int(True, "par_usd")
        with self.assertRaises(ValueError):
            downgrade26.parse_nonneg_int("100.5", "par_usd")
        with self.assertRaises(ValueError):
            downgrade26.parse_bool("yes", "is_ccc")
        with self.assertRaises(ValueError):
            downgrade26.parse_utc("2027-06-01T10:00:00")  # missing Z
        with self.assertRaises(ValueError):
            downgrade26.resolve_portfolio_ratings(
                self.vintages_core,
                downgrade26.OPENING_FACILITY_IDS,
                downgrade26.TRADE_DATE_UTC,
                downgrade26.TRADE_DATE_UTC,
                knowledge_axis="unknown_axis",
            )
        with self.assertRaises(ValueError):
            downgrade26.compute_oc_cure_paydown(98_100_000, unit=0)

    def test_03_loader_rejects_causal_monotonicity_violations(self):
        # Craft a malformed CSV where agency_receipt_time precedes rating_effective_time
        raw_lines = (D26_DIR / "vintages.csv").read_text(encoding="utf-8").splitlines()
        bad_lines = list(raw_lines)
        bad_lines[1] = bad_lines[1].replace("2027-01-15T14:00:00Z", "2027-01-15T10:00:00Z")
        with tempfile.TemporaryDirectory() as td:
            p_bad1 = Path(td) / "bad_receipt.csv"
            p_bad1.write_text("\n".join(bad_lines) + "\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                downgrade26.load_vintages(p_bad1)

            # Craft a malformed CSV where trustee_ingestion_time precedes agency_receipt_time
            bad_lines2 = list(raw_lines)
            bad_lines2[1] = bad_lines2[1].replace("2027-01-16T08:00:00Z", "2027-01-15T13:00:00Z")
            p_bad2 = Path(td) / "bad_ingest.csv"
            p_bad2.write_text("\n".join(bad_lines2) + "\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                downgrade26.load_vintages(p_bad2)

    def test_04_loader_rejects_mismatched_is_ccc_flag(self):
        raw_lines = (D26_DIR / "vintages.csv").read_text(encoding="utf-8").splitlines()
        bad_lines = list(raw_lines)
        # V26-005 is CCC+ with is_ccc=true; flip to false
        for i, line in enumerate(bad_lines):
            if line.startswith("V26-005,"):
                bad_lines[i] = line.replace(",CCC+,true,", ",CCC+,false,")
                break
        with tempfile.TemporaryDirectory() as td:
            p_bad = Path(td) / "bad_ccc.csv"
            p_bad.write_text("\n".join(bad_lines) + "\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                downgrade26.load_vintages(p_bad)


class TestD26BitemporalSeparationAndLookaheadDetection(unittest.TestCase):
    def setUp(self):
        self.vintages_core = downgrade26.load_vintages(include_backdate_stress=False)
        self.vintages_all = downgrade26.load_vintages(include_backdate_stress=True)

    def test_05_trade_date_pit_agency_and_trustee_aligned_pass(self):
        res_ag = downgrade26.evaluate_scenario(
            "S01", "TD Agency", self.vintages_core,
            as_of_valid_time=downgrade26.TRADE_DATE_UTC,
            as_of_knowledge_time=downgrade26.TRADE_DATE_UTC,
            knowledge_axis="agency_receipt_time",
            clause_regime="D26-TD-STD",
        )
        res_tr = downgrade26.evaluate_scenario(
            "S02", "TD Trustee", self.vintages_core,
            as_of_valid_time=downgrade26.TRADE_DATE_UTC,
            as_of_knowledge_time=downgrade26.TRADE_DATE_UTC,
            knowledge_axis="trustee_ingestion_time",
            clause_regime="D26-TD-STD",
        )
        for res in (res_ag, res_tr):
            self.assertEqual(res["ccc_par_usd"], 6_500_000)
            self.assertEqual(res["ccc_excess_usd"], 0)
            self.assertEqual(res["ccc_haircut_usd"], 0)
            self.assertEqual(res["adjusted_collateral_usd"], 100_000_000)
            self.assertEqual(res["oc_ratio_exact"], "10/9")
            self.assertEqual(res["oc_ratio_pct"], "111.11%")
            self.assertTrue(res["oc_pass"])
            self.assertFalse(res["lookahead_bias"])
            self.assertEqual(res["decision_status"], "TRADE_APPROVED_TD_COMPLIANT")

    def test_06_post_effective_pre_receipt_clean_pit_has_zero_leak(self):
        res = downgrade26.evaluate_scenario(
            "S03", "T+2 Clean PIT", self.vintages_core,
            as_of_valid_time=downgrade26.POST_EFF_PRE_REC_UTC,
            as_of_knowledge_time=downgrade26.POST_EFF_PRE_REC_UTC,
            knowledge_axis="agency_receipt_time",
            clause_regime="D26-LAG-CHECK",
        )
        self.assertFalse(res["lookahead_bias"])
        self.assertEqual(res["ccc_par_usd"], 6_500_000)
        self.assertEqual(res["oc_ratio_exact"], "10/9")
        self.assertTrue(res["oc_pass"])
        self.assertEqual(res["decision_status"], "NO_EVENT_KNOWN_YET")

    def test_07_mixing_effective_time_with_receipt_time_triggers_lookahead_bias(self):
        res = downgrade26.evaluate_scenario(
            "S04", "T+2 Unsafe", self.vintages_core,
            as_of_valid_time=downgrade26.POST_EFF_PRE_REC_UTC,
            as_of_knowledge_time=downgrade26.POST_EFF_PRE_REC_UTC,
            knowledge_axis="effective_time_UNSAFE",
            clause_regime="D26-LAG-CHECK",
        )
        self.assertTrue(res["lookahead_bias"])
        self.assertEqual(res["decision_status"], "INVALID_LOOKAHEAD_BIAS")
        self.assertIn("LOOKAHEAD_BIAS_EFFECTIVE_VS_RECEIPT", res["reason_codes"])
        self.assertEqual(res["lookahead_audit"]["leaked_count"], 1)
        self.assertEqual(res["lookahead_audit"]["leaked_vintages"][0]["vintage_id"], "V26-011")
        # 2027-06-04T09:00:00Z - 2027-06-03T20:00:00Z = exactly 13 hours look-ahead leak
        self.assertEqual(res["lookahead_audit"]["max_lookahead_hours_exact"], "13")
        # Quantifies exact phantom distortion vs clean PIT
        self.assertEqual(res["distortion_vs_clean_agency"]["ccc_excess_delta_usd"], 4_000_000)
        self.assertEqual(res["distortion_vs_clean_agency"]["ccc_haircut_delta_usd"], 1_900_000)
        self.assertEqual(res["distortion_vs_clean_agency"]["acpa_delta_usd"], -1_900_000)

    def test_08_backdated_restatement_isolated_in_pit_vs_caught_in_unsafe_replay(self):
        comp = downgrade26.build_backdate_restatement_comparison(self.vintages_all)
        # Clean PIT on 1 June must ignore the 10-June backdated V26-BD1
        self.assertEqual(comp["clean_pit_1jun"]["oc_ratio_exact"], "10/9")
        self.assertTrue(comp["clean_pit_1jun"]["oc_pass"])
        self.assertFalse(comp["clean_pit_1jun"]["lookahead_bias"])
        self.assertEqual(comp["clean_pit_1jun"]["decision_status"], "TRADE_APPROVED_TD_COMPLIANT")

        # Unsafe effective-only replay leaks V26-BD1 (217 hours from future!) into Trade Date 1 June
        self.assertEqual(comp["unsafe_effective_only_1jun"]["oc_ratio_exact"], "109/100")
        self.assertFalse(comp["unsafe_effective_only_1jun"]["oc_pass"])
        self.assertTrue(comp["unsafe_effective_only_1jun"]["lookahead_bias"])
        self.assertEqual(comp["unsafe_effective_only_1jun"]["max_lookahead_hours_exact"], "217")
        self.assertEqual(comp["unsafe_effective_only_1jun"]["decision_status"], "INVALID_LOOKAHEAD_BIAS")

        # Authorized retrospective restatement (knowledge = 15 June) truthfully tags retrospective
        self.assertEqual(comp["authorized_retrospective_15jun"]["oc_ratio_exact"], "109/100")
        self.assertFalse(comp["authorized_retrospective_15jun"]["lookahead_bias"])
        self.assertEqual(comp["authorized_retrospective_15jun"]["decision_status"], "RETROSPECTIVE_RESTATEMENT_ONLY")


class TestD26TrusteeLagAndCCCWaterfall(unittest.TestCase):
    def setUp(self):
        self.vintages_core = downgrade26.load_vintages(include_backdate_stress=False)

    def test_09_lowest_mv_ccc_excess_waterfall_and_portfolio_externality(self):
        res = downgrade26.evaluate_scenario(
            "S05", "T+3 Agency Receipt", self.vintages_core,
            as_of_valid_time="2027-06-04T12:00:00Z",
            as_of_knowledge_time="2027-06-04T12:00:00Z",
            knowledge_axis="agency_receipt_time",
            clause_regime="D26-LAG-CHECK",
        )
        m = res["metrics"]
        self.assertEqual(m["ccc_par_usd"], 11_500_000)
        self.assertEqual(m["ccc_cap_usd"], 7_500_000)
        self.assertEqual(m["ccc_excess_usd"], 4_000_000)
        # Verify exact lowest-MV allocation order: Cinder (50%) -> Kestrel (70%) -> Dune (80%)
        allocs = {a["facility_id"]: a for a in m["ccc_excess_allocations"]}
        self.assertEqual(allocs["NQ1-CCC-01"]["excess_par_allocated_usd"], 3_500_000)
        self.assertEqual(allocs["NQ1-CCC-01"]["haircut_usd"], 1_750_000)
        self.assertEqual(allocs["NQ1-TRADE-09"]["excess_par_allocated_usd"], 500_000)
        self.assertEqual(allocs["NQ1-TRADE-09"]["haircut_usd"], 150_000)
        self.assertEqual(allocs["NQ1-CCC-02"]["excess_par_allocated_usd"], 0)
        self.assertEqual(allocs["NQ1-CCC-02"]["haircut_usd"], 0)
        # Total haircut USD 1,900,000 vs naive single-loan USD 1,200,000 (+USD 700,000 externality)
        self.assertEqual(m["ccc_haircut_usd"], 1_900_000)
        self.assertEqual(m["naive_single_loan_haircut_usd"], 1_200_000)
        self.assertEqual(m["lowest_mv_externality_usd"], 700_000)
        self.assertEqual(m["adjusted_collateral_usd"], 98_100_000)
        self.assertEqual(m["oc_ratio_exact"], "109/100")
        self.assertEqual(m["oc_ratio_pct"], "109.00%")
        self.assertFalse(m["oc_pass"])
        self.assertEqual(m["oc_cushion_usd"], -900_000)

    def test_10_three_day_trustee_feed_lag_creates_divergence_on_4_june(self):
        res_tr = downgrade26.evaluate_scenario(
            "S06", "T+3 Stale Trustee", self.vintages_core,
            as_of_valid_time="2027-06-04T12:00:00Z",
            as_of_knowledge_time="2027-06-04T12:00:00Z",
            knowledge_axis="trustee_ingestion_time",
            clause_regime="D26-LAG-CHECK",
        )
        self.assertFalse(res_tr["lookahead_bias"])
        self.assertEqual(res_tr["oc_ratio_exact"], "10/9")
        self.assertTrue(res_tr["oc_pass"])
        self.assertTrue(res_tr["distortion_vs_clean_agency"]["trustee_diverges_from_agency"])
        self.assertEqual(res_tr["decision_status"], "STALE_TRUSTEE_FEED_DIVERGENCE")
        self.assertEqual(res_tr["distortion_vs_clean_agency"]["ccc_haircut_delta_usd"], -1_900_000)

    def test_11_followon_trade_gate_stale_trustee_false_pass_vs_agency_block(self):
        res_trap = downgrade26.evaluate_scenario(
            "S07", "T+4 Follow-On Trustee Trap", self.vintages_core,
            as_of_valid_time=downgrade26.FOLLOWON_EVAL_UTC,
            as_of_knowledge_time=downgrade26.FOLLOWON_EVAL_UTC,
            knowledge_axis="trustee_ingestion_time",
            clause_regime="D26-LAG-GATE",
            include_trade1=True,
            include_trade2=True,
        )
        res_block = downgrade26.evaluate_scenario(
            "S08", "T+4 Follow-On Agency Block", self.vintages_core,
            as_of_valid_time=downgrade26.FOLLOWON_EVAL_UTC,
            as_of_knowledge_time=downgrade26.FOLLOWON_EVAL_UTC,
            knowledge_axis="agency_receipt_time",
            clause_regime="D26-LAG-GATE",
            include_trade1=True,
            include_trade2=True,
        )
        self.assertEqual(res_trap["decision_status"], "STALE_TRUSTEE_FALSE_PASS")
        self.assertTrue(res_trap["oc_pass"])
        self.assertEqual(res_trap["metrics"]["principal_cash_usd"], 0)
        self.assertEqual(res_trap["metrics"]["cpa_usd"], 100_000_000)

        self.assertEqual(res_block["decision_status"], "BLOCK_NEW_REINVESTMENT")
        self.assertFalse(res_block["oc_pass"])
        self.assertEqual(res_block["oc_ratio_exact"], "109/100")


class TestD26SettlementClausesCureAndSplitAgency(unittest.TestCase):
    def setUp(self):
        self.vintages_core = downgrade26.load_vintages(include_backdate_stress=False)

    def test_12_settlement_date_std_indenture_vs_strict_bringdown_clause(self):
        res_std = downgrade26.evaluate_scenario(
            "S09", "T+6 Standard Indenture", self.vintages_core,
            as_of_valid_time=downgrade26.SETTLEMENT_DATE_UTC,
            as_of_knowledge_time=downgrade26.SETTLEMENT_DATE_UTC,
            knowledge_axis="trustee_ingestion_time",
            clause_regime="D26-SD-STD",
        )
        res_bd = downgrade26.evaluate_scenario(
            "S10", "T+6 Bring-Down", self.vintages_core,
            as_of_valid_time=downgrade26.SETTLEMENT_DATE_UTC,
            as_of_knowledge_time=downgrade26.SETTLEMENT_DATE_UTC,
            knowledge_axis="trustee_ingestion_time",
            clause_regime="D26-SD-BRINGDOWN",
        )
        # Standard trade-date-locked indenture: settles trade, books 109.00% OC breach
        self.assertFalse(res_std["settlement_halted"])
        self.assertEqual(res_std["decision_status"], "SETTLE_COMMITTED_OC_BREACH")
        self.assertEqual(res_std["oc_ratio_exact"], "109/100")
        self.assertFalse(res_std["oc_pass"])
        self.assertEqual(res_std["metrics"]["principal_cash_usd"], 2_000_000)

        # Strict bring-down clause: halts trade, retains USD 7m cash, preserves 111.11% OC
        self.assertTrue(res_bd["settlement_halted"])
        self.assertEqual(res_bd["decision_status"], "HALT_SETTLEMENT_BRINGDOWN_FAIL")
        self.assertEqual(res_bd["oc_ratio_exact"], "10/9")
        self.assertTrue(res_bd["oc_pass"])
        self.assertEqual(res_bd["ccc_par_usd"], 6_500_000)
        self.assertEqual(res_bd["ccc_haircut_usd"], 0)
        self.assertEqual(res_bd["metrics"]["principal_cash_usd"], 7_000_000)

    def test_13_determination_date_convergence_and_exact_oc_cure_minimality(self):
        res_det = downgrade26.evaluate_scenario(
            "S11", "T+7 Determination", self.vintages_core,
            as_of_valid_time=downgrade26.DETERMINATION_DATE_UTC,
            as_of_knowledge_time=downgrade26.DETERMINATION_DATE_UTC,
            knowledge_axis="trustee_ingestion_time",
            clause_regime="D26-DET-CURE",
        )
        self.assertFalse(res_det["distortion_vs_clean_agency"]["trustee_diverges_from_agency"])
        self.assertEqual(res_det["decision_status"], "OC_BREACH_CURE_REQUIRED")
        self.assertEqual(res_det["oc_ratio_exact"], "109/100")

        cure1 = res_det["metrics"]["oc_cure_exact_usd1"]
        cure100k = res_det["metrics"]["oc_cure_unit_100k"]
        self.assertEqual(cure1["senior_paydown_usd"], 818_182)
        self.assertEqual(cure1["collateral_par_cure_usd"], 900_000)
        self.assertEqual(cure100k["senior_paydown_usd"], 900_000)

        # Independent minimality check
        self.assertGreaterEqual(F(98_100_000, 90_000_000 - 818_182), F(110, 100))
        self.assertLess(F(98_100_000, 90_000_000 - 818_181), F(110, 100))

    def test_14_split_agency_sensitivity_during_4_to_9_june_window(self):
        rows = downgrade26.build_split_agency_sensitivity(self.vintages_core)
        by_key = {(r["timestamp_utc"], r["knowledge_axis"], r["agency_rule"]): r for r in rows}

        # On 5 June (agency feed): S&P is CCC+, Moody's is still B3
        r_low = by_key[("2027-06-05T10:00:00Z", "agency_receipt_time", "LOWER_OF_SP_MOODYS")]
        r_sp = by_key[("2027-06-05T10:00:00Z", "agency_receipt_time", "SP_ONLY")]
        r_md = by_key[("2027-06-05T10:00:00Z", "agency_receipt_time", "MOODYS_ONLY")]
        self.assertFalse(r_low["oc_pass"])
        self.assertFalse(r_sp["oc_pass"])
        self.assertTrue(r_md["oc_pass"])
        self.assertEqual(r_md["kestrel_rating"], "B3")

        # On 9 June 18:00Z (agency feed): Moody's Caa1 received -> all 3 agency rules converge to FAIL
        r_md_9 = by_key[("2027-06-09T18:00:00Z", "agency_receipt_time", "MOODYS_ONLY")]
        self.assertFalse(r_md_9["oc_pass"])
        self.assertEqual(r_md_9["kestrel_rating"], "Caa1")

        # On 9 June 18:00Z (trustee feed): Moody's Caa1 NOT ingested until 12 June -> MOODYS_ONLY trustee still PASS!
        r_md_9_tr = by_key[("2027-06-09T18:00:00Z", "trustee_ingestion_time", "MOODYS_ONLY")]
        self.assertTrue(r_md_9_tr["oc_pass"])

        # On 12 June 12:00Z (trustee feed): full convergence across all agencies and feeds
        r_md_12_tr = by_key[("2027-06-12T12:00:00Z", "trustee_ingestion_time", "MOODYS_ONLY")]
        self.assertFalse(r_md_12_tr["oc_pass"])

    def test_15_bitemporal_timeline_pinpoints_exact_lag_and_lookahead_windows(self):
        tl = downgrade26.build_bitemporal_timeline(self.vintages_core)
        self.assertEqual(len(tl), 11)
        lag_dates = [r["timestamp_utc"] for r in tl if r["trustee_lag_active"]]
        self.assertEqual(
            lag_dates,
            ["2027-06-04T09:00:00Z", "2027-06-05T10:00:00Z", "2027-06-06T12:00:00Z"],
        )
        bias_dates = [r["timestamp_utc"] for r in tl if r["unsafe_lookahead_bias"]]
        self.assertEqual(bias_dates, ["2027-06-03T20:00:00Z"])


class TestD26EvidencePackAndIndependentOracle(unittest.TestCase):
    def test_16_full_benchmark_summary_counts_and_determinism(self):
        rep1 = downgrade26.run_all_benchmarks()
        rep2 = downgrade26.run_all_benchmarks()
        self.assertEqual(rep1, rep2)
        sc = rep1["summary_counts"]
        self.assertEqual(sc["total_scenarios"], 12)
        self.assertEqual(sc["core_vintage_rows"], 14)
        self.assertEqual(sc["total_vintage_rows_with_stress"], 15)
        self.assertEqual(sc["oc_pass_scenarios"], 6)
        self.assertEqual(sc["oc_fail_scenarios"], 6)
        self.assertEqual(sc["lookahead_bias_caught"], 2)
        self.assertEqual(sc["stale_trustee_divergence_scenarios"], 2)
        self.assertEqual(sc["effective_to_receipt_lag_hours"], 15)
        self.assertEqual(sc["trustee_feed_lag_hours"], 72)

    def test_17_evidence_files_exist_and_tie_out_100_percent(self):
        json_path = EVIDENCE_DIR / "downgrade26.json"
        key_path = EVIDENCE_DIR / "d26-key.csv"
        oracle_path = EVIDENCE_DIR / "oracle26.txt"
        self.assertTrue(json_path.exists(), "evidence/downgrade26.json missing")
        self.assertTrue(key_path.exists(), "evidence/d26-key.csv missing")
        self.assertTrue(oracle_path.exists(), "evidence/oracle26.txt missing")

        saved = json.loads(json_path.read_text(encoding="utf-8"))
        fresh = downgrade26.run_all_benchmarks()
        self.assertEqual(saved, fresh)

        with key_path.open(encoding="utf-8", newline="") as f:
            key_rows = list(csv.DictReader(f))
        with (D26_DIR / "blank.csv").open(encoding="utf-8", newline="") as f:
            blank_rows = list(csv.DictReader(f))
        self.assertEqual([r["scenario_id"] for r in key_rows], [r["scenario_id"] for r in blank_rows])

    def test_18_independent_oracle_runs_cleanly_without_importing_downgrade26(self):
        import ast

        oracle_src = (LAB_DIR / "oracle26.py").read_text(encoding="utf-8")
        tree = ast.parse(oracle_src)
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module)
        self.assertNotIn("downgrade26", imported)

        report = oracle26.run_oracle_report()
        self.assertIn("ALL CHAPTER 26 ORACLE CHECKS PASSED", report)
        self.assertIn("12/12 scenarios in downgrade26.json and d26-key.csv matched 100% -> PASS", report)
        saved_oracle = (EVIDENCE_DIR / "oracle26.txt").read_text(encoding="utf-8")
        self.assertEqual(saved_oracle, report)


if __name__ == "__main__":
    unittest.main(verbosity=2)
