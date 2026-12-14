"""Comprehensive unit, separation, acceptance-challenge, counterfactual, and oracle tests for Chapter 29."""
import ast
import copy
import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path

LAB_DIR = Path(__file__).resolve().parent
C29_DIR = LAB_DIR / "c29"
EVIDENCE_DIR = LAB_DIR.parent / "evidence"
if str(LAB_DIR) not in sys.path:
    sys.path.insert(0, str(LAB_DIR))

import committee29
import oracle29


class TestC29FixturesAndBaseline(unittest.TestCase):
    def setUp(self):
        self.pack = committee29.load_pack()
        self.result = committee29.generate_committee_pack()
        self.by_id = {p["proposal_id"]: p for p in self.result["proposals"]}

    def test_01_fixture_load_and_blank_worksheet_alignment(self):
        self.assertEqual(len(self.pack["proposals"]), 7)
        with (C29_DIR / "blank.csv").open(encoding="utf-8", newline="") as f:
            reader = csv.DictReader(f)
            self.assertEqual(tuple(reader.fieldnames), committee29.KEY_CSV_COLUMNS)
            blank_ids = [r["proposal_id"] for r in reader]
        pack_ids = [p["proposal_id"] for p in self.pack["proposals"]]
        self.assertEqual(blank_ids, pack_ids)

    def test_02_strict_parsers_reject_invalid_inputs(self):
        with self.assertRaises(ValueError):
            committee29.parse_nonneg_int(-5, "par_usd")
        with self.assertRaises(ValueError):
            committee29.parse_nonneg_int(True, "par_usd")
        with self.assertRaises(ValueError):
            committee29.parse_pos_int(0, "den")
        with self.assertRaises(ValueError):
            committee29.parse_bool("true", "flag")
        with self.assertRaises(ValueError):
            committee29.parse_iso_date("2027-99-99", "maturity_date")
        with self.assertRaises(ValueError):
            committee29.parse_utc("2027-07-19T12:00:00", "as_of_utc")  # missing Z

        bad_pack = copy.deepcopy(self.pack)
        bad_pack["baseline"]["existing_sector_par_usd"]["healthcare"] += 1_000_000
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "bad_pack.json"
            p.write_text(json.dumps(bad_pack), encoding="utf-8")
            with self.assertRaises(ValueError):
                committee29.load_pack(p)

    def test_03_exact_baseline_ratios_and_funding_cost(self):
        bs = self.result["baseline_summary"]
        self.assertEqual(bs["adjusted_collateral_usd"], 100_000_000)
        self.assertEqual(bs["covered_debt_ab_usd"], 90_000_000)
        self.assertEqual(bs["scheduled_interest_ab_usd"], 5_150_000)
        self.assertEqual(bs["weighted_avg_debt_cost_bp_exact"], "5150/9")
        self.assertEqual(bs["weighted_avg_debt_cost_bp"], "572.22")
        self.assertEqual(bs["baseline_oc_ratio_exact"], "10/9")
        self.assertEqual(bs["baseline_oc_ratio_pct"], "111.11%")
        self.assertEqual(bs["baseline_ic_ratio_exact"], "293/206")
        self.assertEqual(bs["baseline_ic_ratio_pct"], "142.23%")
        self.assertEqual(bs["baseline_equity_excess_interest_usd"], 2_175_000)

    def test_04_hold_cash_benchmark_across_three_perspectives(self):
        p0 = self.by_id["P00_HOLD_CASH"]
        self.assertEqual(p0["haven_trustee_view"]["verdict"], "CONTRACTUALLY_COMPLIANT")
        self.assertEqual(p0["haven_trustee_view"]["breached_binding_clauses"], [])
        self.assertEqual(p0["cedar_bridge_manager_view"]["verdict"], "HOLD_CASH_BENCHMARK")
        self.assertEqual(p0["cedar_bridge_manager_view"]["economics"]["day1_equity_carry_delta_usd"], 0)
        self.assertFalse(p0["larch_originator_view"]["can_infer_capital_relief_from_trustee_pass"])
        self.assertEqual(p0["committee_disposition"], "BENCHMARK_HOLD_CASH")

    def test_05_clean_recommended_buy_approved_without_cre40_inference(self):
        p1 = self.by_id["P01_NORTHSTAR_CORE"]
        hv = p1["haven_trustee_view"]
        cb = p1["cedar_bridge_manager_view"]
        la = p1["larch_originator_view"]

        self.assertEqual(hv["verdict"], "CONTRACTUALLY_COMPLIANT")
        self.assertEqual(hv["binding_clauses_passed"], 14)
        self.assertEqual(hv["post_oc_ratio_exact"], "10/9")
        self.assertEqual(hv["post_ic_ratio_exact"], "763/515")

        self.assertEqual(cb["verdict"], "RECOMMEND_APPROVE")
        self.assertEqual(cb["economics"]["expected_loss_bp"], "52.50")
        self.assertEqual(cb["economics"]["risk_adjusted_spread_bp"], "407.50")
        self.assertEqual(cb["economics"]["stress_loss_bp"], "225.00")
        self.assertEqual(cb["economics"]["day1_equity_carry_delta_usd"], 305_000)
        self.assertFalse(cb["tranche_attribution"]["agency_conflict_flag"])

        # Even on a clean APPROVED buy, Larch strictly refuses to infer CRE40 capital relief!
        self.assertFalse(la["can_infer_capital_relief_from_trustee_pass"])
        self.assertEqual(la["recognized_relief_from_trustee_certificate_usd"], 0)
        self.assertEqual(la["capital_status"], "NON_INFERENCE_CONFIRMED")
        self.assertEqual(p1["committee_disposition"], "APPROVED_FOR_EXECUTION")


