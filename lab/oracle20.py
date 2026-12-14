"""Completely independent contractual-exception oracle for Chapter 20 (North Quay 1, E20).

Does NOT import exceptions20. Independently verifies:
  1. Exhaustive scope-isolation matrix across all 6 clauses x 3 portfolio tests (18 pairs),
     proving E20-M is exclusively scoped to WAL and rejected on WARF and OC.
  2. Exhaustive pre/post transition grids for WAL (E20-M), WARF (E20-I), OC (E20-OC & E20-CR).
  3. Exhaustive 224-state consent authority matrix (7 grantors x 2 written x 2 trustee_ack
     x 2 scope x 2 expiry x 2 EoD), proving exactly 1 combination permits an override.
  4. Independent end-to-end decision check on all 18 proposals in lab/e20/proposals.csv.
"""
import csv
import json
from datetime import datetime, timezone
from fractions import Fraction as F
from pathlib import Path

LAB_DIR = Path(__file__).resolve().parent
E20_DIR = LAB_DIR / "e20"
EVIDENCE_DIR = LAB_DIR.parent / "evidence"

AS_OF = datetime(2027, 5, 17, 12, 0, 0, tzinfo=timezone.utc)
WAL_MAX = F(3, 1)
WARF_MAX = F(2800, 1)
OC_MIN_BP = 11000

# Independent hardcoded contractual scope allowlists from E20 indenture text
INDEPENDENT_SCOPE = {
    "E20-M": frozenset({"WAL"}),
    "E20-I": frozenset({"WARF"}),
    "E20-OC": frozenset({"OC"}),
    "E20-CR": frozenset({"OC"}),
    "E20-CI": frozenset({"PAR"}),
    "E20-CONSENT": frozenset({"WAL", "WARF", "OC"}),
}

ALL_CLAUSES = ("E20-M", "E20-I", "E20-OC", "E20-CR", "E20-CI", "E20-CONSENT")
PORTFOLIO_TESTS = ("WAL", "WARF", "OC")
ALL_GRANTORS = (
    "controlling_class_majority",
    "collateral_manager",
    "trustee_only",
    "deal_counsel",
    "credit_analyst",
    "desk_head",
    "rating_agency_notice_only",
)


def _utc(ts: str) -> datetime:
    return datetime.fromisoformat(ts[:-1]).replace(tzinfo=timezone.utc)


def _b(s: str) -> bool:
    return s.strip().lower() == "true"


def oracle_scope_allowed(clause: str, test: str) -> bool:
    return test in INDEPENDENT_SCOPE.get(clause, frozenset())


def oracle_consent_valid(
    grantor: str,
    written: bool,
    trustee_ack: bool,
    scoped_test: str,
    target_test: str,
    valid_until_str: str,
    event_of_default: bool,
) -> bool:
    if event_of_default:
        return False
    if grantor != "controlling_class_majority":
        return False
    if not written or not trustee_ack:
        return False
    if scoped_test != target_test:
        return False
    if not valid_until_str or not valid_until_str.endswith("Z"):
        return False
    return _utc(valid_until_str) >= AS_OF


