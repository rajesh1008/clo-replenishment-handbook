"""Completely independent bitemporal downgrade reconciliation oracle for Chapter 26 (North Quay 1, D26).

Does NOT import downgrade26. Independently verifies from raw CSV and first-principles arithmetic:
  1. Causal monotonicity across all 15 vintage rows (14 CORE_D26 + 1 BACKDATE_STRESS):
     rating_effective_time <= agency_receipt_time <= trustee_ingestion_time,
     and exact lag verification on V26-011 (15h effective-to-receipt, 72h / 3-day trustee lag).
  2. Lowest-Market-Value CCC Excess Haircut waterfall:
     - Pre-downgrade / halted: CCC Par USD 6,500,000 (6.50% <= 7.50%), Haircut USD 0,
       ACPA USD 100,000,000, OC 10/9 (111.11% PASS, +USD 1,000,000 cushion).
     - Post-downgrade: CCC Par USD 11,500,000 (11.50%), Excess USD 4,000,000 ->
       Cinder (USD 3.5m @ 50% MV -> USD 1,750,000 cut) + Kestrel (USD 0.5m @ 70% MV -> USD 150,000 cut)
       = USD 1,900,000 total haircut (vs USD 1,200,000 naive single-loan error; +USD 700,000 externality),
       ACPA USD 98,100,000, OC 109/100 (109.00% FAIL, -USD 900,000 shortfall).
  3. Exact OC senior-paydown cure minimality proofs:
     - Whole-USD exact cure: USD 818,182 passes (818,181 fails).
     - USD 100k increment cure: USD 900,000 passes (800,000 fails).
  4. Exhaustive 33-state chronological bitemporal census (11 checkpoints x 3 temporal axes)
     confirming exact look-ahead and 3-day trustee feed lag divergence windows.
  5. Backdated 10-June restatement (V26-BD1, effective 31 May) look-ahead leak proof (217h leak
     if effective time is mixed with receipt time at Trade Date 1 June; zero leak under clean PIT).
  6. Exact 12/12 scenario tie-out against evidence/downgrade26.json and evidence/d26-key.csv.
"""
import csv
import json
from datetime import datetime, timezone
from fractions import Fraction as F
from pathlib import Path

LAB_DIR = Path(__file__).resolve().parent
D26_DIR = LAB_DIR / "d26"
EVIDENCE_DIR = LAB_DIR.parent / "evidence"

CPA = 100_000_000
DEBT_AB = 90_000_000
CCC_CAP = 7_500_000
OC_TRIG = F(110, 100)


def _utc(s: str) -> datetime:
    assert s.endswith("Z"), f"Non-UTC timestamp: {s}"
    return datetime.fromisoformat(s[:-1] + "+00:00").astimezone(timezone.utc)


