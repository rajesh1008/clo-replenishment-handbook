"""Comprehensive unit, perimeter, CRE40 checklist, SRT, and jurisdiction tests for Chapter 25."""
import csv
import json
import sys
import unittest
from fractions import Fraction as F
from pathlib import Path

LAB_DIR = Path(__file__).resolve().parent
C25_DIR = LAB_DIR / "c25"
EVIDENCE_DIR = LAB_DIR.parent / "evidence"
if str(LAB_DIR) not in sys.path:
    sys.path.insert(0, str(LAB_DIR))

import capital25
import oracle25


class TestC25FixturesAndOperatingBaseline(unittest.TestCase):
    def setUp(self):
        self.exposures = capital25.load_exposures()

    def test_01_load_exposures_and_blank_worksheet_alignment(self):
        self.assertEqual(len(self.exposures), 11)
        struct_counts = {}
        for e in self.exposures:
            struct_counts[e["structure_id"]] = struct_counts.get(e["structure_id"], 0) + 1
            self.assertEqual(e["funded_usd"] + e["unfunded_usd"], e["notional_usd"])
        self.assertEqual(struct_counts, {"TRAD_CLO": 5, "SYNTH_SRT": 3, "SEC_MKT_INV": 3})

        with (C25_DIR / "blank.csv").open(encoding="utf-8", newline="") as f:
            blank_ids = [r["scenario_id"] for r in csv.DictReader(f)]
        expected_ids = [s["scenario_id"] for s in capital25.BENCHMARK_SCENARIOS]
        self.assertEqual(blank_ids, expected_ids)

    def test_02_strict_parsers_reject_invalid_inputs(self):
        with self.assertRaises(ValueError):
            capital25.parse_nonneg_int(-1, "notional_usd")
        with self.assertRaises(ValueError):
            capital25.parse_nonneg_int(True, "notional_usd")
        with self.assertRaises(ValueError):
            capital25.parse_nonneg_int("12.5", "notional_usd")
        with self.assertRaises(ValueError):
            capital25.parse_bool("yes", "flag")
        with self.assertRaises(ValueError):
            capital25.parse_utc("2027-06-21T12:00:00")  # missing Z
        with self.assertRaises(ValueError):
            capital25.evaluate_structure("UNKNOWN_STRUCT", self.exposures)
        with self.assertRaises(ValueError):
            capital25.evaluate_jurisdiction_gate("TRAD_CLO", "MARS", 500)

    def test_03_trustee_oc_ic_exact_ratios_and_invariance_to_off_tranche_exposures(self):
        tv = capital25.compute_trustee_operating_tests()
        self.assertEqual(tv["oc_ratio_exact"], "113/100")
        self.assertEqual(tv["oc_ratio_pct"], "113.00%")
        self.assertTrue(tv["oc_pass"])
        self.assertEqual(tv["oc_cushion_usd"], 2_700_000)

        self.assertEqual(tv["ic_ratio_exact"], "13/10")
        self.assertEqual(tv["ic_ratio_pct"], "130.00%")
        self.assertTrue(tv["ic_pass"])
        self.assertEqual(tv["ic_cushion_usd"], 515_000)

        # Mutating Larch's liquidity facility or rep-warranty contingency must not change Haven OC/IC
        mutated = [dict(e) for e in self.exposures]
        for e in mutated:
            if e["exposure_id"] == "EXP_TRAD_LIQ_FAC":
                e["notional_usd"] = 12_000_000
                e["unfunded_usd"] = 12_000_000
        res_base = capital25.evaluate_structure("TRAD_CLO", self.exposures, jurisdiction="EU")
        res_mut = capital25.evaluate_structure("TRAD_CLO", mutated, jurisdiction="EU")
        self.assertEqual(res_base["trustee_oc_ratio"], res_mut["trustee_oc_ratio"])
        self.assertEqual(res_base["trustee_ic_ratio"], res_mut["trustee_ic_ratio"])
        self.assertGreater(res_mut["retained_economic_usd"], res_base["retained_economic_usd"])