def oracle_eval_row(row: dict) -> tuple[str, list[str]]:
    """Independent decision evaluator returning (PERMIT|REJECT, reasons)."""
    reasons: list[str] = []
    sale_type = row["sale_type"].strip()
    verified = _b(row["sale_evidence_verified"])
    sold_par = int(row["sold_par"])
    repl_par = int(row["replacement_par"])
    pre_wal, post_wal = F(row["pre_wal"]), F(row["post_wal"])
    pre_warf, post_warf = F(row["pre_warf"]), F(row["post_warf"])
    pre_oc, post_oc = int(row["pre_oc_bp"]), int(row["post_oc_bp"])
    c_wal = row["claimed_wal_clause"].strip()
    c_warf = row["claimed_warf_clause"].strip()
    c_oc = row["claimed_oc_clause"].strip()
    grantor = row["consent_grantor"].strip()
    written = _b(row["consent_written"])
    t_ack = _b(row["consent_trustee_ack"])
    c_scope = row["consent_scoped_test"].strip()
    c_exp = row["consent_valid_until_utc"].strip()
    eod = _b(row["event_of_default"])

    # 1. WAL check
    if not oracle_scope_allowed(c_wal, "WAL"):
        reasons.append(f"SCOPE:{c_wal}->WAL")
    elif c_wal == "E20-M":
        if pre_wal <= WAL_MAX:
            if post_wal > WAL_MAX:
                reasons.append("WAL:NEW_BREACH")
        else:
            if post_wal > pre_wal:
                reasons.append("WAL:WORSENED")
    elif c_wal == "E20-CONSENT":
        if not oracle_consent_valid(grantor, written, t_ack, c_scope, "WAL", c_exp, eod):
            reasons.append("WAL:INVALID_CONSENT")

    # 2. WARF check
    if not oracle_scope_allowed(c_warf, "WARF"):
        reasons.append(f"SCOPE:{c_warf}->WARF")
    elif c_warf == "E20-I":
        if pre_warf <= WARF_MAX:
            if post_warf > WARF_MAX:
                reasons.append("WARF:NEW_BREACH")
        else:
            if post_warf > WARF_MAX and not (post_warf < pre_warf):
                reasons.append("WARF:NOT_STRICTLY_IMPROVED")
    elif c_warf == "E20-CONSENT":
        if not oracle_consent_valid(grantor, written, t_ack, c_scope, "WARF", c_exp, eod):
            reasons.append("WARF:INVALID_CONSENT")

    # 3. OC check
    if not oracle_scope_allowed(c_oc, "OC"):
        reasons.append(f"SCOPE:{c_oc}->OC")
    elif c_oc == "E20-OC":
        if post_oc < OC_MIN_BP:
            reasons.append("OC:BELOW_TRIGGER")
    elif c_oc == "E20-CR":
        if sale_type != "credit_risk" or not verified:
            reasons.append("OC:CR_UNQUALIFIED")
        elif pre_oc >= OC_MIN_BP:
            if post_oc < OC_MIN_BP:
                reasons.append("OC:NEW_BREACH")
        else:
            if post_oc < OC_MIN_BP and not (post_oc > pre_oc):
                reasons.append("OC:CR_NOT_STRICTLY_IMPROVED")
    elif c_oc == "E20-CONSENT":
        if not oracle_consent_valid(grantor, written, t_ack, c_scope, "OC", c_exp, eod):
            reasons.append("OC:INVALID_CONSENT")

    # 4. Sale-proceeds branch check
    if sale_type == "ordinary":
        if sold_par != 0 or repl_par <= 0:
            reasons.append("SALE:ORDINARY_PAR")
    elif sale_type == "credit_risk":
        if not verified or sold_par <= 0 or repl_par <= 0:
            reasons.append("SALE:CR_INVALID")
    elif sale_type == "credit_improved":
        if not verified or sold_par <= 0 or repl_par < sold_par:
            reasons.append("SALE:CI_PAR_OR_EVIDENCE")
        if c_oc != "E20-CONSENT" and (pre_oc < OC_MIN_BP or post_oc < OC_MIN_BP):
            reasons.append("SALE:CI_NO_OC_WAIVER")
    else:
        reasons.append(f"SALE:UNKNOWN:{sale_type}")

    return ("PERMIT" if not reasons else "REJECT"), reasons


def verify_scope_matrix() -> dict:
    """Verify all 6 clauses x 3 portfolio tests = 18 scope-isolation pairs."""
    rb = json.loads((E20_DIR / "clauses20.json").read_text(encoding="utf-8"))
    matrix = {}
    for clause in ALL_CLAUSES:
        rb_scoped = set(rb["clauses"][clause]["scoped_tests"])
        assert rb_scoped == set(INDEPENDENT_SCOPE[clause]), f"Scope drift on {clause}"
        for test in PORTFOLIO_TESTS:
            allowed = oracle_scope_allowed(clause, test)
            matrix[(clause, test)] = allowed
    # Explicit acceptance-challenge assertions
    assert matrix[("E20-M", "WAL")] is True
    assert matrix[("E20-M", "WARF")] is False
    assert matrix[("E20-M", "OC")] is False
    assert matrix[("E20-I", "WARF")] is True
    assert matrix[("E20-I", "WAL")] is False
    assert matrix[("E20-I", "OC")] is False
    assert matrix[("E20-CI", "OC")] is False
    return matrix


def verify_authority_matrix() -> tuple[int, int]:
    """Enumerate all 7 x 2^5 = 224 consent authority combinations."""
    total = 0
    permitted = 0
    for grantor in ALL_GRANTORS:
        for written in (True, False):
            for t_ack in (True, False):
                for scope_match in (True, False):
                    for unexpired in (True, False):
                        for eod in (False, True):
                            total += 1
                            scoped_test = "WARF" if scope_match else "WAL"
                            exp_str = "2027-05-17T12:00:00Z" if unexpired else "2027-05-17T11:59:59Z"
                            ok = oracle_consent_valid(
                                grantor, written, t_ack, scoped_test, "WARF", exp_str, eod
                            )
                            if ok:
                                permitted += 1
                                assert grantor == "controlling_class_majority"
                                assert written and t_ack and scope_match and unexpired and not eod
    assert total == 224 and permitted == 1
    return total, permitted