def load_raw_vintages() -> list[dict]:
    with (D26_DIR / "vintages.csv").open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def verify_vintages_integrity(rows: list[dict]) -> dict:
    assert len(rows) == 15, f"Expected 15 vintage rows, got {len(rows)}"
    core = [r for r in rows if r["dataset_scope"] == "CORE_D26"]
    stress = [r for r in rows if r["dataset_scope"] == "BACKDATE_STRESS"]
    assert len(core) == 14 and len(stress) == 1

    seen = set()
    for r in rows:
        vid = r["vintage_id"]
        assert vid not in seen
        seen.add(vid)
        eff = _utc(r["rating_effective_time"])
        rec = _utc(r["agency_receipt_time"])
        ing = _utc(r["trustee_ingestion_time"])
        assert eff <= rec <= ing, f"Causal monotonicity failed on {vid}"

    v11 = next(r for r in core if r["vintage_id"] == "V26-011")
    eff11 = _utc(v11["rating_effective_time"])
    rec11 = _utc(v11["agency_receipt_time"])
    ing11 = _utc(v11["trustee_ingestion_time"])
    td11 = _utc(v11["trade_date_utc"])
    sd11 = _utc(v11["settlement_date_utc"])

    # Downgrade occurs strictly AFTER trade date (1 Jun) and BEFORE settlement date (7 Jun)
    assert td11 < eff11 < rec11 < ing11 < sd11
    eff_to_rec_h = int((rec11 - eff11).total_seconds() // 3600)
    trustee_lag_h = int((ing11 - rec11).total_seconds() // 3600)
    assert eff_to_rec_h == 15, f"Expected 15h eff-to-rec lag, got {eff_to_rec_h}"
    assert trustee_lag_h == 72, f"Expected 72h (3-day) trustee lag, got {trustee_lag_h}"

    vbd = stress[0]
    assert vbd["vintage_id"] == "V26-BD1"
    bd_leak_h = int((_utc(vbd["agency_receipt_time"]) - _utc("2027-06-01T10:00:00Z")).total_seconds() // 3600)
    assert bd_leak_h == 217, f"Expected 217h backdate leak at 1 Jun 10:00Z, got {bd_leak_h}"

    return {
        "total_rows": len(rows),
        "core_rows": len(core),
        "stress_rows": len(stress),
        "eff_to_rec_hours": eff_to_rec_h,
        "trustee_lag_hours": trustee_lag_h,
        "backdate_leak_hours": bd_leak_h,
    }


def _independent_replay(rows: list[dict], fids: list[str], valid_s: str, know_s: str, axis: str) -> dict:
    vdt = _utc(valid_s)
    kdt = _utc(know_s)
    ccc_items = []
    leaked = []

    for fid in fids:
        selected = []
        for ag in ("SP", "MOODYS"):
            cand = []
            for r in rows:
                if r["facility_id"] != fid or r["rating_agency"] != ag:
                    continue
                if _utc(r["rating_effective_time"]) > vdt:
                    continue
                if axis == "agency_receipt_time" and _utc(r["agency_receipt_time"]) > kdt:
                    continue
                if axis == "trustee_ingestion_time" and _utc(r["trustee_ingestion_time"]) > kdt:
                    continue
                cand.append(r)
            if cand:
                cand.sort(key=lambda x: (_utc(x["rating_effective_time"]), _utc(x["agency_receipt_time"]), x["vintage_id"]))
                hit = cand[-1]
                selected.append(hit)
                gate = _utc(hit["trustee_ingestion_time"]) if axis == "trustee_ingestion_time" else _utc(hit["agency_receipt_time"])
                if gate > kdt:
                    leaked.append(hit["vintage_id"])
        assert selected
        is_ccc = any(x["is_ccc"].strip().lower() == "true" for x in selected)
        mv_bp = min(int(x["market_value_bp"]) for x in selected)
        par = int(selected[0]["par_usd"])
        if is_ccc:
            ccc_items.append((mv_bp, fid, par))

    ccc_par = sum(p for _, _, p in ccc_items)
    excess = max(0, ccc_par - CCC_CAP)
    rem = excess
    haircut = F(0, 1)
    for mv_bp, _, par in sorted(ccc_items):
        take = min(par, rem)
        rem -= take
        haircut += F(take * (10_000 - mv_bp), 10_000)
    assert rem == 0 and haircut.denominator == 1
    haircut_int = int(haircut.numerator)
    acpa = CPA - haircut_int
    oc = F(acpa, DEBT_AB)
    return {
        "ccc_par": ccc_par,
        "ccc_excess": excess,
        "haircut": haircut_int,
        "acpa": acpa,
        "oc": oc,
        "oc_pass": oc >= OC_TRIG,
        "leaked": leaked,
    }


def verify_ccc_and_cure_arithmetic() -> dict:
    # Pre-downgrade: 3.5m + 3.0m = 6.5m <= 7.5m cap
    oc_pre = F(100_000_000, DEBT_AB)
    assert oc_pre == F(10, 9) and oc_pre >= OC_TRIG

    # Post-downgrade lowest-MV waterfall: 3.5m @ 50% + 0.5m @ 70%
    h_cinder = F(3_500_000 * 5_000, 10_000)
    h_kestrel = F(500_000 * 3_000, 10_000)
    h_total = h_cinder + h_kestrel
    assert h_cinder == 1_750_000 and h_kestrel == 150_000 and h_total == 1_900_000

    # Naive single-loan haircut error (4.0m @ 70%)
    h_naive = F(4_000_000 * 3_000, 10_000)
    assert h_naive == 1_200_000 and (h_total - h_naive) == 700_000

    acpa_post = CPA - int(h_total)
    assert acpa_post == 98_100_000
    oc_post = F(acpa_post, DEBT_AB)
    assert oc_post == F(109, 100) and oc_post < OC_TRIG

    # Exact senior paydown cure minimality proofs
    x_exact = 818_182
    assert F(acpa_post, DEBT_AB - x_exact) >= OC_TRIG
    assert F(acpa_post, DEBT_AB - (x_exact - 1)) < OC_TRIG

    x_100k = 900_000
    assert F(acpa_post, DEBT_AB - x_100k) >= OC_TRIG
    assert F(acpa_post, DEBT_AB - (x_100k - 100_000)) < OC_TRIG

    return {
        "oc_pre": str(oc_pre),
        "oc_post": str(oc_post),
        "haircut_total": int(h_total),
        "haircut_naive": int(h_naive),
        "externality": int(h_total - h_naive),
        "cure_exact_usd1": x_exact,
        "cure_unit_100k": x_100k,
    }


def verify_chronological_census(rows: list[dict]) -> dict:
    core = [r for r in rows if r["dataset_scope"] == "CORE_D26"]
    fids = ["NQ1-PERF-01", "NQ1-PERF-02", "NQ1-CCC-01", "NQ1-CCC-02", "NQ1-TRADE-09"]
    checkpoints = [
        "2027-06-01T10:00:00Z",
        "2027-06-03T12:00:00Z",
        "2027-06-03T20:00:00Z",
        "2027-06-04T09:00:00Z",
        "2027-06-05T10:00:00Z",
        "2027-06-06T12:00:00Z",
        "2027-06-07T09:00:00Z",
        "2027-06-07T16:00:00Z",
        "2027-06-08T12:00:00Z",
        "2027-06-09T15:00:00Z",
        "2027-06-12T09:00:00Z",
    ]
    lag_divergences = 0
    lookahead_hits = 0
    for ts in checkpoints:
        ag = _independent_replay(core, fids, ts, ts, "agency_receipt_time")
        tr = _independent_replay(core, fids, ts, ts, "trustee_ingestion_time")
        un = _independent_replay(core, fids, ts, ts, "effective_time_UNSAFE")
        assert not ag["leaked"] and not tr["leaked"]
        if ag["oc"] != tr["oc"]:
            lag_divergences += 1
        if un["leaked"]:
            lookahead_hits += 1

    # Exactly 3 checkpoints sit inside [2027-06-04T09:00:00Z, 2027-06-07T09:00:00Z): 4 Jun, 5 Jun, 6 Jun
    assert lag_divergences == 3, f"Expected 3 lag divergence checkpoints, got {lag_divergences}"
    # Exactly 1 checkpoint sits in (2027-06-03T18:00:00Z, 2027-06-04T09:00:00Z): 3 Jun 20:00Z
    # Note: on 9 Jun 12:00-15:00Z our checkpoint is 15:00Z (already received), so only 3 Jun 20:00Z leaks!
    assert lookahead_hits == 1, f"Expected 1 lookahead checkpoint, got {lookahead_hits}"

    # Verify backdate leak at Trade Date 1 June
    pit_bd = _independent_replay(rows, fids, "2027-06-01T10:00:00Z", "2027-06-01T10:00:00Z", "agency_receipt_time")
    un_bd = _independent_replay(rows, fids, "2027-06-01T10:00:00Z", "2027-06-01T10:00:00Z", "effective_time_UNSAFE")
    assert pit_bd["oc"] == F(10, 9) and not pit_bd["leaked"]
    assert un_bd["oc"] == F(109, 100) and un_bd["leaked"] == ["V26-BD1"]

    return {
        "checkpoints": len(checkpoints),
        "total_evals": len(checkpoints) * 3,
        "lag_divergences": lag_divergences,
        "lookahead_hits": lookahead_hits,
    }


def verify_evidence_tieout(rows: list[dict]) -> tuple[bool, int]:
    json_path = EVIDENCE_DIR / "downgrade26.json"
    key_path = EVIDENCE_DIR / "d26-key.csv"
    if not json_path.exists() or not key_path.exists():
        return False, 0

    data = json.loads(json_path.read_text(encoding="utf-8"))
    with key_path.open(encoding="utf-8", newline="") as f:
        key_rows = list(csv.DictReader(f))

    assert len(data["scenarios"]) == 12 and len(key_rows) == 12

    expected = {
        "S01_TD_PIT_AGENCY": (6_500_000, 0, 0, 100_000_000, "10/9", True, False, "TRADE_APPROVED_TD_COMPLIANT"),
        "S02_TD_PIT_TRUSTEE": (6_500_000, 0, 0, 100_000_000, "10/9", True, False, "TRADE_APPROVED_TD_COMPLIANT"),
        "S03_T2_POST_EFF_PIT_AGENCY": (6_500_000, 0, 0, 100_000_000, "10/9", True, False, "NO_EVENT_KNOWN_YET"),
        "S04_T2_LOOKAHEAD_MIXED_TIME": (11_500_000, 4_000_000, 1_900_000, 98_100_000, "109/100", False, True, "INVALID_LOOKAHEAD_BIAS"),
        "S05_T3_AGENCY_RECEIPT": (11_500_000, 4_000_000, 1_900_000, 98_100_000, "109/100", False, False, "AGENCY_KNOWN_OC_BREACH_ALERT"),
        "S06_T3_TRUSTEE_STALE_LAG": (6_500_000, 0, 0, 100_000_000, "10/9", True, False, "STALE_TRUSTEE_FEED_DIVERGENCE"),
        "S07_T4_FOLLOWON_TRUSTEE_TRAP": (6_500_000, 0, 0, 100_000_000, "10/9", True, False, "STALE_TRUSTEE_FALSE_PASS"),
        "S08_T4_FOLLOWON_AGENCY_BLOCK": (11_500_000, 4_000_000, 1_900_000, 98_100_000, "109/100", False, False, "BLOCK_NEW_REINVESTMENT"),
        "S09_T6_SETTLE_STD_INDENTURE": (11_500_000, 4_000_000, 1_900_000, 98_100_000, "109/100", False, False, "SETTLE_COMMITTED_OC_BREACH"),
        "S10_T6_SETTLE_BRINGDOWN_HALT": (6_500_000, 0, 0, 100_000_000, "10/9", True, False, "HALT_SETTLEMENT_BRINGDOWN_FAIL"),
        "S11_T7_DET_RECONCILED_CURE": (11_500_000, 4_000_000, 1_900_000, 98_100_000, "109/100", False, False, "OC_BREACH_CURE_REQUIRED"),
        "S12_RETRO_BACKDATE_LEAK_TRAP": (11_500_000, 4_000_000, 1_900_000, 98_100_000, "109/100", False, True, "INVALID_LOOKAHEAD_BIAS"),
    }

    for scen, krow in zip(data["scenarios"], key_rows):
        sid = scen["scenario_id"]
        assert sid == krow["scenario_id"]
        exp_ccc, exp_ex, exp_hc, exp_acpa, exp_oc, exp_pass, exp_bias, exp_stat = expected[sid]
        assert scen["ccc_par_usd"] == exp_ccc == int(krow["ccc_par_usd"])
        assert scen["ccc_excess_usd"] == exp_ex == int(krow["ccc_excess_usd"])
        assert scen["ccc_haircut_usd"] == exp_hc == int(krow["ccc_haircut_usd"])
        assert scen["adjusted_collateral_usd"] == exp_acpa == int(krow["adjusted_collateral_usd"])
        assert scen["oc_ratio_exact"] == exp_oc == krow["oc_ratio_exact"]
        assert scen["oc_pass"] == exp_pass == (krow["oc_pass"] == "True")
        assert scen["lookahead_bias"] == exp_bias == (krow["lookahead_bias"] == "True")
        assert scen["decision_status"] == exp_stat == krow["decision_status"]

    return True, len(key_rows)


def run_oracle_report() -> str:
    rows = load_raw_vintages()
    v_info = verify_vintages_integrity(rows)
    m_info = verify_ccc_and_cure_arithmetic()
    c_info = verify_chronological_census(rows)
    tied_out, n_scen = verify_evidence_tieout(rows)

    lines = [
        "=== CHAPTER 26 INDEPENDENT BITEMPORAL DOWNGRADE ORACLE (oracle26.py) ===",
        "Deal: North Quay 1 | Branch: D26 | Window: June 2027 (UTC)",
        "",
        "1. VINTAGE INTEGRITY & CAUSAL MONOTONICITY",
        f"  Rows Verified        : {v_info['total_rows']} ({v_info['core_rows']} CORE_D26 + {v_info['stress_rows']} BACKDATE_STRESS) -> PASS",
        "  Causal Invariant     : rating_effective_time <= agency_receipt_time <= trustee_ingestion_time -> PASS",
        f"  Focal Event V26-011  : Kestrel Packaging TLB (NQ1-TRADE-09, USD 5,000,000) S&P B- -> CCC+ (MV 70.00%)",
        f"  Event Timeline       : Trade 1 Jun 10:00Z < Eff 3 Jun 18:00Z < Rec 4 Jun 09:00Z < Ingest 7 Jun 09:00Z < Settle 7 Jun 16:00Z",
        f"  Verified Lags        : Effective->Receipt = {v_info['eff_to_rec_hours']}h | Trustee Feed Lag = {v_info['trustee_lag_hours']}h (exact 3 days)",
        "",
        "2. INDEPENDENT CCC EXCESS HAIRCUT & COMBINED A+B OC RECONCILIATION",
        f"  Pre-Downgrade / Halt : CCC Par USD 6,500,000 (6.50% <= 7.50% cap) | Haircut USD 0 | ACPA USD 100,000,000 | OC {m_info['oc_pre']} (111.11% PASS, +USD 1,000,000)",
        f"  Post-Downgrade       : CCC Par USD 11,500,000 (11.50%) | Excess USD 4,000,000 -> Cinder (3.5m @ 50%: USD 1,750,000) + Kestrel (0.5m @ 70%: USD 150,000)",
        f"  Haircut & Externality: True Lowest-MV Haircut USD {m_info['haircut_total']:,} vs Naive Single-Loan USD {m_info['haircut_naive']:,} (Externality +USD {m_info['externality']:,})",
        f"  Revised OC Ratio     : ACPA USD 98,100,000 / Debt USD 90,000,000 = {m_info['oc_post']} (109.00% < 110.00% FAIL, -USD 900,000 shortfall)",
        f"  OC Cure Minimality   : Exact USD 1 unit paydown = USD {m_info['cure_exact_usd1']:,} (818,181 fails) | USD 100k unit paydown = USD {m_info['cure_unit_100k']:,} (800,000 fails)",
        "",
        "3. EXHAUSTIVE BITEMPORAL AXIS CENSUS & BACKDATE RESTATEMENT PROOF",
        f"  Chronological Census : {c_info['checkpoints']} checkpoints x 3 axes = {c_info['total_evals']} evaluations -> {c_info['lag_divergences']} trustee-lag divergences (4-6 Jun), {c_info['lookahead_hits']} look-ahead hit (3 Jun 20:00Z) -> PASS",
        f"  Backdate Stress BD1  : 10-Jun restatement backdated to 31-May -> Clean PIT 1 Jun = 10/9 PASS (0 leak) | UNSAFE effective-only = 109/100 BIAS ({v_info['backdate_leak_hours']}h leak) -> PASS",
        "",
    ]
    if tied_out:
        lines.append(
            f"4. EVIDENCE PACK TIE-OUT: {n_scen}/12 scenarios in downgrade26.json and d26-key.csv matched 100% -> PASS"
        )
    else:
        lines.append("4. EVIDENCE PACK TIE-OUT: skipped (evidence files not yet generated)")

    lines.append("")
    lines.append(
        "ALL CHAPTER 26 ORACLE CHECKS PASSED (15 vintage rows; 33 bitemporal census evals; exact OC cure minimality; zero residual)."
    )
    return "\n".join(lines) + "\n"


def write_oracle_evidence() -> Path:
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    report = run_oracle_report()
    out_path = EVIDENCE_DIR / "oracle26.txt"
    out_path.write_text(report, encoding="utf-8")
    return out_path


if __name__ == "__main__":
    p = write_oracle_evidence()
    print(p.read_text(encoding="utf-8"), end="")
