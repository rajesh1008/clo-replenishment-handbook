"""Comprehensive unit, scope-isolation, and authority test suite for Chapter 20."""
import csv
import json
import sys
import unittest
from fractions import Fraction as F
from pathlib import Path

LAB_DIR = Path(__file__).resolve().parent
E20_DIR = LAB_DIR / "e20"
EVIDENCE_DIR = LAB_DIR.parent / "evidence"
if str(LAB_DIR) not in sys.path:
    sys.path.insert(0, str(LAB_DIR))

import exceptions20
import oracle20


def _make_proposal(**overrides) -> dict:
    """Build a clean passing baseline proposal and apply keyword overrides."""
    base = {
        "proposal_id": "SYNTH_TEST",
        "label": "Synthetic test proposal",
        "sale_type": "ordinary",
        "sale_evidence_verified": False,
        "sold_par": 0,
        "replacement_par": 5_000_000,
        "pre_wal": F("2.90"),
        "post_wal": F("2.95"),
        "pre_warf": F(2750),
        "post_warf": F(2780),
        "pre_oc_bp": 11150,
        "post_oc_bp": 11120,
        "claimed_wal_clause": "E20-M",
        "claimed_warf_clause": "E20-I",
        "claimed_oc_clause": "E20-OC",
        "consent_grantor": "",
        "consent_written": False,
        "consent_trustee_ack": False,
        "consent_scoped_test": "",
        "consent_valid_until_utc": "",
        "event_of_default": False,
    }
    base.update(overrides)
    return base


class TestE20FixturesAndValidation(unittest.TestCase):
    def test_01_load_rulebook_and_proposals(self):
        rb = exceptions20.load_rulebook()
        proposals = exceptions20.load_proposals()
        self.assertEqual(rb["deal"], "North Quay 1")
        self.assertEqual(rb["branch"], "E20")
        self.assertEqual(rb["as_of_utc"], "2027-05-17T12:00:00Z")
        self.assertEqual(len(proposals), 18)
        # Verify blank.csv matches proposals.csv IDs in exact order
        with (E20_DIR / "blank.csv").open(encoding="utf-8", newline="") as f:
            blank_ids = [r["proposal_id"] for r in csv.DictReader(f)]
        self.assertEqual(blank_ids, [p["proposal_id"] for p in proposals])

    def test_02_strict_input_parsers_reject_malformed_values(self):
        with self.assertRaises(ValueError):
            exceptions20.parse_nonneg_fraction("-0.01", "wal")
        with self.assertRaises(ValueError):
            exceptions20.parse_nonneg_fraction("NaN", "wal")
        with self.assertRaises(ValueError):
            exceptions20.parse_nonneg_fraction(True, "wal")
        with self.assertRaises(ValueError):
            exceptions20.parse_nonneg_int(-10, "oc")
        with self.assertRaises(ValueError):
            exceptions20.parse_utc("2027-05-17T12:00:00")  # missing Z
        with self.assertRaises(ValueError):
            exceptions20.parse_bool("yes")


