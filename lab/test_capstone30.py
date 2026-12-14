"""Comprehensive end-to-end integration, replay, reopening, and governance tests for Chapter 30."""
from __future__ import annotations

import ast
import copy
import csv
import json
import sys
import unittest
from pathlib import Path

LAB_DIR = Path(__file__).resolve().parent
CAP30_DIR = LAB_DIR / "cap30"
EVIDENCE_DIR = LAB_DIR.parent / "evidence"
if str(LAB_DIR) not in sys.path:
    sys.path.insert(0, str(LAB_DIR))

import capstone30
import oracle30


class TestChapter30Capstone(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.suite = capstone30.run_capstone_suite()
        cls.c1_cfg = capstone30.load_fixture("cycle1.json")
        cls.c2_cfg = capstone30.load_fixture("cycle2_amendment.json")
        cls.shock_cfg = capstone30.load_fixture("withdrawal_shock.json")

    def test_01_fixtures_and_blank_worksheet_alignment(self):
        for fname in ("cycle1.json", "cycle2_amendment.json", "withdrawal_shock.json", "blank.csv"):
            self.assertTrue((CAP30_DIR / fname).exists(), f"Missing fixture {fname}")
        with (CAP30_DIR / "blank.csv").open(encoding="utf-8", newline="") as f:
            blank_rows = list(csv.DictReader(f))
        blank_stages = [r["stage_id"] for r in blank_rows]
        suite_stages = [r["stage_id"] for r in self.suite["summary_rows"]]
        self.assertEqual(blank_stages, suite_stages)
        self.assertEqual(len(blank_stages), 5)

    def test_02_strict_input_validators_reject_invalid_values(self):
        with self.assertRaises(ValueError):
            capstone30.parse_nonneg_int(-100, "par_usd")
        with self.assertRaises(ValueError):
            capstone30.parse_nonneg_int(True, "par_usd")
        with self.assertRaises(ValueError):
            capstone30.parse_iso_date("2027/08/19", "settlement_date")
        with self.assertRaises(ValueError):
            capstone30.parse_utc("2027-08-19T12:00:00", "known_at_utc")
        with self.assertRaises(ValueError):
            capstone30.resolve_active_terms(self.c2_cfg["amendment_a4"], "2027-10-15")

    def test_03_cycle1_principal_and_interest_account_reconciliation_zero_residual(self):
        recon = self.suite["cycle_1"]["accounts_reconciliation"]
        ia = recon["interest_account"]
        pa = recon["principal_account"]

        self.assertEqual(ia["opening_interest_cash_usd"], 50_000)
        self.assertEqual(ia["loan_interest_collections_usd"], 1_901_250)
        self.assertEqual(ia["repaid_loan_final_quarterly_interest_usd"], 102_500)
        self.assertEqual(ia["principal_cash_sweep_interest_usd"], 30_000)
        self.assertEqual(ia["total_interest_available_usd"], 2_083_750)
        self.assertEqual(ia["waterfall"]["p5_coverage_diversion_to_principal_usd"], 0)
        self.assertEqual(ia["waterfall"]["p6_equity_distribution_usd"], 646_250)
        self.assertEqual(ia["closing_interest_cash_usd"], 0)
        self.assertEqual(ia["conservation_residual_usd"], 0)
        self.assertTrue(ia["reconciled"])

        self.assertEqual(pa["opening_principal_cash_usd"], 3_000_000)
        self.assertEqual(pa["scheduled_amortization_usd"], 1_000_000)
        self.assertEqual(pa["unscheduled_prepayments_usd"], 4_000_000)
        self.assertEqual(pa["total_principal_available_usd"], 8_000_000)
        self.assertEqual(pa["settled_purchase_outflow_usd"], 7_890_000)
        self.assertEqual(pa["closing_principal_cash_usd"], 110_000)
        self.assertEqual(pa["conservation_residual_usd"], 0)
        self.assertTrue(pa["reconciled"])

        ledger = recon["transaction_ledger"]
        self.assertGreaterEqual(len(ledger), 14)
        last_p = [e for e in ledger if e["account"] == "PRINCIPAL"][-1]
        last_i = [e for e in ledger if e["account"] == "INTEREST"][-1]
        self.assertEqual(last_p["running_balance_usd"], 110_000)
        self.assertEqual(last_i["running_balance_usd"], 0)

    def test_04_cycle1_pro_forma_tests_primary_backup_and_exclusions(self):
        d1 = self.suite["cycle_1"]
        self.assertEqual(d1["status"], "PROPOSAL_READY")
        self.assertEqual(d1["selected_loan_ids"], ["C1-L1", "C1-L2"])
        self.assertEqual(d1["second_feasible_alternative"]["loan_ids"], ["C1-L1", "C1-L3"])
        pt = d1["post_trade_tests"]
        self.assertTrue(pt["all_tests_pass"])
        self.assertEqual(pt["oc_ratio_exact"], "3337/3000")
        self.assertEqual(pt["ic_ratio_exact"], "38517/25750")
        self.assertEqual(pt["wal_yrs"], "2.8420")
        self.assertEqual(pt["healthcare_pct"], "23.9736%")

        ex_by_id = {e["loan_id"]: e["failed_clauses"] for e in d1["exclusions"]}
        self.assertEqual(ex_by_id["C1-L4"], ["CAP30-CONC-HEALTHCARE"])
        self.assertEqual(ex_by_id["C1-L5"], ["CAP30-ELIG-SENIORITY"])
        self.assertEqual(ex_by_id["C1-L6"], ["CAP30-ELIG-RATING"])

    def test_05_cycle1_point_in_time_known_at_blocks_future_dated_evidence(self):
        terms = capstone30.resolve_active_terms(self.c1_cfg["indenture"], "2027-08-19")["terms"]
        future_cand = copy.deepcopy(self.c1_cfg["candidates"][0])
        future_cand["evidence_known_at_utc"] = "2027-08-17T09:00:00Z"  # after 2027-08-16T12:00:00Z
        failed = capstone30.check_candidate_eligibility(future_cand, terms, self.c1_cfg["known_at_utc"])
        self.assertEqual(failed, ["CAP30-ELIG-RATING"])

    def test_06_cycle1_discount_obligation_carries_at_cost_below_85pct(self):
        terms = capstone30.resolve_active_terms(self.c1_cfg["indenture"], "2027-08-19")["terms"]
        disc_loan = copy.deepcopy(self.c1_cfg["candidates"][2])
        disc_loan["purchase_price_bp"] = 8200  # below 8500 discount threshold
        cost = capstone30.loan_purchase_cost_usd(disc_loan)
        self.assertEqual(cost, 3_280_000)
        self.assertEqual(capstone30.loan_oc_carry_usd(disc_loan, 8500), 3_280_000)
        # Buying a discount obligation should produce zero OC uplift (ACPA stays 100,000,000)
        pt = capstone30.compute_portfolio_tests(
            holdings=self.c1_cfg["settled_holdings"],
            added_loans=[disc_loan],
            principal_cash_usd=8_000_000 - cost,
            capital_structure=self.c1_cfg["capital_structure"],
            terms=terms,
        )
        self.assertEqual(pt["acpa_usd"], 100_000_000)
        self.assertEqual(pt["oc_ratio_exact"], "10/9")

    def test_07_waterfall_coverage_diversion_triggers_on_oc_or_ic_breach(self):
        recon = capstone30.reconcile_cycle_accounts(
            cycle_id="TEST_DIVERT",
            payment_date="2027-08-16",
            settlement_date="2027-08-19",
            opening_principal_cash_usd=3_000_000,
            scheduled_amortization_usd=1_000_000,
            unscheduled_prepayments_usd=4_000_000,
            opening_interest_cash_usd=50_000,
            interest_earning_loans=self.c1_cfg["settled_holdings"],
            repaid_loan_final_quarterly_interest_usd=102_500,
            capital_structure=self.c1_cfg["capital_structure"],
            pre_trade_oc_pass=False,
            pre_trade_ic_pass=True,
            settled_purchases=[],
        )
        wf = recon["interest_account"]["waterfall"]
        self.assertEqual(wf["p5_coverage_diversion_to_principal_usd"], 646_250)
        self.assertEqual(wf["p6_equity_distribution_usd"], 0)
        self.assertEqual(recon["principal_account"]["interest_diversion_in_usd"], 646_250)
        self.assertEqual(recon["principal_account"]["closing_principal_cash_usd"], 8_646_250)
        self.assertEqual(recon["interest_account"]["conservation_residual_usd"], 0)
        self.assertEqual(recon["principal_account"]["conservation_residual_usd"], 0)

    def test_08_cycle1_to_cycle2_rollforward_conservation_and_wal_aging(self):
        c1 = self.suite["cycle_1"]
        c2a = self.suite["cycle_2a_pre_shock"]
        self.assertEqual(
            c2a["accounts_reconciliation"]["principal_account"]["opening_principal_cash_usd"],
            c1["accounts_reconciliation"]["principal_account"]["closing_principal_cash_usd"],
        )
        self.assertEqual(
            c2a["accounts_reconciliation"]["interest_account"]["opening_interest_cash_usd"],
            c1["accounts_reconciliation"]["interest_account"]["closing_interest_cash_usd"],
        )
        aged, amort, prepay = capstone30.apply_cycle2_rollforward(c1["closing_holdings"], self.c2_cfg)
        self.assertEqual(amort, 3_000_000)
        self.assertEqual(prepay, 3_000_000)
        self.assertEqual(sum(h["par_usd"] for h in aged), 94_000_000)
        b01 = next(h for h in aged if h["loan_id"] == "B30-01")
        self.assertEqual(b01["par_usd"], 18_000_000)
        self.assertEqual(b01["wal_hundredths"], 245)  # 270 - 25

    def test_09_amendment_a4_switch_blocks_c2l4_healthcare_and_c2l3_wal(self):
        aged, amort, prepay = capstone30.apply_cycle2_rollforward(
            self.suite["cycle_1"]["closing_holdings"], self.c2_cfg
        )
        avail_cash = 110_000 + amort + prepay
        terms_amd3 = capstone30.resolve_active_terms(self.c1_cfg["indenture"], "2027-11-18")["terms"]
        terms_amd4 = capstone30.resolve_active_terms(self.c2_cfg["amendment_a4"], "2027-11-18")["terms"]

        c2_l4 = next(c for c in self.c2_cfg["candidates"] if c["loan_id"] == "C2-L4")
        c2_l3 = next(c for c in self.c2_cfg["candidates"] if c["loan_id"] == "C2-L3")

        # Counterfactual PASS under AMD-03
        self.assertTrue(
            capstone30.compute_portfolio_tests(
                aged, [c2_l4], avail_cash - capstone30.loan_purchase_cost_usd(c2_l4),
                self.c1_cfg["capital_structure"], terms_amd3
            )["all_tests_pass"]
        )
        self.assertTrue(
            capstone30.compute_portfolio_tests(
                aged, [c2_l3], avail_cash - capstone30.loan_purchase_cost_usd(c2_l3),
                self.c1_cfg["capital_structure"], terms_amd3
            )["all_tests_pass"]
        )
        # Binding FAIL under A4
        ex_c2a = {e["loan_id"]: e["failed_clauses"] for e in self.suite["cycle_2a_pre_shock"]["exclusions"]}
        self.assertEqual(ex_c2a["C2-L4"], ["CAP30-CONC-HEALTHCARE"])
        self.assertEqual(ex_c2a["C2-L3"], ["CAP30-QUAL-WAL"])
        self.assertEqual(terms_amd4["healthcare_cap_bp"], 2200)
        self.assertEqual(terms_amd4["active_max_wal_hundredths"], 275)

    def test_10_unverified_draft_amendment_halts_execution(self):
        draft_a4 = copy.deepcopy(self.c2_cfg["amendment_a4"])
        draft_a4["amendment_status"] = "PENDING_HUMAN_REVIEW"
        res = capstone30.resolve_active_terms(draft_a4, "2027-11-18")
        self.assertFalse(res["resolved"])
        self.assertEqual(res["block_status"], "UNVERIFIED_AMENDMENT_BLOCKED")

    def test_11_unknown_active_clause_surfaced_explicitly_zero_silent_relaxation(self):
        uk = self.suite["unknown_clause_guard"]
        self.assertEqual(uk["status"], "BLOCKED_UNKNOWN_CLAUSE")
        self.assertEqual(uk["unknown_clauses"], ["CAP30-ESG-CARBON-CAP"])
        self.assertEqual(uk["selected_loan_ids"], [])
        self.assertTrue(uk["zero_silent_relaxation"])

        mut = copy.deepcopy(self.c2_cfg["amendment_a4"])
        mut["active_clauses"].append({"clause_id": "CAP30-COV-LITE-BUCKET", "max_bp": 6000})
        mut["active_clauses"].append({"clause_id": "CAP30-GEO-NON-US-CAP", "max_bp": 1000})
        res = capstone30.resolve_active_terms(mut, "2027-11-18")
        self.assertFalse(res["resolved"])
        self.assertEqual(res["block_status"], "BLOCKED_UNKNOWN_CLAUSE")
        self.assertEqual(res["unknown_clauses"], ["CAP30-COV-LITE-BUCKET", "CAP30-GEO-NON-US-CAP"])

    def test_12_cycle2a_pre_shock_approval_and_dossier_hash_integrity(self):
        d2a = self.suite["cycle_2a_pre_shock"]
        self.assertEqual(d2a["status"], "PROPOSAL_READY")
        self.assertEqual(d2a["compliance_epoch"], 1)
        self.assertEqual(d2a["selected_loan_ids"], ["C2-L1"])
        self.assertEqual(d2a["second_feasible_alternative"]["loan_ids"], ["C2-L5"])
        self.assertEqual(d2a["feasible_non_empty_subset_count"], 3)
        rehash = capstone30.sha256_canonical({k: v for k, v in d2a.items() if k != "dossier_hash"})
        self.assertEqual(d2a["dossier_hash"], rehash)

    def test_13_reopen_path_2b_preserves_immutable_original_and_rejects_stale_backup_c2l5(self):
        d2a = self.suite["cycle_2a_pre_shock"]
        r2b = self.suite["reopenings"]["SHOCK_2B_WITHDRAW_AND_SHIFT"]
        self.assertTrue(r2b["immutable_original_preserved"])
        self.assertEqual(r2b["immutable_original_dossier_hash"], d2a["dossier_hash"])
        self.assertEqual(r2b["immutable_original_dossier"], d2a)

        # Stale backup C2-L5 must fail CAP30-QUAL-WAL under 2027-12-08 step-down (2.65y)
        self.assertEqual(r2b["stale_backup_recheck"]["stale_backup_loan_ids"], ["C2-L5"])
        self.assertFalse(r2b["stale_backup_recheck"]["still_feasible_after_shift"])
        self.assertEqual(
            r2b["stale_backup_recheck"]["recheck_exclusions"][0]["failed_clauses"],
            ["CAP30-QUAL-WAL"],
        )

        d2b = r2b["reopened_dossier"]
        self.assertEqual(d2b["status"], "PROPOSAL_READY")
        self.assertEqual(d2b["compliance_epoch"], 2)
        self.assertEqual(d2b["settlement_date"], "2027-12-08")
        self.assertEqual(d2b["active_terms"]["active_max_wal_hundredths"], 265)
        self.assertEqual(d2b["selected_loan_ids"], ["C2-L2"])
        self.assertEqual(d2b["purchase_cost_usd"], 3_960_000)
        self.assertEqual(d2b["post_trade_tests"]["oc_ratio_exact"], "2003/1800")
        self.assertEqual(d2b["post_trade_tests"]["ic_ratio_exact"], "170972/115875")
        self.assertEqual(
            d2b["accounts_reconciliation"]["principal_account"]["closing_principal_cash_usd"], 2_150_000
        )
        self.assertEqual(d2b["superseded_dossier_ref"]["superseded_dossier_hash"], d2a["dossier_hash"])

    def test_14_reopen_path_2c_emits_no_feasible_set_certificate_and_cash_retention_valuation(self):
        d2a = self.suite["cycle_2a_pre_shock"]
        r2c = self.suite["reopenings"]["SHOCK_2C_SEVERE_WITHDRAWAL_NO_FEASIBLE"]
        self.assertTrue(r2c["immutable_original_preserved"])
        self.assertEqual(r2c["immutable_original_dossier_hash"], d2a["dossier_hash"])

        d2c = r2c["reopened_dossier"]
        self.assertEqual(d2c["status"], "NO_FEASIBLE_SET")
        self.assertEqual(d2c["recommendation"], "HOLD_CASH")
        self.assertEqual(d2c["selected_loan_ids"], [])
        self.assertEqual(d2c["purchase_cost_usd"], 0)
        self.assertEqual(
            d2c["accounts_reconciliation"]["principal_account"]["closing_principal_cash_usd"], 6_110_000
        )

        cert = d2c["no_feasible_certificate"]
        self.assertIsNotNone(cert)
        self.assertEqual(cert["certificate_type"], "NO_FEASIBLE_SET_CERTIFICATE")
        self.assertEqual(cert["all_binding_clauses"], ["CAP30-CONC-HEALTHCARE", "CAP30-QUAL-WAL"])
        by_cand = {e["loan_id"]: e["failed_clauses"] for e in cert["binding_clauses_by_candidate"]}
        self.assertEqual(
            by_cand,
            {
                "C2-L3": ["CAP30-QUAL-WAL"],
                "C2-L4": ["CAP30-CONC-HEALTHCARE"],
                "C2-L5": ["CAP30-QUAL-WAL"],
            },
        )
        crv = cert["cash_retention_valuation"]
        self.assertEqual(crv["principal_cash_retained_usd"], 6_110_000)
        self.assertEqual(crv["annual_cash_sweep_carry_usd"], "244400.00")
        self.assertEqual(crv["quarterly_cash_sweep_carry_usd"], "61100.00")
        self.assertEqual(crv["pro_forma_oc_ratio"], "3337/3000")
        self.assertEqual(crv["pro_forma_ic_ratio"], "18636/12875")
        self.assertEqual(crv["opportunity_cost_vs_superseded_annual_usd"], "251500.00")

    def test_15_reopening_rejects_non_incremented_epoch_and_tampered_original_hash(self):
        d1 = self.suite["cycle_1"]
        d2a = copy.deepcopy(self.suite["cycle_2a_pre_shock"])
        aged, amort, prepay = capstone30.apply_cycle2_rollforward(d1["closing_holdings"], self.c2_cfg)
        shock = copy.deepcopy(self.shock_cfg["shocks"][0])

        # Tampered original dossier hash must fail integrity check
        d2a_tampered = copy.deepcopy(d2a)
        d2a_tampered["purchase_cost_usd"] = 1
        with self.assertRaises(AssertionError):
            capstone30.reopen_after_shock(
                d2a_tampered, shock, self.c2_cfg, d1, self.c1_cfg["capital_structure"], aged, amort, prepay
            )

        # Non-incremented compliance epoch must be rejected
        bad_shock = copy.deepcopy(shock)
        bad_shock["new_compliance_epoch"] = 1
        with self.assertRaises(ValueError):
            capstone30.reopen_after_shock(
                d2a, bad_shock, self.c2_cfg, d1, self.c1_cfg["capital_structure"], aged, amort, prepay
            )

    def test_16_larch_bank_risk_non_inference_wall_across_both_cycles(self):
        lb1 = self.suite["cycle_1"]["larch_bank_risk_statement"]
        self.assertEqual(lb1["capital_status"], "CAPITAL_RELIEF_ELIGIBLE_SEPARATELY_VERIFIED")
        self.assertEqual(lb1["recognized_rwa_usd"], 11_550_000)
        self.assertEqual(lb1["total_retained_spv_exposure_usd"], 11_000_000)
        self.assertEqual(lb1["off_tranche_absent_from_oc_ic_usd"], 6_000_000)
        self.assertFalse(lb1["inferred_from_clo_tests"])
        self.assertTrue(lb1["non_inference_wall_enforced"])

        for d in (
            self.suite["cycle_2a_pre_shock"],
            self.suite["reopenings"]["SHOCK_2B_WITHDRAW_AND_SHIFT"]["reopened_dossier"],
            self.suite["reopenings"]["SHOCK_2C_SEVERE_WITHDRAWAL_NO_FEASIBLE"]["reopened_dossier"],
        ):
            lb = d["larch_bank_risk_statement"]
            self.assertTrue(lb["haven_spv_tests_pass"])
            self.assertEqual(lb["capital_status"], "CAPITAL_RELIEF_UNPROVEN")
            self.assertEqual(lb["recognized_rwa_usd"], 100_000_000)
            self.assertEqual(lb["recognized_rwa_relief_usd"], 0)
            self.assertEqual(lb["failed_cre40_24_gates"], ["srt_quantitative_test_confirmed"])
            self.assertTrue(lb["desk_memo_claim_struck"])
            self.assertFalse(lb["inferred_from_clo_tests"])

        # Direct banking-book overlap check on C2-L5
        c2_l5 = next(c for c in self.c2_cfg["candidates"] if c["loan_id"] == "C2-L5")
        lb_l5 = capstone30.build_larch_bank_risk_statement(self.c2_cfg["larch_bank_risk"], [c2_l5], True)
        self.assertEqual(lb_l5["selected_loans_direct_banking_book_overlap_usd"], 1_500_000)

    def test_17_deterministic_replay_produces_identical_hashes_and_evidence_parity(self):
        replay = capstone30.run_capstone_suite()
        self.assertEqual(replay, self.suite)
        with (EVIDENCE_DIR / "capstone30.json").open(encoding="utf-8") as f:
            saved = json.load(f)
        self.assertEqual(saved, self.suite)
        with (EVIDENCE_DIR / "cap30-key.csv").open(encoding="utf-8", newline="") as f:
            csv_rows = list(csv.DictReader(f))
        self.assertEqual(len(csv_rows), len(self.suite["summary_rows"]))
        for saved_r, live_r in zip(csv_rows, self.suite["summary_rows"]):
            for k, v in live_r.items():
                self.assertEqual(saved_r[k], str(v))

    def test_18_independent_oracle30_passes_and_matches_oracle30_txt(self):
        # Prove oracle30.py does NOT import capstone30
        tree = ast.parse((LAB_DIR / "oracle30.py").read_text(encoding="utf-8"))
        imported_names = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported_names.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported_names.add(node.module)
        self.assertNotIn("capstone30", imported_names)

        summary = oracle30.verify_all()
        self.assertEqual(summary["stages_verified"], 5)
        self.assertEqual(summary["cycle_2a_hash"], self.suite["cycle_2a_pre_shock"]["dossier_hash"])
        expected_txt = oracle30.format_report(summary)
        saved_txt = (EVIDENCE_DIR / "oracle30.txt").read_text(encoding="utf-8")
        self.assertEqual(saved_txt, expected_txt)


if __name__ == "__main__":
    unittest.main()
