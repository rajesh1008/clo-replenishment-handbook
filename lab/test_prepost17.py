"""Comprehensive unit and boundary test suite for Chapter 17 (Branch P17)."""
import csv
from datetime import date, timedelta
from fractions import Fraction as F
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

LAB_DIR = Path(__file__).resolve().parent
EVIDENCE_DIR = LAB_DIR.parent / "evidence"
if str(LAB_DIR) not in sys.path:
    sys.path.insert(0, str(LAB_DIR))

import oracle17
import prepost17


def _make_leg(
    leg_id="T_LEG",
    proposal_id="CUSTOM",
    action="buy",
    facility="NQ_CUSTOM_01",
    borrower="B_CUSTOM",
    sector="other",
    par_usd=1_000_000,
    price_bp=10_000,
    settle_offset_days=3,
    rank="FIRST",
    country="US",
    currency="USD_ONLY",
    grade="B",
    maturity="2030-06-30",
):
    t_date = prepost17.TRADE_DATE
    s_date = t_date + timedelta(days=settle_offset_days)
    return {
        "leg_id": leg_id,
        "proposal_id": proposal_id,
        "role": "proposal_leg",
        "action": action,
        "facility": facility,
        "borrower": borrower,
        "sector": sector,
        "par_usd": par_usd,
        "price_bp": price_bp,
        "cash_usd": prepost17.exact_cash_value(par_usd, price_bp),
        "trade_date": t_date,
        "settle_offset_days": settle_offset_days,
        "settle_date": s_date,
        "rank": rank,
        "country": country,
        "currency": currency,
        "grade": grade,
        "maturity": maturity,
        "notes": "",
    }