class TestC29AcceptanceChallengesAndThreePerspectives(unittest.TestCase):
    def setUp(self):
        self.pack = committee29.load_pack()
        self.result = committee29.generate_committee_pack()
        self.by_id = {p["proposal_id"]: p for p in self.result["proposals"]}

    def test_06_challenge_a_economically_best_loan_rejected_on_binding_domicile(self):
        p2 = self.by_id["P02_ALPINE_ROBOTICS"]
        hv = p2["haven_trustee_view"]
        cb = p2["cedar_bridge_manager_view"]

        self.assertEqual(hv["verdict"], "CONTRACTUALLY_INELIGIBLE")
        self.assertEqual(hv["breached_binding_clauses"], ["NQ1-ELIG-DOMICILE"])
        self.assertEqual(hv["binding_clauses_passed"], 13)

        # Superior risk-adjusted economics with zero discretionary objections
        self.assertEqual(cb["economics"]["expected_loss_bp"], "24.00")
        self.assertEqual(cb["economics"]["risk_adjusted_spread_bp"], "496.00")
        self.assertEqual(cb["economics"]["stress_loss_bp"], "108.00")
        self.assertEqual(cb["discretionary_objections"], [])
        self.assertFalse(cb["binding_override_permitted"])
        self.assertEqual(cb["verdict"], "ECONOMICALLY_ATTRACTIVE_BUT_CONTRACTUALLY_BLOCKED")
        self.assertEqual(p2["committee_disposition"], "REJECTED_BINDING_INELIGIBLE")

    def test_07_challenge_a_portfolio_concentration_breach_kept_separate_from_discretionary(self):
        p4 = self.by_id["P04_MERCY_HEALTHCARE"]
        hv = p4["haven_trustee_view"]
        cb = p4["cedar_bridge_manager_view"]

        self.assertEqual(hv["verdict"], "CONTRACTUALLY_INELIGIBLE")
        self.assertEqual(hv["breached_binding_clauses"], ["NQ1-CONC-SECTOR"])
        self.assertEqual(cb["economics"]["risk_adjusted_spread_bp"], "455.00")
        self.assertEqual(cb["discretionary_objections"], [])
        self.assertEqual(cb["verdict"], "ECONOMICALLY_ATTRACTIVE_BUT_CONTRACTUALLY_BLOCKED")
        self.assertEqual(p4["committee_disposition"], "REJECTED_BINDING_INELIGIBLE")

    def test_08_challenge_b_fully_compliant_loan_declined_on_expected_loss_and_tail_risk(self):
        p3 = self.by_id["P03_CRESTVIEW_TAIL"]
        hv = p3["haven_trustee_view"]
        cb = p3["cedar_bridge_manager_view"]

        # Haven issues a 100% clean compliance certificate with higher OC and IC!
        self.assertEqual(hv["verdict"], "CONTRACTUALLY_COMPLIANT")
        self.assertEqual(hv["binding_clauses_passed"], 14)
        self.assertEqual(hv["breached_binding_clauses"], [])
        self.assertFalse(hv["discount_obligation_haircut_applied"])
        self.assertEqual(hv["post_oc_ratio_exact"], "167/150")
        self.assertEqual(hv["post_ic_ratio_exact"], "307/206")

        # Cedar Bridge declines on expected loss, negative spread vs debt cost, and tail OC breach
        self.assertEqual(cb["economics"]["par_build_usd"], 200_000)
        self.assertEqual(cb["economics"]["day1_equity_carry_delta_usd"], 350_000)
        self.assertEqual(cb["economics"]["expected_loss_bp"], "420.00")
        self.assertEqual(cb["economics"]["risk_adjusted_spread_bp"], "120.00")
        self.assertEqual(cb["economics"]["spread_over_debt_cost_bp"], "-52.22")
        self.assertEqual(cb["economics"]["stress_loss_bp"], "1575.00")
        self.assertEqual(cb["economics"]["stressed_single_default_oc_ratio_exact"], "643/600")
        self.assertTrue(cb["economics"]["stressed_single_default_oc_breach"])
        self.assertTrue(cb["tranche_attribution"]["agency_conflict_flag"])
        self.assertEqual(
            cb["discretionary_objections"],
            ["CB-DISC-RAS", "CB-DISC-DEBT-SPREAD", "CB-DISC-TAIL"],
        )
        self.assertEqual(cb["verdict"], "DECLINE_DISCRETIONARY")
        self.assertEqual(p3["committee_disposition"], "DECLINED_DISCRETIONARY_RISK")

    def test_09_originator_affiliate_trap_passes_haven_but_trips_larch_cre40_and_governance(self):
        p5 = self.by_id["P05_HARBOUR_AFFILIATE"]
        hv = p5["haven_trustee_view"]
        cb = p5["cedar_bridge_manager_view"]
        la = p5["larch_originator_view"]

        self.assertEqual(hv["verdict"], "CONTRACTUALLY_COMPLIANT")
        self.assertEqual(hv["binding_clauses_passed"], 14)
        self.assertEqual(cb["economics"]["affiliate_overpayment_usd"], 150_000)
        self.assertEqual(
            cb["discretionary_objections"],
            ["CB-DISC-HEADROOM", "CB-DISC-AFFILIATE-GOVERNANCE"],
        )
        self.assertEqual(la["capital_status"], "CAPITAL_RELIEF_COMPROMISED_IMPLICIT_SUPPORT")
        self.assertEqual(
            la["cre40_flags"],
            ["CRE40.24_IMPLICIT_SUPPORT_RISK", "CRE40.24_ARMS_LENGTH_BREACH"],
        )
        self.assertEqual(la["rwa_boundary"]["illustrative_rwa_relief_at_risk_usd"], 88_450_000)
        self.assertEqual(p5["committee_disposition"], "BLOCKED_ORIGINATOR_CAPITAL_AND_GOVERNANCE")

    def test_10_double_failure_and_discount_obligation_haircut_eliminates_par_build(self):
        p6 = self.by_id["P06_QUARRY_DISTRESSED"]
        hv = p6["haven_trustee_view"]
        cb = p6["cedar_bridge_manager_view"]

        self.assertTrue(hv["discount_obligation_haircut_applied"])
        self.assertEqual(hv["post_adjusted_collateral_usd"], 100_000_000)
        self.assertEqual(hv["post_oc_ratio_exact"], "10/9")
        self.assertEqual(cb["economics"]["par_build_usd"], 0)
        self.assertEqual(
            hv["breached_binding_clauses"],
            ["NQ1-ELIG-RATING", "NQ1-ELIG-MATURITY", "NQ1-QUAL-WARF"],
        )
        self.assertEqual(cb["economics"]["risk_adjusted_spread_bp"], "-35.00")
        self.assertEqual(cb["verdict"], "DECLINE_BOTH")
        self.assertEqual(p6["committee_disposition"], "REJECTED_BINDING_AND_DISCRETIONARY")