class TestC25TraditionalCLOPerimeterAndCRE40(unittest.TestCase):
    def setUp(self):
        self.exposures = capital25.load_exposures()

    def test_04_trad_clo_identifies_off_tranche_exposures_absent_from_trustee_oc_ic(self):
        res = capital25.evaluate_structure("TRAD_CLO", self.exposures, jurisdiction="EU")
        self.assertEqual(res["bank"], "Larch")
        self.assertEqual(res["funded_retained_usd"], 5_000_000)
        self.assertEqual(res["unfunded_retained_usd"], 6_000_000)
        self.assertEqual(res["retained_economic_usd"], 11_000_000)
        # Acceptance challenge: USD 4m liquidity facility + USD 2m rep-warranty are absent from OC/IC & register
        self.assertEqual(res["off_tranche_absent_usd"], 6_000_000)
        self.assertEqual(res["off_tranche_absent_ids"], ["EXP_TRAD_LIQ_FAC", "EXP_TRAD_REP_WARR"])
        self.assertEqual(res["absent_from_trustee_oc_ic_usd"], 11_000_000)
        self.assertEqual(res["capital_status"], "CAPITAL_RELIEF_ELIGIBLE")
        self.assertEqual(res["recognized_rwa_usd"], 11_550_000)
        self.assertEqual(res["recognized_rwa_relief_usd"], 88_450_000)
        self.assertEqual(res["legal_pool_on_bs_usd"], 0)

    def test_05_trad_clo_flags_capital_relief_unproven_when_true_sale_unconfirmed(self):
        res = capital25.evaluate_structure(
            "TRAD_CLO",
            self.exposures,
            jurisdiction="EU",
            checklist={"legal_true_sale_confirmed": False},
        )
        self.assertEqual(res["capital_status"], "CAPITAL_RELIEF_UNPROVEN")
        self.assertEqual(res["recognized_rwa_usd"], 100_000_000)
        self.assertEqual(res["recognized_rwa_relief_usd"], 0)
        self.assertEqual(res["legal_pool_on_bs_usd"], 100_000_000)
        self.assertIn("CRE40.24_TRUE_SALE_UNCONFIRMED", res["failure_codes"])
        # Trustee OC/IC still pass — demonstrating operating vs capital divergence!
        self.assertEqual(res["trustee_oc_pct"], "113.00%")
        self.assertEqual(res["trustee_ic_pct"], "130.00%")

    def test_06_trad_clo_flags_capital_relief_unproven_on_srt_quant_or_implicit_support(self):
        res_srt = capital25.evaluate_structure(
            "TRAD_CLO",
            self.exposures,
            jurisdiction="UK",
            checklist={"srt_quantitative_test_confirmed": False},
        )
        self.assertEqual(res_srt["capital_status"], "CAPITAL_RELIEF_UNPROVEN")
        self.assertEqual(res_srt["recognized_rwa_usd"], 100_000_000)
        self.assertEqual(res_srt["recognized_rwa_relief_usd"], 0)
        self.assertIn("CRE40.24_SRT_QUANT_UNCONFIRMED", res_srt["failure_codes"])

        res_imp = capital25.evaluate_structure(
            "TRAD_CLO",
            self.exposures,
            jurisdiction="US",
            checklist={"no_implicit_support_confirmed": False},
        )
        self.assertEqual(res_imp["capital_status"], "CAPITAL_RELIEF_UNPROVEN")
        self.assertEqual(res_imp["recognized_rwa_usd"], 100_000_000)
        self.assertEqual(res_imp["recognized_rwa_relief_usd"], 0)
        self.assertIn("CRE40.24_IMPLICIT_SUPPORT_RISK", res_imp["failure_codes"])

    def test_07_trad_clo_cre40_50_rwa_cap_never_exceeds_unsecuritised_pool_rwa(self):
        # Inflate equity vertical slice so naive securitisation RWA > USD 100m
        mutated = [dict(e) for e in self.exposures]
        for e in mutated:
            if e["exposure_id"] == "EXP_TRAD_VERT_EQ":
                e["notional_usd"] = 9_000_000
                e["funded_usd"] = 9_000_000
        res = capital25.evaluate_structure("TRAD_CLO", mutated, jurisdiction="EU")
        self.assertGreater(res["illustrative_post_rwa_usd"], 100_000_000)
        # CRE40.50 cap restricts recognized RWA to pre-securitisation USD 100m
        self.assertEqual(res["recognized_rwa_usd"], 100_000_000)
        self.assertEqual(res["recognized_rwa_relief_usd"], 0)