class TestE20CoreClauses(unittest.TestCase):
    def setUp(self):
        self.rb = exceptions20.load_rulebook()

    def test_03_clause_e20m_wal_satisfied_or_maintained(self):
        # Pre-trade WAL failing at 3.15: flat 3.15 MUST PERMIT under E20-M
        p_flat = _make_proposal(pre_wal=F("3.15"), post_wal=F("3.15"))
        r_flat = exceptions20.evaluate_proposal(p_flat, self.rb)
        self.assertEqual(r_flat["decision"], "PERMIT")
        self.assertEqual(r_flat["wal"]["outcome"], "MAINTAINED")
        self.assertIn("E20-M(WAL)", r_flat["clauses_applied"])

        # Pre-trade WAL failing at 3.15: improved 3.05 (still > 3.00) MUST PERMIT
        p_imp = _make_proposal(pre_wal=F("3.15"), post_wal=F("3.05"))
        r_imp = exceptions20.evaluate_proposal(p_imp, self.rb)
        self.assertEqual(r_imp["decision"], "PERMIT")
        self.assertEqual(r_imp["wal"]["outcome"], "IMPROVED")

        # Pre-trade WAL failing at 3.15: worsened 3.16 MUST REJECT
        p_worse = _make_proposal(pre_wal=F("3.15"), post_wal=F("3.16"))
        r_worse = exceptions20.evaluate_proposal(p_worse, self.rb)
        self.assertEqual(r_worse["decision"], "REJECT")
        self.assertIn("WAL_VIOLATION:E20-M_WORSENED", r_worse["rejection_codes"])

    def test_04_clause_e20i_warf_strictly_improved_vs_flat_failure(self):
        # Pre-trade WARF failing at 2860: strictly improved to 2859 MUST PERMIT
        p_imp = _make_proposal(pre_warf=F(2860), post_warf=F(2859))
        r_imp = exceptions20.evaluate_proposal(p_imp, self.rb)
        self.assertEqual(r_imp["decision"], "PERMIT")
        self.assertEqual(r_imp["warf"]["outcome"], "STRICTLY_IMPROVED")
        self.assertIn("E20-I(WARF)", r_imp["clauses_applied"])

        # Pre-trade WARF failing at 2860: unchanged at 2860 MUST REJECT!
        p_flat = _make_proposal(pre_warf=F(2860), post_warf=F(2860))
        r_flat = exceptions20.evaluate_proposal(p_flat, self.rb)
        self.assertEqual(r_flat["decision"], "REJECT")
        self.assertEqual(r_flat["warf"]["outcome"], "REJECTED_FLAT")
        self.assertIn("WARF_VIOLATION:E20-I_NOT_STRICTLY_IMPROVED", r_flat["rejection_codes"])

        # Pre-trade WARF failing at 2860: worsened to 2861 MUST REJECT!
        p_worse = _make_proposal(pre_warf=F(2860), post_warf=F(2861))
        r_worse = exceptions20.evaluate_proposal(p_worse, self.rb)
        self.assertEqual(r_worse["decision"], "REJECT")
        self.assertIn("WARF_VIOLATION:E20-I_WORSENED", r_worse["rejection_codes"])

    def test_05_pre_passing_cannot_be_pushed_into_new_breach(self):
        # Passing WAL (2.95) pushed to 3.01 MUST REJECT even with E20-M
        r_wal = exceptions20.evaluate_proposal(
            _make_proposal(pre_wal=F("2.95"), post_wal=F("3.01")), self.rb
        )
        self.assertEqual(r_wal["decision"], "REJECT")
        self.assertIn("WAL_VIOLATION:NEW_BREACH_NOT_PERMITTED", r_wal["rejection_codes"])

        # Passing WARF (2790) pushed to 2801 MUST REJECT even with E20-I
        r_warf = exceptions20.evaluate_proposal(
            _make_proposal(pre_warf=F(2790), post_warf=F(2801)), self.rb
        )
        self.assertEqual(r_warf["decision"], "REJECT")
        self.assertIn("WARF_VIOLATION:NEW_BREACH_NOT_PERMITTED", r_warf["rejection_codes"])

        # Passing OC (11050) pushed to 10999 MUST REJECT
        r_oc = exceptions20.evaluate_proposal(
            _make_proposal(pre_oc_bp=11050, post_oc_bp=10999), self.rb
        )
        self.assertEqual(r_oc["decision"], "REJECT")
        self.assertIn("OC_VIOLATION:NEW_BREACH_NOT_PERMITTED", r_oc["rejection_codes"])

    def test_06_inclusive_limit_boundaries(self):
        # Exact limits WAL=3.00, WARF=2800, OC=11000 MUST PASS
        p_exact = _make_proposal(
            pre_wal=F("3.00"),
            post_wal=F("3.00"),
            pre_warf=F(2800),
            post_warf=F(2800),
            pre_oc_bp=11000,
            post_oc_bp=11000,
        )
        r = exceptions20.evaluate_proposal(p_exact, self.rb)
        self.assertEqual(r["decision"], "PERMIT")
        self.assertEqual(r["wal"]["outcome"], "SATISFIED")
        self.assertEqual(r["warf"]["outcome"], "SATISFIED")
        self.assertEqual(r["oc"]["outcome"], "SATISFIED")