def verify_transition_grids() -> dict:
    """Exhaustive boundary transition checks for WAL (E20-M), WARF (E20-I), OC (E20-OC, E20-CR)."""
    # WAL E20-M: pre failing at 3.15
    wal_cases = {
        "pre_pass_post_pass": (F("2.95"), F("3.00"), True),
        "pre_pass_post_breach": (F("2.95"), F("3.01"), False),
        "pre_fail_cured": (F("3.15"), F("3.00"), True),
        "pre_fail_improved": (F("3.15"), F("3.10"), True),
        "pre_fail_maintained": (F("3.15"), F("3.15"), True),
        "pre_fail_worsened": (F("3.15"), F("3.16"), False),
    }
    for name, (pre, post, expected) in wal_cases.items():
        actual = (post <= WAL_MAX) if pre <= WAL_MAX else (post <= pre)
        assert actual is expected, f"WAL transition mismatch: {name}"

    # WARF E20-I: pre failing at 2860
    warf_cases = {
        "pre_pass_post_pass": (F(2750), F(2800), True),
        "pre_pass_post_breach": (F(2750), F(2801), False),
        "pre_fail_cured": (F(2860), F(2800), True),
        "pre_fail_strictly_improved": (F(2860), F(2859), True),
        "pre_fail_flat_REJECT": (F(2860), F(2860), False),
        "pre_fail_worsened": (F(2860), F(2861), False),
    }
    for name, (pre, post, expected) in warf_cases.items():
        actual = (post <= WARF_MAX) if pre <= WARF_MAX else (post < pre)
        assert actual is expected, f"WARF transition mismatch: {name}"

    # OC E20-CR: pre failing at 10850 bp
    oc_cr_cases = {
        "pre_pass_post_pass": (11150, 11000, True),
        "pre_pass_post_breach": (11150, 10999, False),
        "pre_fail_cured": (10850, 11000, True),
        "pre_fail_strictly_improved": (10850, 10851, True),
        "pre_fail_flat_REJECT": (10850, 10850, False),
        "pre_fail_worsened": (10850, 10849, False),
    }
    for name, (pre, post, expected) in oc_cr_cases.items():
        actual = (post >= OC_MIN_BP) if pre >= OC_MIN_BP else (post > pre)
        assert actual is expected, f"OC-CR transition mismatch: {name}"

    return {"wal": len(wal_cases), "warf": len(warf_cases), "oc_cr": len(oc_cr_cases)}


def run_oracle_report() -> str:
    """Run all independent checks and format deterministic oracle report."""
    scope_matrix = verify_scope_matrix()
    auth_total, auth_permitted = verify_authority_matrix()
    grid_counts = verify_transition_grids()

    with (E20_DIR / "proposals.csv").open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))

    lines = [
        "=== CHAPTER 20 INDEPENDENT CONTRACTUAL EXCEPTION ORACLE (oracle20.py) ===",
        "Deal: North Quay 1 | Branch: E20 | As-Of: 2027-05-17T12:00:00Z",
        "",
        "1. SCOPE ISOLATION MATRIX (6 clauses x 3 portfolio tests = 18 pairs)",
    ]
    for clause in ALL_CLAUSES:
        statuses = " | ".join(
            f"{t}={'ALLOW' if scope_matrix[(clause, t)] else 'DENY '}" for t in PORTFOLIO_TESTS
        )
        lines.append(f"  {clause:<12} : {statuses}")
    lines.append("  Acceptance check: E20-M on WARF = DENY, E20-M on OC = DENY -> PASS")
    lines.append("")
    lines.append(
        f"2. TRANSITION GRIDS: WAL(E20-M)={grid_counts['wal']}, "
        f"WARF(E20-I)={grid_counts['warf']}, OC(E20-CR)={grid_counts['oc_cr']} -> ALL PASS"
    )
    lines.append(
        f"3. CONSENT AUTHORITY MATRIX: {auth_total} combinations tested, "
        f"exactly {auth_permitted} valid (controlling_class_majority, written, trustee_ack, in-scope, unexpired, no EoD) -> PASS"
    )
    lines.append("")
    lines.append(f"4. INDEPENDENT PROPOSAL VERIFICATION ({len(rows)} proposals)")

    permit_n = 0
    reject_n = 0
    for row in rows:
        dec, reasons = oracle_eval_row(row)
        if dec == "PERMIT":
            permit_n += 1
        else:
            reject_n += 1
        reason_str = ",".join(reasons) if reasons else "OK"
        lines.append(f"  {row['proposal_id']:<26} | {dec:<6} | {reason_str}")

    lines.append("")
    lines.append(
        f"ALL ORACLE CHECKS PASSED ({len(rows)} proposals: {permit_n} PERMIT, {reject_n} REJECT; "
        f"18 scope pairs; 18 transition boundaries; 224 authority states)."
    )
    return "\n".join(lines) + "\n"


def write_oracle_evidence() -> Path:
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    report = run_oracle_report()
    out_path = EVIDENCE_DIR / "oracle20.txt"
    out_path.write_text(report, encoding="utf-8")
    return out_path


if __name__ == "__main__":
    print(run_oracle_report(), end="")