class TestC25SyntheticSRT(unittest.TestCase):
    def setUp(self):
        self.exposures = capital25.load_exposures()

    def test_08_synth_srt_cash_collateralised_cln_proven_and_tranche_conservation(self):
        res = capital25.evaluate_structure(
            "SYNTH_SRT",
            self.exposures,
            jurisdiction="UK",
            protection_counterparty_rw_bp=0,
        )
        self.assertEqual(res["bank"], "Larch")
        self.assertFalse(res["trustee_oc_ic_applicable"])
        self.assertEqual(res["trustee_oc_ratio"], "N/A")
        self.assertEqual(res["trustee_ic_ratio"], "N/A")
        # Full USD 100m pool remains legally on Larch's balance sheet
        self.assertEqual(res["legal_pool_on_bs_usd"], 100_000_000)
        # Retained = 1m first-loss (0%-1%) + 89m senior (11%-100%) = 90m; protected mezz = 10m (1%-11%)
        self.assertEqual(res["retained_economic_usd"], 90_000_000)
        self.assertEqual(res["protected_notional_usd"], 10_000_000)
        self.assertEqual(
            res["retained_economic_usd"] + res["protected_notional_usd"],
            res["legal_pool_on_bs_usd"],
        )
        # RWA = 1m*1250% (12.5m) + 10m*0% (0) + 89m*15% (13.35m) = 25.85m
        self.assertEqual(res["capital_status"], "CAPITAL_RELIEF_ELIGIBLE")
        self.assertEqual(res["recognized_rwa_usd"], 25_850_000)
        self.assertEqual(res["recognized_rwa_relief_usd"], 74_150_000)
        self.assertEqual(
            res["checklist"]["legal_true_sale_confirmed"],
            "NOT_APPLICABLE_SYNTHETIC_ON_BALANCE_SHEET",
        )

    def test_09_synth_srt_unfunded_guarantee_substitution_counterparty_rwa(self):
        res = capital25.evaluate_structure(
            "SYNTH_SRT",
            self.exposures,
            jurisdiction="EU",
            protection_counterparty_rw_bp=5000,  # 50% RW guarantor
        )
        self.assertEqual(res["capital_status"], "CAPITAL_RELIEF_ELIGIBLE")
        # 12.5m + 5.0m (10m * 50%) + 13.35m = 30.85m
        self.assertEqual(res["recognized_rwa_usd"], 30_850_000)
        self.assertEqual(res["recognized_rwa_relief_usd"], 69_150_000)

    def test_10_synth_srt_flags_capital_relief_unproven_on_cre40_25_failures(self):
        for gate_key, expected_code in (
            ("srt_quantitative_test_confirmed", "CRE40.25_SRT_QUANT_UNCONFIRMED"),
            ("crm_eligibility_confirmed", "CRE40.25_CRM_INELIGIBLE"),
            ("no_implicit_support_confirmed", "CRE40.25_IMPLICIT_SUPPORT_RISK"),
            ("no_maturity_mismatch_unadjusted", "CRE40.25_MATURITY_MISMATCH"),
            ("legal_enforceability_confirmed", "CRE40.25_LEGAL_OPINION_MISSING"),
        ):
            res = capital25.evaluate_structure(
                "SYNTH_SRT",
                self.exposures,
                jurisdiction="UK",
                checklist={gate_key: False},
            )
            self.assertEqual(res["capital_status"], "CAPITAL_RELIEF_UNPROVEN", gate_key)
            self.assertEqual(res["recognized_rwa_usd"], 100_000_000, gate_key)
            self.assertEqual(res["recognized_rwa_relief_usd"], 0, gate_key)
            self.assertIn(expected_code, res["failure_codes"], gate_key)