class TestAcceptanceChallengeScopeIsolation(unittest.TestCase):
    def setUp(self):
        self.rb = exceptions20.load_rulebook()

    def test_07_acceptance_e20m_misapplied_to_warf_rejected(self):
        # Attempting to apply E20-M to WARF MUST BE REJECTED even if WARF is improved or flat
        for post_warf in (F(2860), F(2840), F(2750)):
            p = _make_proposal(
                pre_warf=F(2860), post_warf=post_warf, claimed_warf_clause="E20-M"
            )
            r = exceptions20.evaluate_proposal(p, self.rb)
            self.assertEqual(r["decision"], "REJECT")
            self.assertEqual(r["warf"]["outcome"], "SCOPE_REJECTED")
            self.assertIn("SCOPE_VIOLATION:E20-M_NOT_SCOPED_TO_WARF", r["rejection_codes"])

    def test_08_acceptance_e20m_misapplied_to_oc_rejected(self):
        # Attempting to apply E20-M to OC MUST BE REJECTED even if OC improves or cures
        for post_oc in (10850, 10920, 11050):
            p = _make_proposal(
                pre_oc_bp=10850, post_oc_bp=post_oc, claimed_oc_clause="E20-M"
            )
            r = exceptions20.evaluate_proposal(p, self.rb)
            self.assertEqual(r["decision"], "REJECT")
            self.assertEqual(r["oc"]["outcome"], "SCOPE_REJECTED")
            self.assertIn("SCOPE_VIOLATION:E20-M_NOT_SCOPED_TO_OC", r["rejection_codes"])

    def test_09_cross_clause_scope_isolation_all_pairs(self):
        # Verify E20-I cannot be applied to WAL or OC, and E20-OC/E20-CR/E20-CI cannot cross-apply
        forbidden = [
            ("E20-I", "WAL"),
            ("E20-I", "OC"),
            ("E20-OC", "WAL"),
            ("E20-OC", "WARF"),
            ("E20-CR", "WAL"),
            ("E20-CR", "WARF"),
            ("E20-CI", "WAL"),
            ("E20-CI", "WARF"),
            ("E20-CI", "OC"),
            ("E20-UNKNOWN", "WAL"),
        ]
        for clause_id, test_id in forbidden:
            ok, err = exceptions20.check_clause_scope(clause_id, test_id, self.rb)
            self.assertFalse(ok, f"{clause_id} must not be scoped to {test_id}")
            self.assertTrue(err.startswith("SCOPE_VIOLATION:"))