class TestP17FixturesAndValidation(unittest.TestCase):
    def test_01_fixture_load_and_opening_identities(self):
        fx = prepost17.load_fixture()
        self.assertEqual(len(fx["opening_loans"]), 14)
        self.assertEqual(sum(r["par_usd"] for r in fx["opening_loans"]), 97_000_000)
        self.assertEqual(fx["opening_cash"], 3_000_000)
        self.assertEqual(fx["covered_debt"], 90_000_000)
        health_open = sum(r["par_usd"] for r in fx["opening_loans"] if r["sector"] == "health")
        self.assertEqual(health_open, 20_000_000)
        for pid in prepost17.STANDARD_SCENARIOS:
            self.assertIn(pid, fx["proposals"])

    def test_02_strict_validation_rejects_bad_inputs(self):
        # Bad integer / boolean / date helpers
        with self.assertRaises(ValueError):
            prepost17.whole_int(True)
        with self.assertRaises(ValueError):
            prepost17.whole_int(-100)
        with self.assertRaises(ValueError):
            prepost17.whole_int("12.34")
        with self.assertRaises(ValueError):
            prepost17.parse_iso_date("2027-4-26")

        # Selling unheld facility or more than held par
        fx = prepost17.load_fixture()
        with self.assertRaises(ValueError):
            prepost17.evaluate_proposal(
                "BAD_SELL",
                [_make_leg(action="sell", facility="NQ_NONEXISTENT", par_usd=1_000_000)],
                fixture=fx,
            )
        with self.assertRaises(ValueError):
            prepost17.evaluate_proposal(
                "OVERSIZE_SELL",
                [_make_leg(action="sell", facility="NQ_HC_01", borrower="B_HARBOUR_HEALTH", sector="health", par_usd=9_000_000)],
                fixture=fx,
            )

        # Mismatched settle_date vs trade_date + settle_offset_days in CSV
        bad_csv = (
            "leg_id,proposal_id,role,action,facility,borrower,sector,par_usd,price_bp,"
            "trade_date,settle_offset_days,settle_date,rank,country,currency,grade,maturity,notes\n"
            "X1,BASELINE,opening_loan,hold,F1,B1,other,97000000,10000,2027-04-26,3,2027-05-03,"
            "FIRST,US,USD_ONLY,B,2030-06-30,bad offset\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "bad.csv"
            p.write_text(bad_csv, encoding="utf-8")
            with self.assertRaises(ValueError):
                prepost17.load_fixture(p)


class TestP17CoreScenarios(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bundle = prepost17.run_all()

    def test_03_scenario_a_atomic_mismatch_interim_cash_deficit_vs_final_pass(self):
        r = self.bundle["scenarios"]["P17_ATOMIC_MISMATCH"]
        # Economics: sell 8m @ 98.50 = 7.88m; buy 10m @ 96.00 = 9.60m; net par build = +280k
        self.assertEqual(r["economics"]["total_sell_par"], 8_000_000)
        self.assertEqual(r["economics"]["total_sell_proceeds"], 7_880_000)
        self.assertEqual(r["economics"]["total_buy_par"], 10_000_000)
        self.assertEqual(r["economics"]["total_buy_cost"], 9_600_000)
        self.assertEqual(r["economics"]["net_par_build"], 280_000)

        # T+0 opening
        self.assertEqual(r["t0"]["cleared_cash"], 3_000_000)
        self.assertEqual(r["t0"]["health_pct_base"], "20.00%")
        self.assertEqual(r["t0"]["status"], "pass")

        # T+3 interim: cash deficit -6.60m AND healthcare 30.00% breach!
        self.assertEqual(r["t3"]["cleared_cash"], -6_600_000)
        self.assertEqual(r["t3"]["pending_sale_proceeds"], 7_880_000)
        self.assertEqual(r["t3"]["projected_net_cash"], 1_280_000)
        self.assertEqual(r["t3"]["health_par"], 30_000_000)
        self.assertEqual(r["t3"]["health_pct_base"], "30.00%")
        self.assertEqual(r["t3"]["status"], "fail")
        self.assertIn("interim_cash_deficit", r["t3"]["binding_failures"])
        self.assertIn("healthcare_concentration", r["t3"]["binding_failures"])

        # T+7 final: cash +1.28m PASS, health 22.00% PASS, Par OC 2507/2250, Cost OC 2497/2250
        self.assertEqual(r["t7"]["cleared_cash"], 1_280_000)
        self.assertEqual(r["t7"]["settled_loans_par"], 99_000_000)
        self.assertEqual(r["t7"]["settled_collateral_par"], 100_280_000)
        self.assertEqual(r["t7"]["settled_collateral_cost"], 99_880_000)
        self.assertEqual(F(r["t7"]["par_oc_ratio"]), F(2507, 2250))
        self.assertEqual(F(r["t7"]["cost_oc_ratio"]), F(2497, 2250))
        self.assertEqual(r["t7"]["health_pct_base"], "22.00%")
        self.assertEqual(r["t7"]["status"], "pass")

        # Overall decision MUST BE FAIL because T+3 failed!
        self.assertTrue(r["diagnostics"]["final_numeric_only_pass"])
        self.assertTrue(r["diagnostics"]["interim_cash_trap"])
        self.assertEqual(r["overall_decision"], "FAIL")
        self.assertFalse(r["approved"])

    def test_04_remediation_controls_aligned_and_sale_first_pass_all_dates(self):
        aligned = self.bundle["scenarios"]["P17_ATOMIC_ALIGNED"]
        self.assertEqual(aligned["t0"]["cleared_cash"], 3_000_000)
        self.assertEqual(aligned["t3"]["cleared_cash"], 3_000_000)
        self.assertEqual(aligned["t3"]["health_pct_base"], "20.00%")
        self.assertEqual(aligned["t7"]["cleared_cash"], 1_280_000)
        self.assertEqual(aligned["t7"]["health_pct_base"], "22.00%")
        self.assertEqual(aligned["overall_decision"], "PASS")
        self.assertTrue(aligned["approved"])
        self.assertEqual(aligned["binding_constraints"], [])

        sale_first = self.bundle["scenarios"]["P17_SALE_FIRST"]
        self.assertEqual(sale_first["t3"]["cleared_cash"], 10_880_000)
        self.assertEqual(sale_first["t3"]["health_pct_base"], "12.00%")
        self.assertEqual(F(sale_first["t3"]["par_oc_ratio"]), F(2497, 2250))
        self.assertEqual(sale_first["t7"]["cleared_cash"], 1_280_000)
        self.assertEqual(sale_first["overall_decision"], "PASS")
        self.assertTrue(sale_first["approved"])

    def test_05_scenario_b_removing_sale_causes_final_cash_and_concentration_breach(self):
        no_sale = self.bundle["scenarios"]["P17_NO_SALE"]
        self.assertEqual(no_sale["t7"]["cleared_cash"], -6_600_000)
        self.assertEqual(no_sale["t7"]["health_par"], 30_000_000)
        self.assertEqual(no_sale["t7"]["health_pct_base"], "30.00%")
        self.assertEqual(no_sale["t7"]["status"], "fail")
        self.assertIn("final_cash_deficit", no_sale["t7"]["binding_failures"])
        self.assertIn("healthcare_concentration", no_sale["t7"]["binding_failures"])
        self.assertEqual(no_sale["overall_decision"], "FAIL")

        # Also verify dynamic ablation helper directly on P17_ATOMIC_MISMATCH
        ablation = prepost17.evaluate_without_sale("P17_ATOMIC_MISMATCH")
        self.assertEqual(ablation["with_sale_t7_cash"], 1_280_000)
        self.assertEqual(ablation["without_sale_t7_cash"], -6_600_000)
        self.assertEqual(ablation["with_sale_t7_health_pct"], "22.00%")
        self.assertEqual(ablation["without_sale_t7_health_pct"], "30.00%")
        self.assertEqual(
            ablation["new_t7_breaches_on_removal"],
            ["final_cash_deficit", "healthcare_concentration"],
        )

    def test_06_scenario_c_acceptance_challenge_unchanged_ratio_fails_eligibility(self):
        ch = self.bundle["scenarios"]["P17_CHALLENGE_INELIGIBLE"]
        # Every portfolio ratio passes or stays unchanged: health 20% -> 20%, OC 111.11% -> 111.11%, cash +500k
        self.assertEqual(ch["t0"]["health_ratio_base"], "1/5")
        self.assertEqual(ch["t7"]["health_ratio_base"], "1/5")
        self.assertEqual(ch["t0"]["health_pct_base"], "20.00%")
        self.assertEqual(ch["t7"]["health_pct_base"], "20.00%")
        self.assertEqual(ch["t7"]["health_pct_cpa"], "20.00%")
        self.assertEqual(ch["t7"]["cleared_cash"], 500_000)
        self.assertEqual(F(ch["t7"]["par_oc_ratio"]), F(10, 9))
        self.assertTrue(all(ch["t7"]["checks"].values()))

        # Yet collateral eligibility FAILS on both missing seniority and out-of-limit maturity!
        self.assertEqual(ch["eligibility"]["overall_status"], "fail")
        self.assertFalse(ch["eligibility"]["all_purchases_eligible"])
        leg_el = ch["eligibility"]["legs"][0]
        self.assertEqual(leg_el["fields"]["rank"]["state"], "refer")
        self.assertEqual(leg_el["fields"]["rank"]["reason"], "missing_rank")
        self.assertEqual(leg_el["fields"]["maturity"]["state"], "fail")
        self.assertIn("maturity_exceeds_limit", leg_el["fields"]["maturity"]["reason"])

        self.assertTrue(ch["diagnostics"]["health_ratio_unchanged"])
        self.assertTrue(ch["diagnostics"]["unchanged_health_ineligible_trap"])
        self.assertEqual(ch["overall_decision"], "FAIL")
        self.assertFalse(ch["approved"])

    def test_07_acceptance_challenge_missing_seniority_only_blocks_as_refer(self):
        ch_nr = self.bundle["scenarios"]["P17_CHALLENGE_MISSING_RANK"]
        self.assertEqual(ch_nr["t0"]["health_pct_base"], "20.00%")
        self.assertEqual(ch_nr["t7"]["health_pct_base"], "20.00%")
        self.assertTrue(all(ch_nr["t7"]["checks"].values()))
        self.assertEqual(ch_nr["eligibility"]["overall_status"], "refer")
        self.assertEqual(ch_nr["overall_decision"], "REFER")
        self.assertFalse(ch_nr["approved"])
        self.assertTrue(ch_nr["diagnostics"]["unchanged_health_ineligible_trap"])

    def test_08_acceptance_challenge_hc_swap_keeps_all_metrics_identical_yet_fails(self):
        sw = self.bundle["scenarios"]["P17_CHALLENGE_HC_SWAP_INELIG"]
        self.assertEqual(sw["t7"]["cleared_cash"], 3_000_000)
        self.assertEqual(sw["t7"]["settled_loans_par"], 97_000_000)
        self.assertEqual(sw["t7"]["health_par"], 20_000_000)
        self.assertEqual(sw["t7"]["health_pct_base"], "20.00%")
        self.assertEqual(sw["t7"]["health_pct_cpa"], "20.00%")
        self.assertEqual(F(sw["t7"]["par_oc_ratio"]), F(10, 9))
        self.assertEqual(sw["eligibility"]["overall_status"], "fail")
        self.assertEqual(sw["overall_decision"], "FAIL")
        self.assertFalse(sw["approved"])


class TestP17BoundariesAndOracle(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fx = prepost17.load_fixture()

    def test_09_inclusive_cash_floor_boundary(self):
        # Spend exact 3,000,000 opening cash -> cleared_cash == 0 MUST PASS
        res_zero = prepost17.evaluate_proposal(
            "CASH_ZERO",
            [_make_leg(par_usd=3_000_000, price_bp=10_000, sector="other")],
            fixture=self.fx,
        )
        self.assertEqual(res_zero["t3"]["cleared_cash"], 0)
        self.assertTrue(res_zero["t3"]["checks"]["cash_ok"])
        self.assertEqual(res_zero["overall_decision"], "PASS")

        # Spend 3,000,001 -> cleared_cash == -1 MUST FAIL
        res_neg = prepost17.evaluate_proposal(
            "CASH_NEG1",
            [_make_leg(par_usd=3_000_001, price_bp=10_000, sector="other")],
            fixture=self.fx,
        )
        self.assertEqual(res_neg["t3"]["cleared_cash"], -1)
        self.assertFalse(res_neg["t3"]["checks"]["cash_ok"])
        self.assertEqual(res_neg["overall_decision"], "FAIL")

    def test_10_inclusive_healthcare_cap_boundary(self):
        # Sell 5m non-health at par T+3 (cash -> 8m) and buy exact 5m health -> health == 25m (25.00% PASS)
        sell_ot = _make_leg(
            leg_id="S_OT", action="sell", facility="NQ_OT_01", borrower="B_ALDER_IND",
            sector="other", par_usd=5_000_000, price_bp=10_000, settle_offset_days=3,
        )
        buy_hc_exact = _make_leg(
            leg_id="B_HC_EXACT", action="buy", facility="NQ_HC_NEW", borrower="B_NEW_HC",
            sector="health", par_usd=5_000_000, price_bp=10_000, settle_offset_days=3,
        )
        res_pass = prepost17.evaluate_proposal("HC_25_EXACT", [sell_ot, buy_hc_exact], fixture=self.fx)
        self.assertEqual(res_pass["t3"]["health_par"], 25_000_000)
        self.assertEqual(res_pass["t3"]["health_pct_base"], "25.00%")
        self.assertTrue(res_pass["t3"]["checks"]["health_ok"])
        self.assertEqual(res_pass["overall_decision"], "PASS")

        # Buy 5,000,001 health -> 25,000,001 > 25,000,000 MUST FAIL
        buy_hc_over = _make_leg(
            leg_id="B_HC_OVER", action="buy", facility="NQ_HC_NEW", borrower="B_NEW_HC",
            sector="health", par_usd=5_000_001, price_bp=10_000, settle_offset_days=3,
        )
        res_fail = prepost17.evaluate_proposal("HC_25_OVER", [sell_ot, buy_hc_over], fixture=self.fx)
        self.assertEqual(res_fail["t3"]["health_par"], 25_000_001)
        self.assertFalse(res_fail["t3"]["checks"]["health_ok"])
        self.assertIn("healthcare_concentration", res_fail["binding_constraints"])
        self.assertEqual(res_fail["overall_decision"], "FAIL")

    def test_11_inclusive_single_obligor_cap_boundary(self):
        # Existing B_ALDER_IND has 7,000,000; adding 3,000,000 reaches exact 10,000,000 (10.00% PASS)
        add_3m = _make_leg(
            leg_id="B_ADD3", action="buy", facility="NQ_OT_01_B", borrower="B_ALDER_IND",
            sector="other", par_usd=3_000_000, price_bp=10_000, settle_offset_days=3,
        )
        res_pass = prepost17.evaluate_proposal("OBL_10_EXACT", [add_3m], fixture=self.fx)
        self.assertEqual(res_pass["t3"]["max_obligor_par"], 10_000_000)
        self.assertEqual(res_pass["t3"]["max_obligor_pct"], "10.00%")
        self.assertTrue(res_pass["t3"]["checks"]["obligor_ok"])
        self.assertEqual(res_pass["overall_decision"], "PASS")

        # Sell 1m of another loan for cash, then add 3,000,001 to B_ALDER_IND -> 10,000,001 MUST FAIL
        sell_other = _make_leg(
            leg_id="S_O2", action="sell", facility="NQ_OT_02", borrower="B_BRAMBLE_TECH",
            sector="other", par_usd=1_000_000, price_bp=10_000, settle_offset_days=3,
        )
        add_over = _make_leg(
            leg_id="B_ADDOVER", action="buy", facility="NQ_OT_01_B", borrower="B_ALDER_IND",
            sector="other", par_usd=3_000_001, price_bp=10_000, settle_offset_days=3,
        )
        res_fail = prepost17.evaluate_proposal("OBL_10_OVER", [sell_other, add_over], fixture=self.fx)
        self.assertEqual(res_fail["t3"]["max_obligor_par"], 10_000_001)
        self.assertFalse(res_fail["t3"]["checks"]["obligor_ok"])
        self.assertIn("single_obligor_concentration", res_fail["binding_constraints"])
        self.assertEqual(res_fail["overall_decision"], "FAIL")

    def test_12_inclusive_maturity_limit_boundaries(self):
        # Exact upper limit 2031-06-30 PASS; 2031-07-01 FAIL
        ok_upper = prepost17.check_field_eligibility("maturity", "2031-06-30")
        self.assertEqual(ok_upper["state"], "pass")
        bad_upper = prepost17.check_field_eligibility("maturity", "2031-07-01")
        self.assertEqual(bad_upper["state"], "fail")

        # Strict lower bound: trade_date 2027-04-26 FAIL; next day 2027-04-27 PASS
        bad_lower = prepost17.check_field_eligibility("maturity", "2027-04-26")
        self.assertEqual(bad_lower["state"], "fail")
        ok_lower = prepost17.check_field_eligibility("maturity", "2027-04-27")
        self.assertEqual(ok_lower["state"], "pass")

        # Empty or malformed -> refer
        self.assertEqual(prepost17.check_field_eligibility("maturity", "")["state"], "refer")
        self.assertEqual(prepost17.check_field_eligibility("maturity", "2030/06/30")["state"], "refer")

    def test_13_inclusive_oc_trigger_boundary(self):
        # Selling 8m at 87.50 realizes exact 1,000,000 loss -> collateral = 99,000,000 -> OC = 99/90 = 110.00% PASS
        sell_at_cliff = _make_leg(
            leg_id="S_OC_EXACT", action="sell", facility="NQ_HC_01", borrower="B_HARBOUR_HEALTH",
            sector="health", par_usd=8_000_000, price_bp=8750, settle_offset_days=3,
        )
        res_pass = prepost17.evaluate_proposal("OC_110_EXACT", [sell_at_cliff], fixture=self.fx)
        self.assertEqual(res_pass["t3"]["settled_collateral_par"], 99_000_000)
        self.assertEqual(F(res_pass["t3"]["par_oc_ratio"]), F(11, 10))
        self.assertTrue(res_pass["t3"]["checks"]["par_oc_ok"])
        self.assertEqual(res_pass["overall_decision"], "PASS")

        # Selling 8m at 87.49 realizes 1,000,800 loss -> collateral = 98,999,200 -> OC < 110% FAIL
        sell_below = _make_leg(
            leg_id="S_OC_BREACH", action="sell", facility="NQ_HC_01", borrower="B_HARBOUR_HEALTH",
            sector="health", par_usd=8_000_000, price_bp=8749, settle_offset_days=3,
        )
        res_fail = prepost17.evaluate_proposal("OC_110_BREACH", [sell_below], fixture=self.fx)
        self.assertEqual(res_fail["t3"]["settled_collateral_par"], 98_999_200)
        self.assertFalse(res_fail["t3"]["checks"]["par_oc_ok"])
        self.assertIn("par_oc_breach", res_fail["binding_constraints"])
        self.assertEqual(res_fail["overall_decision"], "FAIL")

    def test_14_kleene_three_valued_logic_completeness(self):
        self.assertEqual(prepost17.combine_kleene(["pass", "pass"]), "pass")
        self.assertEqual(prepost17.combine_kleene(["pass", "refer"]), "refer")
        self.assertEqual(prepost17.combine_kleene(["refer", "fail"]), "fail")
        self.assertEqual(prepost17.combine_kleene(["pass", "fail", "refer"]), "fail")
        with self.assertRaises(ValueError):
            prepost17.combine_kleene([])
        with self.assertRaises(ValueError):
            prepost17.combine_kleene(["unknown"])

    def test_15_cross_check_against_independent_fraction_oracle(self):
        # Verify oracle17 never imports prepost17
        oracle_src = (LAB_DIR / "oracle17.py").read_text(encoding="utf-8")
        self.assertNotIn("import prepost17", oracle_src)
        self.assertNotIn("from prepost17", oracle_src)

        bundle = prepost17.run_all()
        oracle_sc = oracle17.evaluate_oracle_scenarios()
        self.assertEqual(set(bundle["scenarios"].keys()), set(oracle_sc.keys()))

        for name, o_sc in oracle_sc.items():
            p_sc = bundle["scenarios"][name]
            self.assertEqual(p_sc["eligibility"]["overall_status"], o_sc["elig"], name)
            self.assertEqual(p_sc["overall_decision"], o_sc["decision"], name)
            for tag in ("t0", "t3", "t7"):
                p_cp = p_sc[tag]
                o_cp = o_sc[tag]
                self.assertEqual(F(p_cp["cleared_cash"]), o_cp["cash"], f"{name}.{tag}.cash")
                self.assertEqual(F(p_cp["settled_loans_par"]), o_cp["loans_par"], f"{name}.{tag}.loans")
                self.assertEqual(F(p_cp["settled_collateral_par"]), o_cp["cpa_par"], f"{name}.{tag}.cpa_par")
                self.assertEqual(F(p_cp["settled_collateral_cost"]), o_cp["cpa_cost"], f"{name}.{tag}.cpa_cost")
                self.assertEqual(F(p_cp["par_oc_ratio"]), o_cp["par_oc"], f"{name}.{tag}.par_oc")
                self.assertEqual(F(p_cp["cost_oc_ratio"]), o_cp["cost_oc"], f"{name}.{tag}.cost_oc")
                self.assertEqual(F(p_cp["health_ratio_base"]), o_cp["health_base"], f"{name}.{tag}.health_base")
                self.assertEqual(F(p_cp["health_ratio_cpa"]), o_cp["health_cpa"], f"{name}.{tag}.health_cpa")
                self.assertEqual(p_cp["status"], o_cp["status"], f"{name}.{tag}.status")

    def test_16_evidence_artifacts_match_cli_and_key_schema(self):
        # Verify evidence/prepost17.json matches prepost17.py CLI output exactly
        ev_json = EVIDENCE_DIR / "prepost17.json"
        self.assertTrue(ev_json.exists())
        proc_p = subprocess.run(
            [sys.executable, str(LAB_DIR / "prepost17.py")],
            check=True,
            capture_output=True,
            text=True,
        )
        self.assertEqual(json.loads(proc_p.stdout), json.loads(ev_json.read_text(encoding="utf-8")))

        # Verify evidence/oracle17.txt matches oracle17.py CLI output exactly
        ev_oracle = EVIDENCE_DIR / "oracle17.txt"
        self.assertTrue(ev_oracle.exists())
        proc_o = subprocess.run(
            [sys.executable, str(LAB_DIR / "oracle17.py")],
            check=True,
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc_o.stdout, ev_oracle.read_text(encoding="utf-8"))

        # Verify evidence/p17-key.csv matches blank.csv schema & build_key_rows()
        blank_path = LAB_DIR / "p17" / "blank.csv"
        key_path = EVIDENCE_DIR / "p17-key.csv"
        with blank_path.open(newline="", encoding="utf-8") as fb:
            blank_rows = list(csv.reader(fb))
        with key_path.open(newline="", encoding="utf-8") as fk:
            key_dict_rows = list(csv.DictReader(fk))
            fk.seek(0)
            key_headers = next(csv.reader(fk))

        self.assertEqual(blank_rows[0], key_headers)
        self.assertEqual([r[0] for r in blank_rows[1:]], [r["scenario"] for r in key_dict_rows])
        self.assertEqual(key_dict_rows, prepost17.build_key_rows())


if __name__ == "__main__":
    unittest.main()