class TestC25SecondaryInvestorMeridian(unittest.TestCase):
    def setUp(self):
        self.exposures = capital25.load_exposures()

    def test_11_meridian_secondary_erba_and_off_deal_fx_swap_ccr(self):
        res = capital25.evaluate_structure("SEC_MKT_INV", self.exposures, jurisdiction="UK")
        self.assertEqual(res["bank"], "Meridian")
        self.assertEqual(res["reporting_ccy"], "GBP")
        self.assertEqual(res["funded_retained_usd"], 25_000_000)
        self.assertEqual(res["total_ead_usd"], 26_250_000)
        self.assertEqual(res["reporting_ead"], 21_000_000)  # GBP at 0.80
        # Off-deal FX swap CCR EAD (USD 1.25m) is absent from Haven trustee OC/IC & register
        self.assertEqual(res["off_tranche_absent_ids"], ["EXP_INV_FX_SWAP"])
        self.assertEqual(res["off_tranche_absent_usd"], 1_250_000)
        # SEC-ERBA RWA: 4m + 5m + 0.625m = 9.625m USD (7.7m GBP)
        self.assertEqual(res["capital_status"], "INVESTOR_DD_CONFIRMED")
        self.assertEqual(res["recognized_rwa_usd"], 9_625_000)
        self.assertEqual(res["reporting_rwa"], 7_700_000)
        self.assertEqual(res["min_capital_8pct_usd"], 770_000)
        self.assertEqual(res["min_capital_8pct_reporting"], 616_000)

    def test_12_meridian_us_dodd_frank_939a_forces_sec_sa_fallback(self):
        # Even if caller passes use_sec_sa_fallback=False, US jurisdiction forces SEC-SA
        res = capital25.evaluate_structure(
            "SEC_MKT_INV", self.exposures, jurisdiction="US", use_sec_sa_fallback=False
        )
        self.assertTrue(res["sec_sa_fallback_applied"])
        self.assertEqual(res["capital_status"], "INVESTOR_DD_CONFIRMED_SECSA")
        # 20m*25% (5m) + 5m*125% (6.25m) + 0.625m = 11.875m USD (9.5m GBP)
        self.assertEqual(res["recognized_rwa_usd"], 11_875_000)
        self.assertEqual(res["reporting_rwa"], 9_500_000)

    def test_13_meridian_cre40_4_due_diligence_failure_forces_1250pct_penalty(self):
        for gate in ("investor_dd_confirmed", "originator_retention_verified", "rating_or_sa_inputs_verified"):
            res = capital25.evaluate_structure(
                "SEC_MKT_INV",
                self.exposures,
                jurisdiction="EU",
                checklist={gate: False},
            )
            self.assertEqual(res["capital_status"], "INVESTOR_DD_UNPROVEN_1250PCT", gate)
            # 25m * 1250% = 312.5m + 0.625m FX CCR = 313.125m USD (250.5m GBP)
            self.assertEqual(res["recognized_rwa_usd"], 313_125_000, gate)
            self.assertEqual(res["reporting_rwa"], 250_500_000, gate)

    def test_14_meridian_cannot_claim_originator_capital_relief(self):
        res = capital25.evaluate_structure(
            "SEC_MKT_INV",
            self.exposures,
            jurisdiction="UK",
            claim_originator_relief=True,
        )
        self.assertEqual(res["capital_status"], "CAPITAL_RELIEF_UNPROVEN")
        self.assertEqual(res["recognized_rwa_relief_usd"], 0)
        self.assertIn("INVESTOR_CANNOT_CLAIM_ORIGINATOR_RELIEF", res["failure_codes"])