class TestWrittenConsentAuthority(unittest.TestCase):
    def setUp(self):
        self.rb = exceptions20.load_rulebook()

    def test_10_controlling_class_written_consent_permits_override(self):
        # Exact as-of timestamp (inclusive) permits override on WARF and OC
        p_warf = _make_proposal(
            pre_warf=F(2860),
            post_warf=F(2860),
            claimed_warf_clause="E20-CONSENT",
            consent_grantor="controlling_class_majority",
            consent_written=True,
            consent_trustee_ack=True,
            consent_scoped_test="WARF",
            consent_valid_until_utc="2027-05-17T12:00:00Z",
            event_of_default=False,
        )
        r_warf = exceptions20.evaluate_proposal(p_warf, self.rb)
        self.assertEqual(r_warf["decision"], "PERMIT")
        self.assertIn("E20-CONSENT(WARF)", r_warf["clauses_applied"])

        p_oc = _make_proposal(
            pre_oc_bp=10850,
            post_oc_bp=10900,
            claimed_oc_clause="E20-CONSENT",
            consent_grantor="controlling_class_majority",
            consent_written=True,
            consent_trustee_ack=True,
            consent_scoped_test="OC",
            consent_valid_until_utc="2027-05-18T12:00:00Z",
            event_of_default=False,
        )
        r_oc = exceptions20.evaluate_proposal(p_oc, self.rb)
        self.assertEqual(r_oc["decision"], "PERMIT")
        self.assertIn("E20-CONSENT(OC)", r_oc["clauses_applied"])

    def test_11_all_unauthorized_grantors_rejected(self):
        unauthorized = [
            "collateral_manager",
            "trustee_only",
            "deal_counsel",
            "credit_analyst",
            "desk_head",
            "rating_agency_notice_only",
            "",
        ]
        for grantor in unauthorized:
            p = _make_proposal(
                pre_warf=F(2860),
                post_warf=F(2860),
                claimed_warf_clause="E20-CONSENT",
                consent_grantor=grantor,
                consent_written=True,
                consent_trustee_ack=True,
                consent_scoped_test="WARF",
                consent_valid_until_utc="2027-05-18T12:00:00Z",
                event_of_default=False,
            )
            r = exceptions20.evaluate_proposal(p, self.rb)
            self.assertEqual(r["decision"], "REJECT", f"Grantor {grantor!r} must be rejected")
            self.assertTrue(
                any(c.startswith("AUTHORITY_VIOLATION:") for c in r["rejection_codes"]),
                f"Expected AUTHORITY_VIOLATION for {grantor!r}, got {r['rejection_codes']}",
            )

    def test_12_consent_formalities_oral_unack_wrong_scope_expired_eod(self):
        base_valid = dict(
            pre_warf=F(2860),
            post_warf=F(2860),
            claimed_warf_clause="E20-CONSENT",
            consent_grantor="controlling_class_majority",
            consent_written=True,
            consent_trustee_ack=True,
            consent_scoped_test="WARF",
            consent_valid_until_utc="2027-05-18T12:00:00Z",
            event_of_default=False,
        )
        cases = [
            ({"consent_written": False}, "CONSENT_VIOLATION:NOT_WRITTEN"),
            ({"consent_trustee_ack": False}, "CONSENT_VIOLATION:MISSING_TRUSTEE_ACK"),
            ({"consent_scoped_test": "WAL"}, "CONSENT_VIOLATION:WRONG_TEST_SCOPE:WAL_FOR_WARF"),
            ({"consent_valid_until_utc": "2027-05-17T11:59:59Z"}, "CONSENT_VIOLATION:EXPIRED"),
            ({"event_of_default": True}, "CONSENT_VIOLATION:EVENT_OF_DEFAULT_ACTIVE"),
        ]
        for mutation, expected_code in cases:
            kwargs = dict(base_valid, **mutation)
            r = exceptions20.evaluate_proposal(_make_proposal(**kwargs), self.rb)
            self.assertEqual(r["decision"], "REJECT")
            self.assertIn(expected_code, r["rejection_codes"])


class TestSaleProceedsExceptions(unittest.TestCase):
    def setUp(self):
        self.rb = exceptions20.load_rulebook()

    def test_13_credit_risk_sale_strict_oc_improvement_and_guardrails(self):
        # Verified credit risk sale with strictly improved OC -> PERMIT
        p_ok = _make_proposal(
            sale_type="credit_risk",
            sale_evidence_verified=True,
            sold_par=5_000_000,
            replacement_par=5_300_000,
            pre_oc_bp=10850,
            post_oc_bp=10920,
            claimed_oc_clause="E20-CR",
        )
        r_ok = exceptions20.evaluate_proposal(p_ok, self.rb)
        self.assertEqual(r_ok["decision"], "PERMIT")
        self.assertIn("E20-CR(OC)", r_ok["clauses_applied"])

        # Flat OC under E20-CR -> REJECT
        p_flat = dict(p_ok, post_oc_bp=10850)
        r_flat = exceptions20.evaluate_proposal(p_flat, self.rb)
        self.assertEqual(r_flat["decision"], "REJECT")
        self.assertIn("OC_VIOLATION:E20-CR_REQUIRES_STRICT_OC_IMPROVEMENT", r_flat["rejection_codes"])

        # Unverified credit risk sale -> REJECT
        p_unver = dict(p_ok, sale_evidence_verified=False)
        r_unver = exceptions20.evaluate_proposal(p_unver, self.rb)
        self.assertEqual(r_unver["decision"], "REJECT")
        self.assertIn("SALE_VIOLATION:E20-CR_UNVERIFIED_EVIDENCE", r_unver["rejection_codes"])

        # Ordinary cash attempting to invoke E20-CR -> REJECT
        p_ord = dict(p_ok, sale_type="ordinary", sold_par=0)
        r_ord = exceptions20.evaluate_proposal(p_ord, self.rb)
        self.assertEqual(r_ord["decision"], "REJECT")
        self.assertIn("SALE_VIOLATION:E20-CR_REQUIRES_CREDIT_RISK_SALE", r_ord["rejection_codes"])

    def test_14_credit_improved_sale_par_maintenance_and_no_oc_waiver(self):
        # Verified credit improved sale maintaining par with passing OC -> PERMIT
        p_ok = _make_proposal(
            sale_type="credit_improved",
            sale_evidence_verified=True,
            sold_par=5_000_000,
            replacement_par=5_000_000,
            pre_oc_bp=11150,
            post_oc_bp=11150,
            claimed_oc_clause="E20-OC",
        )
        r_ok = exceptions20.evaluate_proposal(p_ok, self.rb)
        self.assertEqual(r_ok["decision"], "PERMIT")
        self.assertIn("E20-CI(PAR)", r_ok["clauses_applied"])

        # Par erosion -> REJECT
        p_erode = dict(p_ok, replacement_par=4_999_999)
        r_erode = exceptions20.evaluate_proposal(p_erode, self.rb)
        self.assertEqual(r_erode["decision"], "REJECT")
        self.assertIn("SALE_VIOLATION:E20-CI_PAR_EROSION", r_erode["rejection_codes"])

        # Failing OC under credit improved sale -> REJECT even with E20-OC or E20-CI
        p_fail_oc = dict(p_ok, pre_oc_bp=10850, post_oc_bp=10950, claimed_oc_clause="E20-OC")
        r_fail_oc = exceptions20.evaluate_proposal(p_fail_oc, self.rb)
        self.assertEqual(r_fail_oc["decision"], "REJECT")
        self.assertIn("OC_VIOLATION:E20-CI_CANNOT_WAIVE_OC", r_fail_oc["rejection_codes"])