class TestC29InvariantsCounterfactualsAndOracle(unittest.TestCase):
    def setUp(self):
        self.pack = committee29.load_pack()
        self.result = committee29.generate_committee_pack()

    def test_11_haven_trustee_view_strictly_invariant_to_manager_and_originator_inputs(self):
        base_m = committee29.compute_baseline_metrics(self.pack)
        p1_orig = copy.deepcopy([p for p in self.pack["proposals"] if p["proposal_id"] == "P01_NORTHSTAR_CORE"][0])
        p1_mut = copy.deepcopy(p1_orig)
        p1_mut["annual_pd_bp"] = 900  # drastic manager credit deterioration
        p1_mut["implicit_support_flag"] = True  # originator CRE40 flag
        p1_mut["arms_length_price_verified"] = False

        res_orig = committee29.evaluate_proposal(self.pack, base_m, p1_orig)
        res_mut = committee29.evaluate_proposal(self.pack, base_m, p1_mut)

        # Haven's contractual compliance certificate MUST be 100% identical!
        self.assertEqual(res_orig["haven_trustee_view"], res_mut["haven_trustee_view"])
        # While Cedar Bridge and Larch views react sharply
        self.assertNotEqual(res_orig["cedar_bridge_manager_view"]["verdict"], res_mut["cedar_bridge_manager_view"]["verdict"])
        self.assertNotEqual(res_orig["larch_originator_view"]["capital_status"], res_mut["larch_originator_view"]["capital_status"])

    def test_12_larch_cre40_non_inference_and_retained_perimeter_invariant_across_all_proposals(self):
        for entry in self.result["proposals"]:
            la = entry["larch_originator_view"]
            self.assertFalse(la["can_infer_capital_relief_from_trustee_pass"])
            self.assertEqual(la["recognized_relief_from_trustee_certificate_usd"], 0)
            self.assertEqual(la["rwa_boundary"]["rwa_relief_proven_by_deal_tests_alone_usd"], 0)
            self.assertEqual(la["retained_perimeter"]["total_retained_economic_usd"], 11_000_000)
            self.assertEqual(la["retained_perimeter"]["off_tranche_absent_from_trustee_usd"], 6_000_000)
            self.assertIn("NON-INFERENCE ATTESTATION", la["cre40_non_inference_statement"])

    def test_13_counterfactual_changing_p02_domicile_to_de_unblocks_approval(self):
        base_m = committee29.compute_baseline_metrics(self.pack)
        p2_cf = copy.deepcopy([p for p in self.pack["proposals"] if p["proposal_id"] == "P02_ALPINE_ROBOTICS"][0])
        p2_cf["domicile"] = "DE"  # approved domicile
        res = committee29.evaluate_proposal(self.pack, base_m, p2_cf)
        self.assertEqual(res["haven_trustee_view"]["verdict"], "CONTRACTUALLY_COMPLIANT")
        self.assertEqual(res["cedar_bridge_manager_view"]["verdict"], "RECOMMEND_APPROVE")
        self.assertEqual(res["committee_disposition"], "APPROVED_FOR_EXECUTION")

    def test_14_counterfactual_dropping_p03_price_below_85_triggers_discount_haircut(self):
        base_m = committee29.compute_baseline_metrics(self.pack)
        p3_cf = copy.deepcopy([p for p in self.pack["proposals"] if p["proposal_id"] == "P03_CRESTVIEW_TAIL"][0])
        p3_cf["purchase_price_bp"] = 8400  # below 8500 bp discount threshold
        p3_cf["fair_value_price_bp"] = 8400
        res = committee29.evaluate_proposal(self.pack, base_m, p3_cf)
        self.assertTrue(res["haven_trustee_view"]["discount_obligation_haircut_applied"])
        self.assertEqual(res["cedar_bridge_manager_view"]["economics"]["par_build_usd"], 0)
        self.assertEqual(res["haven_trustee_view"]["post_oc_ratio_exact"], "10/9")

    def test_15_perspective_separation_guard_rejects_conflation_or_illegal_overrides(self):
        base_entry = copy.deepcopy(self.result["proposals"][1])  # P01

        # 1. Inject discretionary field into Haven
        bad1 = copy.deepcopy(base_entry)
        bad1["haven_trustee_view"]["expected_loss_bp"] = "52.50"
        with self.assertRaises(AssertionError):
            committee29.verify_perspective_separation(bad1)

        # 2. Permit Cedar Bridge binding override
        bad2 = copy.deepcopy(base_entry)
        bad2["cedar_bridge_manager_view"]["binding_override_permitted"] = True
        with self.assertRaises(AssertionError):
            committee29.verify_perspective_separation(bad2)

        # 3. Allow Larch to infer CRE40 relief from trustee pass
        bad3 = copy.deepcopy(base_entry)
        bad3["larch_originator_view"]["can_infer_capital_relief_from_trustee_pass"] = True
        with self.assertRaises(AssertionError):
            committee29.verify_perspective_separation(bad3)

        # 4. Approve a contractually ineligible proposal
        bad4 = copy.deepcopy(self.result["proposals"][2])  # P02
        bad4["committee_disposition"] = "APPROVED_FOR_EXECUTION"
        with self.assertRaises(AssertionError):
            committee29.verify_perspective_separation(bad4)

    def test_16_deterministic_pack_hash_matches_saved_evidence_json(self):
        r2 = committee29.generate_committee_pack()
        self.assertEqual(self.result["pack_hash"], r2["pack_hash"])
        saved = json.loads((EVIDENCE_DIR / "committee29.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["pack_hash"], self.result["pack_hash"])
        self.assertEqual(saved["acceptance_challenge_matrix"], self.result["acceptance_challenge_matrix"])

    def test_17_independent_oracle_has_no_engine_import_and_passes_zero_residual(self):
        oracle_src = (LAB_DIR / "oracle29.py").read_text(encoding="utf-8")
        tree = ast.parse(oracle_src)
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module)
        self.assertNotIn("committee29", imported)

        indep = oracle29.independent_recompute()
        truth = oracle29.verify_governance_truth_table()
        tie = oracle29.tie_out_evidence(indep)
        self.assertEqual(truth, {"states": 8, "approved": 1, "blocked_or_declined": 7})
        self.assertEqual(tie["proposals_matched"], 7)
        self.assertEqual(tie["csv_rows_matched"], 7)

        expected_txt = oracle29.format_report(indep, truth, tie)
        saved_txt = (EVIDENCE_DIR / "oracle29.txt").read_text(encoding="utf-8")
        self.assertEqual(saved_txt, expected_txt)

    def test_18_oracle_detects_tampered_evidence_hash_or_cre40_inference(self):
        indep = oracle29.independent_recompute()
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            doc = json.loads((EVIDENCE_DIR / "committee29.json").read_text(encoding="utf-8"))
            doc["proposals"][1]["larch_originator_view"]["can_infer_capital_relief_from_trustee_pass"] = True
            (td_path / "committee29.json").write_text(json.dumps(doc), encoding="utf-8")
            (td_path / "c29-key.csv").write_text(
                (EVIDENCE_DIR / "c29-key.csv").read_text(encoding="utf-8"), encoding="utf-8"
            )
            with self.assertRaises(AssertionError):
                oracle29.tie_out_evidence(indep, evidence_dir=td_path)


if __name__ == "__main__":
    unittest.main()