class TestC25JurisdictionCrosswalkAndLossSensitivity(unittest.TestCase):
    def setUp(self):
        self.exposures = capital25.load_exposures()

    def test_15_jurisdiction_crosswalk_india_mrr_mhp_and_synthetic_prohibition(self):
        # India RBI 2021 Directions: >24m corporate loans require 10% MRR and 6m MHP
        res_mrr = capital25.evaluate_structure(
            "TRAD_CLO",
            self.exposures,
            jurisdiction="INDIA",
            loan_maturity_months=60,
            holding_period_months=12,
        )
        self.assertEqual(res_mrr["capital_status"], "CAPITAL_RELIEF_UNPROVEN")
        self.assertEqual(res_mrr["recognized_rwa_usd"], 100_000_000)
        self.assertTrue(any("JURISDICTION_MRR_BREACH:INDIA" in c for c in res_mrr["failure_codes"]))

        # Short-term <=24m loan in India with only 2 months held fails 3m MHP
        gate_mhp = capital25.evaluate_jurisdiction_gate(
            "TRAD_CLO", "INDIA", retention_bp=500, loan_maturity_months=18, holding_period_months=2
        )
        self.assertFalse(gate_mhp["passed"])
        self.assertTrue(any("JURISDICTION_MHP_BREACH:INDIA" in c for c in gate_mhp["failure_codes"]))

        # Synthetic SRT is not permitted under India RBI 2021 Standard Assets Directions
        res_srt_in = capital25.evaluate_structure("SYNTH_SRT", self.exposures, jurisdiction="INDIA")
        self.assertEqual(res_srt_in["capital_status"], "CAPITAL_RELIEF_UNPROVEN")
        self.assertIn("JURISDICTION_SYNTHETIC_NOT_PERMITTED:INDIA", res_srt_in["failure_codes"])

    def test_16_jurisdiction_crosswalk_contains_all_four_regimes(self):
        cw = capital25.JURISDICTION_CROSSWALK
        self.assertEqual(set(cw.keys()), {"US", "UK", "EU", "INDIA"})
        self.assertIn("SS9/13", cw["UK"]["regime_name"])
        self.assertIn("2017/2402", cw["EU"]["regime_name"])
        self.assertIn("2021", cw["INDIA"]["regime_name"])
        self.assertFalse(cw["US"]["sec_erba_permitted"])
        self.assertTrue(cw["EU"]["sec_erba_permitted"])

    def test_17_loss_waterfall_economic_divergence_across_three_structures(self):
        rows = capital25.compute_loss_waterfall_sensitivity()
        self.assertEqual(len(rows), 3)
        r05, r5, r15 = rows
        # 0.5% loss (500k): SRT Larch absorbs 100% (500k) vs TRAD Larch 25k vs Meridian 0
        self.assertEqual(r05["trad_clo_larch_vertical_loss_usd"], 25_000)
        self.assertEqual(r05["synth_srt_larch_total_loss_usd"], 500_000)
        self.assertEqual(r05["sec_mkt_meridian_loss_usd"], 0)
        self.assertTrue(r05["nq1_post_loss_oc_pass"])

        # 5.0% loss (5m): NQ1 OC breaches 110% (107.44%); SRT CLN absorbs 4m, Larch capped at 1m
        self.assertFalse(r5["nq1_post_loss_oc_pass"])
        self.assertEqual(r5["trad_clo_larch_vertical_loss_usd"], 250_000)
        self.assertEqual(r5["synth_srt_larch_total_loss_usd"], 1_000_000)
        self.assertEqual(r5["synth_srt_cln_investor_loss_usd"], 4_000_000)
        self.assertEqual(r5["sec_mkt_meridian_loss_usd"], 0)

        # 15.0% loss (15m): SRT CLN exhausted (10m), Larch senior loses 4m -> total 5m; Meridian loses 2.5m (GBP 2m)
        self.assertEqual(r15["trad_clo_larch_vertical_loss_usd"], 750_000)
        self.assertEqual(r15["synth_srt_larch_first_loss_usd"], 1_000_000)
        self.assertEqual(r15["synth_srt_cln_investor_loss_usd"], 10_000_000)
        self.assertEqual(r15["synth_srt_larch_senior_loss_usd"], 4_000_000)
        self.assertEqual(r15["synth_srt_larch_total_loss_usd"], 5_000_000)
        self.assertEqual(r15["sec_mkt_meridian_loss_usd"], 2_500_000)
        self.assertEqual(r15["sec_mkt_meridian_loss_gbp"], 2_000_000)

    def test_18_independent_oracle_and_evidence_pack_reconciliation(self):
        # Generate/verify evidence pack and run completely independent oracle25
        j_path, k_path = capital25.write_evidence_pack()
        o_path = oracle25.write_oracle_evidence()
        self.assertTrue(j_path.exists())
        self.assertTrue(k_path.exists())
        self.assertTrue(o_path.exists())

        data = json.loads(j_path.read_text(encoding="utf-8"))
        self.assertEqual(data["summary_counts"]["total_scenarios"], 12)
        self.assertEqual(data["summary_counts"]["capital_relief_eligible"], 3)
        self.assertEqual(data["summary_counts"]["capital_relief_unproven"], 6)
        self.assertEqual(data["summary_counts"]["investor_dd_confirmed"], 2)
        self.assertEqual(data["summary_counts"]["investor_dd_penalty_1250"], 1)

        oracle_text = o_path.read_text(encoding="utf-8")
        self.assertIn("ALL CHAPTER 25 ORACLE CHECKS PASSED", oracle_text)
        self.assertIn("12/12 scenarios in capital25.json and c25-key.csv matched 100%", oracle_text)


if __name__ == "__main__":
    unittest.main()