class TestOracleAndEvidenceReconciliation(unittest.TestCase):
    def test_15_independent_oracle_agrees_on_all_18_proposals(self):
        engine_summary = exceptions20.run_all()
        with (E20_DIR / "proposals.csv").open(encoding="utf-8", newline="") as f:
            raw_rows = list(csv.DictReader(f))

        self.assertEqual(len(engine_summary["results"]), len(raw_rows))
        for eng, raw in zip(engine_summary["results"], raw_rows):
            oracle_dec, _ = oracle20.oracle_eval_row(raw)
            self.assertEqual(
                eng["decision"],
                oracle_dec,
                f"Engine vs Oracle mismatch on {eng['proposal_id']}",
            )
        # Expected exact split: 6 PERMIT, 12 REJECT
        self.assertEqual(engine_summary["permitted_count"], 6)
        self.assertEqual(engine_summary["rejected_count"], 12)

    def test_16_oracle_exhaustive_scope_and_authority_matrices(self):
        scope_matrix = oracle20.verify_scope_matrix()
        self.assertEqual(len(scope_matrix), 18)
        auth_total, auth_permitted = oracle20.verify_authority_matrix()
        self.assertEqual(auth_total, 224)
        self.assertEqual(auth_permitted, 1)
        grids = oracle20.verify_transition_grids()
        self.assertEqual(grids, {"wal": 6, "warf": 6, "oc_cr": 6})

    def test_17_saved_evidence_files_match_engine_and_oracle(self):
        json_path = EVIDENCE_DIR / "exceptions20.json"
        csv_path = EVIDENCE_DIR / "e20-key.csv"
        txt_path = EVIDENCE_DIR / "oracle20.txt"

        self.assertTrue(json_path.exists(), "evidence/exceptions20.json missing")
        self.assertTrue(csv_path.exists(), "evidence/e20-key.csv missing")
        self.assertTrue(txt_path.exists(), "evidence/oracle20.txt missing")

        saved_json = json.loads(json_path.read_text(encoding="utf-8"))
        self.assertEqual(saved_json, exceptions20.run_all())

        saved_oracle = txt_path.read_text(encoding="utf-8")
        self.assertEqual(saved_oracle, oracle20.run_oracle_report())

        with csv_path.open(encoding="utf-8", newline="") as f:
            key_rows = list(csv.DictReader(f))
        self.assertEqual(len(key_rows), 18)
        for kr, eng in zip(key_rows, saved_json["results"]):
            self.assertEqual(kr["proposal_id"], eng["proposal_id"])
            self.assertEqual(kr["decision"], eng["decision"])


if __name__ == "__main__":
    unittest.main()
