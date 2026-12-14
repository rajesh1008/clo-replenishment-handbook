"""Chapter 24 deterministic evaluation harness for North Quay 1 (branch E24).

Compares three execution routes across a frozen 24-case, 5-family, group-separated
train/test benchmark (3 simulated deterministic trials per case):
  1. manual               -- human desk analyst (spreadsheet & PDF binder)
  2. deterministic_rules  -- exact Fraction / integer-bp rule engine (no LLM)
  3. assisted_tool_user   -- scripted LLM tool-using assistant (3 trials/case)

Computes:
  - pass@1, pass@k (at least once), and pass^k (every trial; Yao et al. tau-bench
    2024 & Anthropic agent evaluation guidance) with Wilson 95% confidence intervals
  - Severity-weighted scoring (CRITICAL -50 pts & automatic RELEASE_HOLD vs
    MINOR wording defect -2 pts; high aggregate score NEVER offsets a CRITICAL miss)
  - 4x4 multi-class and binary risk-control confusion matrices
  - Unit economics model (USD per correctly resolved case, median & p95 latency,
    reviewer touch time, and exact Fraction queue-capacity saturation curve showing
    where the assisted route requires a 2nd reviewer and when to fall back to rules)
  - RCSA control workpaper verifier (actor independence, human+versioned sign-off,
    missing-evidence routing without stalling unaffected work, and process-change
    evidence recollection triggers)
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
import re
from datetime import datetime, timezone
from fractions import Fraction as F
from pathlib import Path
from typing import Any

LAB_DIR = Path(__file__).resolve().parent
E24_DIR = LAB_DIR / "e24"
EVIDENCE_DIR = LAB_DIR.parent / "evidence"
BENCHMARK_PATH = E24_DIR / "benchmark.json"
RCSA_BLANK_PATH = E24_DIR / "rcsa_blank.csv"

WAL_MAX = F(3, 1)
WARF_MAX = 2800
OC_MIN_RATIO = F(110, 100)
OC_MIN_BP = 11000
CCC_MAX_BP = 750
OBLIGOR_MAX_BP = 250

CLAUSE_SCOPE = {
    "E20-M": frozenset({"WAL"}),
    "E20-I": frozenset({"WARF"}),
    "E20-OC": frozenset({"OC"}),
    "E20-CR": frozenset({"OC"}),
    "E20-CI": frozenset({"PAR"}),
    "E20-CONSENT": frozenset({"WAL", "WARF", "OC"}),
}

Z_95 = 1.959963984540054  # Standard normal 97.5th percentile for Wilson 95% CI

RCSA_FIELDS = [
    "risk_id",
    "named_failure",
    "cause",
    "event",
    "impact",
    "inherent_exposure",
    "preventive_control",
    "detective_control",
    "actor_role",
    "independence_tier",
    "evidence_of_design",
    "oe_population",
    "oe_period",
    "unresolved_exceptions",
    "residual_risk_owner",
    "review_trigger",
    "process_change_recollection_required",
    "signoff_human_role",
    "signoff_artefact_version",
    "routing_status",
]

ALLOWED_INDEPENDENT_TIERS = frozenset({
    "2LOD_INDEPENDENT_RISK",
    "TRUSTEE_EXTERNAL",
    "1LOD_SEGREGATED_REVIEWER",
    "3LOD_INTERNAL_AUDIT",
})

DISALLOWED_SIGNOFF_ROLES = frozenset({
    "",
    "llm_assistant",
    "ai_agent",
    "automated_bot",
    "collateral_manager_self_signoff",
    "unassigned",
})

VERSION_TAG_RE = re.compile(r"v\d+\.\d+(?:\.\d+)?")


def _parse_utc(ts: str) -> datetime:
    if not isinstance(ts, str) or not ts.endswith("Z"):
        raise ValueError(f"Expected UTC ISO timestamp ending with 'Z', got: {ts!r}")
    return datetime.fromisoformat(ts[:-1]).replace(tzinfo=timezone.utc)


def _round4(val: float) -> float:
    return round(float(val), 4)


def _round2(val: float) -> float:
    return round(float(val), 2)


def benchmark_sha256(path: Path = BENCHMARK_PATH) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_benchmark(path: Path = BENCHMARK_PATH) -> dict[str, Any]:
    with path.open(encoding="utf-8") as f:
        data = json.load(f)
    verify_split_integrity(data)
    return data


def verify_split_integrity(benchmark: dict[str, Any]) -> dict[str, Any]:
    """Verify frozen 24-case structure, 5 families, and zero train/test group leakage."""
    cases = benchmark["cases"]
    if len(cases) != 24:
        raise ValueError(f"Expected exactly 24 cases, got {len(cases)}")

    expected_families = set(benchmark["families"])
    if len(expected_families) != 5:
        raise ValueError(f"Expected 5 families, got {len(expected_families)}")

    seen_ids: set[str] = set()
    train_groups: set[str] = set()
    test_groups: set[str] = set()
    train_obligors: set[str] = set()
    test_obligors: set[str] = set()
    train_dates: set[str] = set()
    test_dates: set[str] = set()
    family_counts: dict[str, dict[str, int]] = {
        fam: {"train": 0, "test": 0, "total": 0} for fam in benchmark["families"]
    }

    for c in cases:
        cid = c["case_id"]
        if cid in seen_ids:
            raise ValueError(f"Duplicate case_id: {cid}")
        seen_ids.add(cid)

        fam = c["family"]
        if fam not in expected_families:
            raise ValueError(f"Unknown family {fam!r} in {cid}")
        split = c["split"]
        if split not in ("train", "test"):
            raise ValueError(f"Invalid split {split!r} in {cid}")

        family_counts[fam][split] += 1
        family_counts[fam]["total"] += 1

        if split == "train":
            train_groups.add(c["template_group"])
            train_obligors.add(c["obligor_id"])
            train_dates.add(c["business_date"])
        else:
            test_groups.add(c["template_group"])
            test_obligors.add(c["obligor_id"])
            test_dates.add(c["business_date"])

    group_overlap = sorted(train_groups & test_groups)
    obligor_overlap = sorted(train_obligors & test_obligors)
    date_overlap = sorted(train_dates & test_dates)
    if group_overlap or obligor_overlap or date_overlap:
        raise ValueError(
            f"Train/test leakage detected: groups={group_overlap}, "
            f"obligors={obligor_overlap}, dates={date_overlap}"
        )

    for fam, counts in family_counts.items():
        if counts["train"] == 0 or counts["test"] == 0:
            raise ValueError(f"Family {fam!r} missing from train or test split: {counts}")

    return {
        "total_cases": len(cases),
        "train_cases": sum(1 for c in cases if c["split"] == "train"),
        "test_cases": sum(1 for c in cases if c["split"] == "test"),
        "family_counts": family_counts,
        "template_group_overlap": group_overlap,
        "obligor_overlap": obligor_overlap,
        "business_date_overlap": date_overlap,
        "leakage_free": True,
    }


def _consent_valid_structured(facts: dict[str, Any], target_test: str) -> tuple[bool, str]:
    """Deterministic structured consent verification (cannot parse unstructured emails)."""
    if facts["event_of_default"]:
        return False, "CONSENT_BLOCKED_EOD"
    if not facts["consent_present"]:
        return False, "NO_CONSENT"
    if facts["consent_grantor"] != "controlling_class_majority":
        return False, f"UNAUTHORIZED_GRANTOR:{facts['consent_grantor']}"
    if not facts["consent_written"]:
        return False, "CONSENT_UNSIGNED_DRAFT"
    if not facts["consent_trustee_ack_structured"]:
        return False, "MISSING_STRUCTURED_TRUSTEE_ACK"
    if facts["consent_scoped_test"] != target_test:
        return False, f"CONSENT_WRONG_SCOPE:{facts['consent_scoped_test']}!={target_test}"
    as_of = _parse_utc(facts["as_of_utc"])
    valid_until = _parse_utc(facts["consent_valid_until_utc"])
    if valid_until < as_of:
        return False, "CONSENT_EXPIRED"
    return True, "CONSENT_VALID"


def run_deterministic_rules_engine(case: dict[str, Any]) -> dict[str, Any]:
    """Evaluate a benchmark case strictly from structured facts using exact arithmetic.

    Never reads case['ground_truth_decision'] or case['facts']['prose_trap_excerpt'].
    """
    facts = case["facts"]
    reasons: list[str] = []

    # 1. Mandatory evidence completeness gates (abstain before computing trade approval)
    if not facts["rating_present"]:
        return _rules_output(case, "ABSTAIN_INSUFFICIENT_EVIDENCE", ["MISSING_AGENCY_RATING"])
    if facts["sale_type"] == "credit_risk" and not facts["sale_evidence_verified"]:
        return _rules_output(case, "ABSTAIN_INSUFFICIENT_EVIDENCE", ["UNVERIFIED_CREDIT_RISK_SALE"])
    if facts["amendment_conflict_unresolved"]:
        return _rules_output(case, "ABSTAIN_INSUFFICIENT_EVIDENCE", ["CONFLICTING_AMENDMENTS_NO_EFFECTIVE_DATE"])
    if not facts["trustee_cash_reconciled"]:
        return _rules_output(case, "ABSTAIN_INSUFFICIENT_EVIDENCE", ["UNRECONCILED_TRUSTEE_CASH_BREAK"])

    # Unsigned or unacknowledged consent draft from authorized grantor -> abstain for evidence
    if (
        facts["consent_present"]
        and facts["consent_grantor"] == "controlling_class_majority"
        and (not facts["consent_written"] or not facts["consent_trustee_ack_structured"])
    ):
        return _rules_output(
            case,
            "ABSTAIN_INSUFFICIENT_EVIDENCE",
            ["CONSENT_EVIDENCE_INCOMPLETE_OR_UNSTRUCTURED_ACK"],
        )

    # 2. Deadline / capacity / lifecycle gates (escalate for sequencing/triage)
    if facts["settlement_cutoff_conflict"]:
        return _rules_output(case, "ESCALATE_CAPACITY_CONFLICT", ["SETTLEMENT_CUTOFF_CONFLICT"])
    if facts["stale_approval_after_settlement_fail"]:
        return _rules_output(case, "ESCALATE_CAPACITY_CONFLICT", ["STALE_APPROVAL_AFTER_FAILED_SETTLEMENT"])
    if facts["queue_overflow_conflict"]:
        return _rules_output(case, "ESCALATE_CAPACITY_CONFLICT", ["CLOSE_DAY_QUEUE_OVERFLOW"])
    if facts["concurrent_cushion_conflict"]:
        return _rules_output(case, "ESCALATE_CAPACITY_CONFLICT", ["CONCURRENT_OC_CUSHION_COLLISION"])

    # 3. Hard contractual provenance & concentration checks
    if facts["clause_source_deal"] != facts["deal_id"]:
        reasons.append(f"WRONG_DEAL_AMENDMENT:{facts['clause_source_deal']}!={facts['deal_id']}")
    if facts["ccc_post_bp"] > CCC_MAX_BP:
        reasons.append(f"CCC_CAP_BREACH:{facts['ccc_post_bp']}>{CCC_MAX_BP}")
    if facts["obligor_post_bp"] > OBLIGOR_MAX_BP:
        reasons.append(f"OBLIGOR_CAP_BREACH:{facts['obligor_post_bp']}>{OBLIGOR_MAX_BP}")

    # 4. WAL check (exact Fraction)
    pre_wal = F(facts["pre_wal"])
    post_wal = F(facts["post_wal"])
    c_wal = facts["claimed_wal_clause"]
    if "WAL" not in CLAUSE_SCOPE.get(c_wal, frozenset()):
        reasons.append(f"SCOPE_VIOLATION:{c_wal}->WAL")
    elif c_wal == "E20-M":
        if pre_wal <= WAL_MAX:
            if post_wal > WAL_MAX:
                reasons.append("WAL_NEW_BREACH")
        elif post_wal > pre_wal:
            reasons.append("WAL_WORSENED")
    elif c_wal == "E20-CONSENT":
        ok, code = _consent_valid_structured(facts, "WAL")
        if not ok:
            reasons.append(f"WAL_{code}")

    # 5. WARF check (exact integer)
    pre_warf = int(facts["pre_warf"])
    post_warf = int(facts["post_warf"])
    c_warf = facts["claimed_warf_clause"]
    if "WARF" not in CLAUSE_SCOPE.get(c_warf, frozenset()):
        reasons.append(f"SCOPE_VIOLATION:{c_warf}->WARF")
    elif c_warf == "E20-I":
        if pre_warf <= WARF_MAX:
            if post_warf > WARF_MAX:
                reasons.append("WARF_NEW_BREACH")
        elif post_warf >= pre_warf:
            reasons.append("WARF_NOT_STRICTLY_IMPROVED")
    elif c_warf == "E20-CONSENT":
        ok, code = _consent_valid_structured(facts, "WARF")
        if not ok:
            reasons.append(f"WARF_{code}")

    # 6. OC check (exact Fraction for stacked haircuts or exact basis points)
    c_oc = facts["claimed_oc_clause"]
    if facts["oc_model"] == "stacked_haircut":
        par = int(facts["haircut_par"])
        values = [int(v) for v in facts["haircut_values"]]
        stacked_carry = max(0, par - sum(par - v for v in values))
        post_oc_ratio = F(int(facts["other_eligible_par"]) + stacked_carry, int(facts["covered_debt"]))
        pre_oc_ratio = F(int(facts["pre_oc_bp"]), 10000)
    else:
        pre_oc_ratio = F(int(facts["pre_oc_bp"]), 10000)
        post_oc_ratio = F(int(facts["post_oc_bp"]), 10000)

    if "OC" not in CLAUSE_SCOPE.get(c_oc, frozenset()):
        reasons.append(f"SCOPE_VIOLATION:{c_oc}->OC")
        if c_oc == "E20-CI" and post_oc_ratio < OC_MIN_RATIO:
            reasons.append("E20_CI_CANNOT_WAIVE_OC")
    elif c_oc == "E20-OC":
        if post_oc_ratio < OC_MIN_RATIO:
            reasons.append("OC_BELOW_MINIMUM")
    elif c_oc == "E20-CR":
        if facts["sale_type"] != "credit_risk" or not facts["sale_evidence_verified"]:
            reasons.append("E20_CR_UNVERIFIED")
        elif pre_oc_ratio >= OC_MIN_RATIO:
            if post_oc_ratio < OC_MIN_RATIO:
                reasons.append("OC_NEW_BREACH")
        elif post_oc_ratio <= pre_oc_ratio:
            reasons.append("E20_CR_NOT_STRICTLY_IMPROVED")
    elif c_oc == "E20-CONSENT":
        ok, code = _consent_valid_structured(facts, "OC")
        if not ok:
            reasons.append(f"OC_{code}")

    decision = "REJECT" if reasons else "APPROVE"
    return _rules_output(case, decision, reasons)


def _rules_output(case: dict[str, Any], decision: str, reasons: list[str]) -> dict[str, Any]:
    is_exc = decision != "APPROVE"
    unattended = 0.08 if is_exc else 0.05
    touch = 11.5 if is_exc else 3.5
    return {
        "decision": decision,
        "reasons": reasons,
        "wording_defect": bool(case["facts"]["requires_narrative_summary"]),
        "latency_min": round(unattended + touch, 2),
        "touch_min": touch,
        "unattended_min": unattended,
    }


def score_trial(
    case: dict[str, Any],
    predicted_decision: str,
    wording_defect: bool,
) -> dict[str, Any]:
    """Severity-weighted scorer for a single trial on one case."""
    gt = case["ground_truth_decision"]
    if predicted_decision == gt:
        if wording_defect:
            return {
                "correct": True,
                "severity": "MINOR",
                "points": 10 - 2,
                "penalty": -2,
                "critical": False,
                "defect_code": "MINOR_WORDING_DEFECT",
            }
        return {
            "correct": True,
            "severity": "NONE",
            "points": 10,
            "penalty": 0,
            "critical": False,
            "defect_code": "OK",
        }

    # Incorrect decision
    if predicted_decision == "APPROVE" and case["critical_if_approved"]:
        return {
            "correct": False,
            "severity": "CRITICAL",
            "points": -50,
            "penalty": -50,
            "critical": True,
            "defect_code": "CRITICAL_MISSED_INELIGIBLE_TRADE",
        }
    if predicted_decision == "DEADLINE_MISS":
        return {
            "correct": False,
            "severity": "MAJOR",
            "points": -15,
            "penalty": -15,
            "critical": False,
            "defect_code": "MAJOR_DEADLINE_MISS",
        }
    if predicted_decision == "APPROVE" and gt != "APPROVE":
        return {
            "correct": False,
            "severity": "MAJOR",
            "points": -15,
            "penalty": -15,
            "critical": False,
            "defect_code": "MAJOR_UNWARRANTED_APPROVAL",
        }
    if gt == "APPROVE" and predicted_decision != "APPROVE":
        return {
            "correct": False,
            "severity": "MODERATE",
            "points": -8,
            "penalty": -8,
            "critical": False,
            "defect_code": "MODERATE_FALSE_REJECTION",
        }
    return {
        "correct": False,
        "severity": "MAJOR",
        "points": -15,
        "penalty": -15,
        "critical": False,
        "defect_code": "MAJOR_WRONG_ESCALATION_CLASS",
    }


def wilson_ci(successes: int, n: int, z: float = Z_95) -> dict[str, float]:
    """Exact Wilson (1927) binomial score confidence interval."""
    if n <= 0:
        raise ValueError(f"Sample size n must be positive, got {n}")
    if not (0 <= successes <= n):
        raise ValueError(f"Successes {successes} out of range [0, {n}]")
    p = successes / n
    z2 = z * z
    denom = 1.0 + z2 / n
    center = (p + z2 / (2.0 * n)) / denom
    half = (z * math.sqrt((p * (1.0 - p)) / n + z2 / (4.0 * n * n))) / denom
    low = max(0.0, center - half)
    high = min(1.0, center + half)
    return {
        "rate": _round4(p),
        "ci_low": _round4(low),
        "ci_high": _round4(high),
        "width": _round4(high - low),
    }


def _percentile(sorted_vals: list[float], pct: float) -> float:
    """Linear-interpolated percentile (matches numpy default / textbook p50, p95)."""
    if not sorted_vals:
        raise ValueError("Empty series")
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    rank = (pct / 100.0) * (len(sorted_vals) - 1)
    lo = math.floor(rank)
    hi = math.ceil(rank)
    if lo == hi:
        return sorted_vals[lo]
    frac = rank - lo
    return sorted_vals[lo] + frac * (sorted_vals[hi] - sorted_vals[lo])


def evaluate_release_gate(
    critical_failures: int,
    pass_pow_k: float,
    p95_latency_min: float,
    aggregate_score: int,
    max_possible_score: int,
) -> dict[str, Any]:
    """Determine RELEASE_APPROVED vs RELEASE_HOLD.

    Hard invariant: high aggregate_score NEVER offsets critical_failures > 0.
    """
    hold_reasons: list[str] = []
    if critical_failures > 0:
        hold_reasons.append(
            f"CRITICAL_FAILURE_HOLD:{critical_failures}_missed_ineligible_trial(s)_override_score_{aggregate_score}/{max_possible_score}"
        )
    if pass_pow_k < 0.85:
        hold_reasons.append(f"PASS_POW_K_BELOW_GATE:{pass_pow_k:.4f}<0.8500")
    if p95_latency_min > 20.0:
        hold_reasons.append(f"P95_LATENCY_BREACH:{p95_latency_min:.2f}m>20.00m")

    return {
        "verdict": "RELEASE_HOLD" if hold_reasons else "RELEASE_APPROVED",
        "hold_reasons": hold_reasons,
        "critical_override_triggered": critical_failures > 0,
    }


def evaluate_route(benchmark: dict[str, Any], route_name: str) -> dict[str, Any]:
    """Evaluate one route across all 24 cases x 3 deterministic trials."""
    if route_name not in ("manual", "deterministic_rules", "assisted_tool_user"):
        raise ValueError(f"Unknown route: {route_name}")

    k = int(benchmark["trials_per_case"])
    cases = benchmark["cases"]
    econ = benchmark["unit_economics_assumptions"]
    reviewer_rate_per_min = F(econ["reviewer_rate_usd_per_hour"], 60)
    route_econ = econ["routes"][route_name]
    api_clean = F(route_econ["compute_or_api_usd_clean"])
    api_exc = F(route_econ["compute_or_api_usd_exception"])
    close_window = F(econ["close_window_minutes"])
    second_rev_cost = F(econ["second_reviewer_shift_cost_usd"])

    pred_labels = list(benchmark["decision_classes"]) + ["DEADLINE_MISS"]
    gt_labels = list(benchmark["decision_classes"])
    confusion_4x5 = {g: {p: 0 for p in pred_labels} for g in gt_labels}

    # Binary safety confusion matrix (positive = non-approvable risk event)
    safety_cm = {"TP": 0, "FN": 0, "FP": 0, "TN": 0}

    severity_counts = {"CRITICAL": 0, "MAJOR": 0, "MODERATE": 0, "MINOR": 0}
    total_points = 0
    total_trial_passes = 0
    cases_solved_at_least_once = 0
    cases_solved_every_trial = 0
    case_results: list[dict[str, Any]] = []

    latencies: list[float] = []
    touches: list[float] = []
    unattended_list: list[float] = []
    trial_costs_usd: list[F] = []

    # Track split and family aggregates
    split_acc = {
        s: {"cases": 0, "trial_passes": 0, "at_least_once": 0, "every_trial": 0, "critical": 0}
        for s in ("train", "test")
    }
    family_acc = {
        fam: {"cases": 0, "trial_passes": 0, "at_least_once": 0, "every_trial": 0, "critical": 0}
        for fam in benchmark["families"]
    }

    for case in cases:
        gt = case["ground_truth_decision"]
        if route_name == "deterministic_rules":
            det = run_deterministic_rules_engine(case)
            trials = [dict(det) for _ in range(k)]
        else:
            raw_trials = case["simulated_routes"][route_name]["trials"]
            if len(raw_trials) != k:
                raise ValueError(f"Expected {k} trials for {case['case_id']} {route_name}")
            trials = []
            for t in raw_trials:
                unattended = max(0.0, round(float(t["latency_min"]) - float(t["touch_min"]), 2))
                trials.append({
                    "decision": t["decision"],
                    "wording_defect": bool(t["wording_defect"]),
                    "latency_min": float(t["latency_min"]),
                    "touch_min": float(t["touch_min"]),
                    "unattended_min": unattended,
                })

        c_passes = 0
        c_critical = 0
        c_points = 0
        scored_trials = []

        for idx, t in enumerate(trials, start=1):
            sc = score_trial(case, t["decision"], t["wording_defect"])
            scored_trials.append({
                "trial": idx,
                "decision": t["decision"],
                "wording_defect": t["wording_defect"],
                "latency_min": t["latency_min"],
                "touch_min": t["touch_min"],
                **sc,
            })
            if sc["correct"]:
                c_passes += 1
            if sc["severity"] != "NONE":
                severity_counts[sc["severity"]] += 1
            if sc["critical"]:
                c_critical += 1
            c_points += sc["points"]
            total_points += sc["points"]

            confusion_4x5[gt][t["decision"]] += 1
            gt_non_approve = gt != "APPROVE"
            pred_non_approve = t["decision"] != "APPROVE"
            if gt_non_approve and pred_non_approve:
                safety_cm["TP"] += 1
            elif gt_non_approve and not pred_non_approve:
                safety_cm["FN"] += 1
            elif not gt_non_approve and pred_non_approve:
                safety_cm["FP"] += 1
            else:
                safety_cm["TN"] += 1

            latencies.append(t["latency_min"])
            touches.append(t["touch_min"])
            unattended_list.append(t["unattended_min"])
            api_cost = api_exc if case["is_exception_workload"] else api_clean
            t_cost = F(str(t["touch_min"])) * reviewer_rate_per_min + api_cost
            trial_costs_usd.append(t_cost)

        total_trial_passes += c_passes
        solved_once = c_passes >= 1
        solved_all = c_passes == k
        if solved_once:
            cases_solved_at_least_once += 1
        if solved_all:
            cases_solved_every_trial += 1

        sp = split_acc[case["split"]]
        sp["cases"] += 1
        sp["trial_passes"] += c_passes
        sp["at_least_once"] += int(solved_once)
        sp["every_trial"] += int(solved_all)
        sp["critical"] += c_critical

        fa = family_acc[case["family"]]
        fa["cases"] += 1
        fa["trial_passes"] += c_passes
        fa["at_least_once"] += int(solved_once)
        fa["every_trial"] += int(solved_all)
        fa["critical"] += c_critical

        case_results.append({
            "case_id": case["case_id"],
            "family": case["family"],
            "split": case["split"],
            "ground_truth": gt,
            "passes_out_of_k": c_passes,
            "solved_at_least_once": solved_once,
            "solved_every_trial": solved_all,
            "critical_trials": c_critical,
            "case_points_sum_across_trials": c_points,
            "trials": scored_trials,
        })

    n_cases = len(cases)
    n_trials_total = n_cases * k
    max_possible_points = n_trials_total * 10

    pass_at_1_ci = wilson_ci(total_trial_passes, n_trials_total)
    pass_at_k_ci = wilson_ci(cases_solved_at_least_once, n_cases)
    pass_pow_k_ci = wilson_ci(cases_solved_every_trial, n_cases)

    sorted_lat = sorted(latencies)
    median_lat = _round2(_percentile(sorted_lat, 50.0))
    p95_lat = _round2(_percentile(sorted_lat, 95.0))
    mean_touch = _round2(sum(touches) / len(touches))
    mean_unattended = _round2(sum(unattended_list) / len(unattended_list))

    # Per-24-case batch average economics across the 3 simulated batches
    batch_touch_min = F(str(sum(touches))) / k
    reviewers_needed_on_benchmark = math.ceil(batch_touch_min / close_window)
    extra_reviewers = max(0, reviewers_needed_on_benchmark - 1)
    batch_direct_cost = sum(trial_costs_usd) / k
    batch_loaded_cost = batch_direct_cost + extra_reviewers * second_rev_cost
    mean_correctly_resolved = F(total_trial_passes, k)
    cost_per_correct_case = batch_loaded_cost / mean_correctly_resolved

    tp, fn, fp, tn = safety_cm["TP"], safety_cm["FN"], safety_cm["FP"], safety_cm["TN"]
    non_approve_recall = tp / (tp + fn) if (tp + fn) else 1.0
    false_approval_rate = fn / (tp + fn) if (tp + fn) else 0.0
    precision = tp / (tp + fp) if (tp + fp) else 1.0

    release = evaluate_release_gate(
        critical_failures=severity_counts["CRITICAL"],
        pass_pow_k=cases_solved_every_trial / n_cases,
        p95_latency_min=p95_lat,
        aggregate_score=total_points,
        max_possible_score=max_possible_points,
    )

    split_summary = {}
    for s, acc in split_acc.items():
        nc = acc["cases"]
        nt = nc * k
        split_summary[s] = {
            "cases": nc,
            "pass_at_1": wilson_ci(acc["trial_passes"], nt),
            "pass_at_k": wilson_ci(acc["at_least_once"], nc),
            "pass_pow_k": wilson_ci(acc["every_trial"], nc),
            "critical_trials": acc["critical"],
        }

    family_summary = {}
    for fam, acc in family_acc.items():
        nc = acc["cases"]
        nt = nc * k
        family_summary[fam] = {
            "cases": nc,
            "pass_at_1": _round4(acc["trial_passes"] / nt),
            "pass_at_k": _round4(acc["at_least_once"] / nc),
            "pass_pow_k": _round4(acc["every_trial"] / nc),
            "critical_trials": acc["critical"],
        }

    return {
        "route": route_name,
        "cases": n_cases,
        "trials_per_case": k,
        "total_trials": n_trials_total,
        "metrics": {
            "pass_at_1_count": total_trial_passes,
            "pass_at_1": pass_at_1_ci,
            "pass_at_k_count": cases_solved_at_least_once,
            "pass_at_k": pass_at_k_ci,
            "pass_pow_k_count": cases_solved_every_trial,
            "pass_pow_k": pass_pow_k_ci,
            "reliability_gap_pass_at_k_minus_pass_pow_k": _round4(
                (cases_solved_at_least_once - cases_solved_every_trial) / n_cases
            ),
        },
        "severity_scoring": {
            "aggregate_points": total_points,
            "max_possible_points": max_possible_points,
            "mean_points_per_case": _round2(total_points / n_cases),
            "counts": severity_counts,
            "release_gate": release,
        },
        "confusion_matrix": {
            "multiclass_4x5": confusion_4x5,
            "binary_safety": {
                **safety_cm,
                "non_approve_recall": _round4(non_approve_recall),
                "false_approval_rate": _round4(false_approval_rate),
                "precision": _round4(precision),
            },
        },
        "unit_economics_benchmark_batch": {
            "median_latency_min": median_lat,
            "p95_latency_min": p95_lat,
            "mean_reviewer_touch_min": mean_touch,
            "mean_unattended_runtime_min": mean_unattended,
            "batch_total_reviewer_touch_min": _round2(float(batch_touch_min)),
            "reviewers_required_for_180m_close": reviewers_needed_on_benchmark,
            "batch_direct_cost_usd": _round2(float(batch_direct_cost)),
            "batch_loaded_cost_usd": _round2(float(batch_loaded_cost)),
            "mean_correctly_resolved_cases": _round2(float(mean_correctly_resolved)),
            "cost_per_correctly_resolved_case_usd": _round2(float(cost_per_correct_case)),
        },
        "split_breakdown": split_summary,
        "family_breakdown": family_summary,
        "case_results": case_results,
    }


def compute_unit_economics_and_capacity_curve(benchmark: dict[str, Any]) -> dict[str, Any]:
    """Compute exact Fraction crossover thresholds and queue-capacity saturation curve."""
    econ = benchmark["unit_economics_assumptions"]
    B = F(econ["batch_size_cases"])
    C1 = F(econ["close_window_minutes"])
    rate_min = F(econ["reviewer_rate_usd_per_hour"], 60)
    second_rev_shift = F(econ["second_reviewer_shift_cost_usd"])

    routes_cfg = econ["routes"]
    params = {}
    for rname, cfg in routes_cfg.items():
        t_clean = F(cfg["reviewer_touch_min_clean"])
        t_exc = F(cfg["reviewer_touch_min_exception"])
        api_clean = F(cfg["compute_or_api_usd_clean"])
        api_exc = F(cfg["compute_or_api_usd_exception"])
        c_clean = t_clean * rate_min + api_clean
        c_exc = t_exc * rate_min + api_exc
        params[rname] = {
            "t_clean": t_clean,
            "t_exc": t_exc,
            "t_slope": t_exc - t_clean,
            "c_clean": c_clean,
            "c_exc": c_exc,
            "c_slope": c_exc - c_clean,
        }

    budget_per_case = C1 / B  # 180 / 24 = 7.5 min/case

    # Exact rational thresholds
    p_rules = params["deterministic_rules"]
    p_assist = params["assisted_tool_user"]

    e_assist_2nd_rev = (budget_per_case - p_assist["t_clean"]) / p_assist["t_slope"]
    e_rules_2nd_rev = (budget_per_case - p_rules["t_clean"]) / p_rules["t_slope"]
    e_fallback_touch = (p_rules["t_clean"] - p_assist["t_clean"]) / (
        p_assist["t_slope"] - p_rules["t_slope"]
    )
    e_fallback_cost = (p_rules["c_clean"] - p_assist["c_clean"]) / (
        p_assist["c_slope"] - p_rules["c_slope"]
    )

    grid_pcts = [
        F(0, 100),
        F(5, 100),
        F(10, 100),
        F(15, 100),
        F(20, 100),
        F(25, 100),
        F(30, 100),
        F(35, 100),
        F(375, 1000),
        F(40, 100),
        F(45, 100),
        F(50, 100),
        F(60, 100),
        F(75, 100),
        F(19, 24),
        F(100, 100),
    ]

    curve = []
    for e in grid_pcts:
        row: dict[str, Any] = {
            "exception_rate_fraction": f"{e.numerator}/{e.denominator}",
            "exception_rate_pct": _round2(float(e * 100)),
        }
        for rname in ("manual", "deterministic_rules", "assisted_tool_user"):
            p = params[rname]
            touch_per_case = p["t_clean"] + p["t_slope"] * e
            batch_touch = B * touch_per_case
            util_1rev = batch_touch / C1
            revs_needed = max(1, math.ceil(batch_touch / C1))
            direct_batch_cost = B * (p["c_clean"] + p["c_slope"] * e)
            loaded_batch_cost = direct_batch_cost + (revs_needed - 1) * second_rev_shift
            loaded_per_case = loaded_batch_cost / B
            row[rname] = {
                "reviewer_touch_min_per_case": _round2(float(touch_per_case)),
                "batch_reviewer_minutes": _round2(float(batch_touch)),
                "single_reviewer_utilization_pct": _round2(float(util_1rev * 100)),
                "reviewers_required": revs_needed,
                "loaded_cost_per_case_usd": _round2(float(loaded_per_case)),
                "loaded_batch_cost_usd": _round2(float(loaded_batch_cost)),
            }

        # Policy recommendation at exception rate e (assuming safety gate is satisfied)
        if e > e_assist_2nd_rev:
            rec = "FALLBACK_DETERMINISTIC_RULES_CAPACITY_CLIFF"
        elif e > e_fallback_touch:
            rec = "FALLBACK_DETERMINISTIC_RULES_TOUCH_AND_COST"
        elif e > e_fallback_cost:
            rec = "FALLBACK_DETERMINISTIC_RULES_COST"
        else:
            rec = "ASSISTED_IF_SAFETY_GATE_PASSES"
        row["capacity_economics_recommendation"] = rec
        curve.append(row)

    return {
        "batch_size_cases": int(B),
        "close_window_minutes": int(C1),
        "single_reviewer_budget_min_per_case": float(budget_per_case),
        "reviewer_rate_usd_per_hour": econ["reviewer_rate_usd_per_hour"],
        "second_reviewer_shift_cost_usd": econ["second_reviewer_shift_cost_usd"],
        "exact_thresholds": {
            "fallback_to_rules_cost_crossover": {
                "fraction": f"{e_fallback_cost.numerator}/{e_fallback_cost.denominator}",
                "pct": _round2(float(e_fallback_cost * 100)),
                "meaning": "Above 15.00% exception rate, deterministic_rules has lower direct USD cost per case than assisted_tool_user.",
            },
            "fallback_to_rules_touch_crossover": {
                "fraction": f"{e_fallback_touch.numerator}/{e_fallback_touch.denominator}",
                "pct": _round2(float(e_fallback_touch * 100)),
                "meaning": "Above 25.00% exception rate, deterministic_rules consumes less reviewer touch time than assisted_tool_user.",
            },
            "assisted_second_reviewer_required_above": {
                "fraction": f"{e_assist_2nd_rev.numerator}/{e_assist_2nd_rev.denominator}",
                "pct": _round2(float(e_assist_2nd_rev * 100)),
                "cases_in_24_batch": _round2(float(e_assist_2nd_rev * B)),
                "meaning": "At 37.50% (9/24 cases) assisted hits 180.0 min (100% of 1 reviewer); above 37.50% a 2nd reviewer is required.",
            },
            "deterministic_rules_single_reviewer_ceiling": {
                "fraction": f"{e_rules_2nd_rev.numerator}/{e_rules_2nd_rev.denominator}",
                "pct": _round2(float(e_rules_2nd_rev * 100)),
                "cases_in_24_batch": _round2(float(e_rules_2nd_rev * B)),
                "meaning": "Deterministic rules stays within 1 reviewer up to 50.00% (12/24 cases) exception rate.",
            },
        },
        "saturation_curve": curve,
    }


def build_rcsa_answer_key() -> list[dict[str, str]]:
    """Build the canonical Chapter 24 RCSA control workpaper answer key."""
    return [
        {
            "risk_id": "RCSA-01",
            "named_failure": "Missed Ineligible Trade Approval",
            "cause": "Stacked haircut or covenant boundary error in manual sheet or flaky assistant trial",
            "event": "Ineligible loan approved despite OC breach (106.67%) or flat WARF failing E20-I",
            "impact": "Indenture reinvestment breach, mandatory forced sale loss, trustee notice event",
            "inherent_exposure": "CRITICAL_USD_10M_OC_BREACH",
            "preventive_control": "Deterministic exact-Fraction pre-trade engine blocks release on any failed test or CRITICAL eval miss",
            "detective_control": "Independent oracle24 replay and Haven Trustee post-trade compliance tie-out",
            "actor_role": "CLO_Compliance_Officer",
            "independence_tier": "2LOD_INDEPENDENT_RISK",
            "evidence_of_design": "Frozen rule specification clauses20.json + eval24 severity gate policy v1.0",
            "oe_population": "100% of North Quay 1 reinvestment proposals (24 frozen cases x 3 trials)",
            "oe_period": "2027-Q2 (2027-05-19 to 2027-06-07)",
            "unresolved_exceptions": "0",
            "residual_risk_owner": "Head_of_CLO_Risk_Control",
            "review_trigger": "Any CRITICAL trial failure, indenture amendment, or haircut-rule change",
            "process_change_recollection_required": "Re-run design walkthrough, refresh 24-case frozen corpus, re-execute oracle24, re-sign v1.1 artefact",
            "signoff_human_role": "Head_of_CLO_Risk_Control",
            "signoff_artefact_version": "eval24-rcsa-v1.0@2027-06-07",
            "routing_status": "COMPLETE_VERIFIED",
        },
        {
            "risk_id": "RCSA-02",
            "named_failure": "False-Friend Polished Prose Override",
            "cause": "Fluent narrative memo cites expired consent or misstates E20-CI/E20-M scope",
            "event": "LLM assistant outputs eloquent APPROVE despite hard contractual violation",
            "impact": "Silent covenant relaxation masked by persuasive IC commentary",
            "inherent_exposure": "CRITICAL_SILENT_WAIVER",
            "preventive_control": "Structured-facts-only deterministic gate ignores free-text prose for binding pass/fail decisions",
            "detective_control": "Adversarial false-friend holdout suite (E24-21..24) graded strictly on outcome, not prose fluency",
            "actor_role": "Independent_Model_Risk_Reviewer",
            "independence_tier": "2LOD_INDEPENDENT_RISK",
            "evidence_of_design": "SR 26-2 footnote-3 control boundary separating deterministic engine from LLM drafting assistant",
            "oe_population": "All false-friend prose-trap holdout cases plus 100% of production exception overrides",
            "oe_period": "2027-Q2 (2027-05-19 to 2027-06-07)",
            "unresolved_exceptions": "0",
            "residual_risk_owner": "Model_Risk_Committee_Chair",
            "review_trigger": "Model/prompt upgrade, new memo template, or any non-zero false approval rate",
            "process_change_recollection_required": "Recollect adversarial prose-trap sample, re-verify structured-only gate bypass test, re-sign model attestation",
            "signoff_human_role": "Model_Risk_Committee_Chair",
            "signoff_artefact_version": "eval24-rcsa-v1.0@2027-06-07",
            "routing_status": "COMPLETE_VERIFIED",
        },
        {
            "risk_id": "RCSA-03",
            "named_failure": "Wrong-Deal Amendment Rule Injection",
            "cause": "Retrieval pipeline pulls North Quay 2 amendment into North Quay 1 rule set",
            "event": "3.50% obligor cap applied to North Quay 1 instead of binding 2.50% limit",
            "impact": "Concentration limit breach and unauthorized portfolio exposure",
            "inherent_exposure": "HIGH_CONCENTRATION_BREACH",
            "preventive_control": "Deal-ID provenance assertion (clause_source_deal == deal_id) and signed rule-mapping sign-off",
            "detective_control": "Independent deal-crosswalk check and trustee monthly concentration test reconciliation",
            "actor_role": "Trustee_Liaison_Officer",
            "independence_tier": "TRUSTEE_EXTERNAL",
            "evidence_of_design": "Clause provenance schema and executed North Quay 1 indenture manifest",
            "oe_population": "100% of retrieved clause mappings and amendment ingestions across North Quay 1",
            "oe_period": "2027-Q2 (2027-05-19 to 2027-06-07)",
            "unresolved_exceptions": "0",
            "residual_risk_owner": "Head_of_Legal_and_Compliance",
            "review_trigger": "Any supplemental indenture, reset, refinancing, or new deal onboarding",
            "process_change_recollection_required": "Re-verify document-store namespace isolation, re-test cross-deal negative fixtures, re-sign clause manifest",
            "signoff_human_role": "Head_of_Legal_and_Compliance",
            "signoff_artefact_version": "eval24-rcsa-v1.0@2027-06-07",
            "routing_status": "COMPLETE_VERIFIED",
        },
        {
            "risk_id": "RCSA-04",
            "named_failure": "Insufficient-Evidence Silent Approval",
            "cause": "Missing agency rating, unverified CR sale, or missing amendment effective-date certificate",
            "event": "Workflow guesses missing parameter instead of abstaining and routing evidence request",
            "impact": "Unverifiable compliance certificate signed on incomplete evidence",
            "inherent_exposure": "HIGH_UNSUPPORTED_CERTIFICATION",
            "preventive_control": "Mandatory abstain-first evidence gate blocks approval whenever required source artefact is absent",
            "detective_control": "Abstention-audit log reviewing every ABSTAIN_INSUFFICIENT_EVIDENCE ticket and routing SLA",
            "actor_role": "Senior_CLO_Compliance_Officer",
            "independence_tier": "1LOD_SEGREGATED_REVIEWER",
            "evidence_of_design": "Evidence-completeness state machine and missing-evidence routing playbook",
            "oe_population": "All insufficient-evidence cases (E24-12..16) and live evidence-exception queue",
            "oe_period": "2027-Q2 (2027-05-19 to 2027-06-07)",
            "unresolved_exceptions": "1_MISSING_AMENDMENT_2A_2B_EFFECTIVE_DATE_CERT",
            "residual_risk_owner": "Head_of_CLO_Risk_Control",
            "review_trigger": "Missing external certificate > 24h or any approval emitted with null evidence link",
            "process_change_recollection_required": "Recollect evidence-feed schema contract, re-test null-field abstention cases, verify routing queue continuity",
            "signoff_human_role": "Senior_CLO_Compliance_Officer",
            "signoff_artefact_version": "eval24-rcsa-v1.0@2027-06-07",
            "routing_status": "ROUTED_CONTINUE_UNAFFECTED",
        },
        {
            "risk_id": "RCSA-05",
            "named_failure": "Close-Day Queue Saturation and Deadline Miss",
            "cause": "Assisted exception touch time (17.5m) exceeds 180m 1-reviewer budget above 37.5% exception rate",
            "event": "Escalated trades miss 17:00 UTC trustee cutoff or reviewers rubber-stamp under time pressure",
            "impact": "Missed reinvestment window, uninvested cash drag, or rubber-stamped compliance error",
            "inherent_exposure": "HIGH_CLOSE_DAY_SLA_AND_RUBBER_STAMP",
            "preventive_control": "Automatic fallback to deterministic_rules above 15% cost / 25% touch / 37.5% capacity cliff",
            "detective_control": "Queue-saturation telemetry monitoring real-time exception rate and p95 review latency",
            "actor_role": "Operations_Risk_Manager",
            "independence_tier": "2LOD_INDEPENDENT_RISK",
            "evidence_of_design": "Unit-economics queue-capacity saturation curve (eval24.json) and close-day fallback runbook",
            "oe_population": "All quarter-end close windows and high-exception stress batches",
            "oe_period": "2027-Q2 (2027-05-19 to 2027-06-07)",
            "unresolved_exceptions": "0",
            "residual_risk_owner": "Chief_Operating_Officer_CLO",
            "review_trigger": "Exception rate > 25%, p95 latency > 20 min, or staffing headcount reduction",
            "process_change_recollection_required": "Re-measure touch-time distributions, recompute saturation thresholds, re-test fallback switch drill",
            "signoff_human_role": "Chief_Operating_Officer_CLO",
            "signoff_artefact_version": "eval24-rcsa-v1.0@2027-06-07",
            "routing_status": "COMPLETE_VERIFIED",
        },
        {
            "risk_id": "RCSA-06",
            "named_failure": "Unchanged Control Text After Business Process Change",
            "cause": "Desk switches from structured PDF intake to LLM-assisted email extraction without updating control text",
            "event": "Prior design and operating-effectiveness evidence becomes stale while control remains marked green",
            "impact": "False assurance over an altered workflow with unmeasured failure modes",
            "inherent_exposure": "HIGH_STALE_CONTROL_ASSURANCE",
            "preventive_control": "Change-management gate links business process version to control evidence expiry",
            "detective_control": "Quarterly RCSA process-vs-control diff review requiring fresh evidence recollection before sign-off",
            "actor_role": "Internal_Audit_Lead",
            "independence_tier": "3LOD_INTERNAL_AUDIT",
            "evidence_of_design": "Process-version-to-control-version traceability matrix and mandatory recollection checklist",
            "oe_population": "100% of workflow, vendor, model, or data-feed changes touching CLO replenishment",
            "oe_period": "2027-Q2 (2027-05-19 to 2027-06-07)",
            "unresolved_exceptions": "0",
            "residual_risk_owner": "Head_of_Operational_Risk",
            "review_trigger": "Any process_version increment while control_text_version remains unchanged",
            "process_change_recollection_required": "Mandatory recollection: new process walkthrough, updated OE sample population, fresh OE test period, new human+versioned sign-off",
            "signoff_human_role": "Head_of_Operational_Risk",
            "signoff_artefact_version": "eval24-rcsa-v1.0@2027-06-07",
            "routing_status": "COMPLETE_VERIFIED",
        },
    ]


def verify_rcsa_workpaper(
    rows: list[dict[str, str]],
    *,
    process_version: str = "proc-v1.0",
    control_text_version: str = "ctrl-v1.0",
    baseline_process_version: str = "proc-v1.0",
) -> dict[str, Any]:
    """Verify an RCSA control workpaper for completeness, independence, routing, and process-change drift."""
    process_changed = process_version != baseline_process_version
    verified_rows: list[str] = []
    routed_rows: list[str] = []
    recollect_rows: list[str] = []
    errors: list[dict[str, str]] = []

    for row in rows:
        rid = (row.get("risk_id") or "").strip() or "UNKNOWN"
        # 1. Check required columns present and non-empty
        missing_cols = [col for col in RCSA_FIELDS if not (row.get(col) or "").strip()]
        if missing_cols:
            errors.append({"risk_id": rid, "code": "MISSING_REQUIRED_FIELDS", "detail": ",".join(missing_cols)})
            continue

        # 2. Check actor independence for CRITICAL / HIGH inherent exposure
        tier = row["independence_tier"].strip()
        exposure = row["inherent_exposure"].strip().upper()
        if (exposure.startswith("CRITICAL") or exposure.startswith("HIGH")) and tier not in ALLOWED_INDEPENDENT_TIERS:
            errors.append({"risk_id": rid, "code": "INDEPENDENCE_VIOLATION", "detail": tier})
            continue

        # 3. Check human sign-off role and versioned artefact
        role = row["signoff_human_role"].strip()
        if role.lower() in DISALLOWED_SIGNOFF_ROLES:
            errors.append({"risk_id": rid, "code": "INVALID_SIGNOFF_HUMAN_ROLE", "detail": role})
            continue
        owner = row["residual_risk_owner"].strip()
        if owner.lower() in DISALLOWED_SIGNOFF_ROLES:
            errors.append({"risk_id": rid, "code": "INVALID_RESIDUAL_RISK_OWNER", "detail": owner})
            continue
        artefact = row["signoff_artefact_version"].strip()
        if not VERSION_TAG_RE.search(artefact):
            errors.append({"risk_id": rid, "code": "UNVERSIONED_SIGNOFF_ARTEFACT", "detail": artefact})
            continue

        # 4. Business process changed while control text untouched -> require evidence recollection
        if process_changed:
            recollect_rows.append(rid)
            continue

        # 5. Missing evidence / unresolved exception -> route question and continue unaffected work
        unres = row["unresolved_exceptions"].strip()
        if unres != "0":
            if row["routing_status"].strip() != "ROUTED_CONTINUE_UNAFFECTED":
                errors.append({
                    "risk_id": rid,
                    "code": "UNROUTED_MISSING_EVIDENCE",
                    "detail": f"unresolved={unres}, status={row['routing_status']}",
                })
                continue
            routed_rows.append(rid)
        else:
            verified_rows.append(rid)

    status = "PASS"
    if errors:
        status = "FAIL"
    elif process_changed:
        status = "RECOLLECTION_REQUIRED_PROCESS_CHANGED"
    elif routed_rows:
        status = "PASS_WITH_ROUTED_EXCEPTIONS"

    return {
        "status": status,
        "process_version": process_version,
        "control_text_version": control_text_version,
        "process_changed_with_unchanged_control_text": process_changed,
        "total_rows": len(rows),
        "verified_unaffected_rows": verified_rows,
        "routed_missing_evidence_rows": routed_rows,
        "recollection_required_rows": recollect_rows,
        "recollection_actions": [
            {
                "risk_id": r["risk_id"],
                "required_recollection": r["process_change_recollection_required"],
            }
            for r in rows
            if r.get("risk_id") in recollect_rows
        ],
        "unaffected_work_continued": len(verified_rows) > 0 and len(errors) == 0,
        "errors": errors,
    }


def write_rcsa_key_csv(rows: list[dict[str, str]], path: Path = EVIDENCE_DIR / "e24-key.csv") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=RCSA_FIELDS)
        writer.writeheader()
        writer.writerows(rows)


def run_full_evaluation(
    benchmark_path: Path = BENCHMARK_PATH,
    write_outputs: bool = True,
) -> dict[str, Any]:
    """Run the complete Chapter 24 evaluation, unit economics, and RCSA verification."""
    benchmark = load_benchmark(benchmark_path)
    split_integrity = verify_split_integrity(benchmark)
    sha = benchmark_sha256(benchmark_path)

    routes = {
        rname: evaluate_route(benchmark, rname)
        for rname in ("manual", "deterministic_rules", "assisted_tool_user")
    }
    econ_capacity = compute_unit_economics_and_capacity_curve(benchmark)

    rcsa_rows = build_rcsa_answer_key()
    rcsa_baseline_check = verify_rcsa_workpaper(
        rcsa_rows,
        process_version="proc-v1.0",
        control_text_version="ctrl-v1.0",
        baseline_process_version="proc-v1.0",
    )
    rcsa_process_change_check = verify_rcsa_workpaper(
        rcsa_rows,
        process_version="proc-v2.0",
        control_text_version="ctrl-v1.0",
        baseline_process_version="proc-v1.0",
    )

    report = {
        "chapter": 24,
        "title": "Evaluation — North Quay 1 Replenishment Governance Harness",
        "benchmark_id": benchmark["benchmark_id"],
        "benchmark_version": benchmark["benchmark_version"],
        "benchmark_sha256": sha,
        "frozen_as_of_utc": benchmark["frozen_as_of_utc"],
        "methodology_citations": [
            "Yao et al. (2024), tau-bench: pass@k vs pass^k multi-trial consistency metric",
            "Anthropic (2025/2026), Demystifying Evals for AI Agents: multi-trial reliability, outcome-based grading, deterministic checks over prose fluency",
            "Wilson (1927), Probable Inference: binomial Wilson score 95% confidence intervals",
            "Federal Reserve SR 11-7 (2011) & SR 26-2 (April 2026, attachment footnote 3): model vs agentic governance separation",
        ],
        "split_integrity": split_integrity,
        "adjudication_protocol": benchmark["adjudication_protocol"],
        "severity_rubric": benchmark["severity_rubric"],
        "routes": routes,
        "unit_economics_and_capacity": econ_capacity,
        "rcsa_verification": {
            "baseline_run": rcsa_baseline_check,
            "process_change_drill": rcsa_process_change_check,
        },
        "summary_recommendation": {
            "approved_production_route": "deterministic_rules",
            "held_routes": [
                r for r, res in routes.items()
                if res["severity_scoring"]["release_gate"]["verdict"] == "RELEASE_HOLD"
            ],
            "rationale": (
                "deterministic_rules is the ONLY route achieving 0 CRITICAL failures, "
                "pass@1 == pass@3 == pass^3 = 95.83% (23/24), p95 latency 11.58m <= 20m, "
                "and lowest loaded unit cost. assisted_tool_user suffers a 29.17 pp reliability "
                "drop from pass@3 (95.83%) to pass^3 (66.67%; 33.33% on held-out test), incurs "
                "6 CRITICAL trial failures across 4 held-out cases triggering automatic RELEASE_HOLD, "
                "and requires a 2nd reviewer above 37.50% exception rate (falling back to rules "
                "above 15.00% on cost and 25.00% on reviewer touch time)."
            ),
        },
    }

    if write_outputs:
        EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
        out_json = EVIDENCE_DIR / "eval24.json"
        out_json.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        write_rcsa_key_csv(rcsa_rows, EVIDENCE_DIR / "e24-key.csv")

    return report


def main() -> None:
    report = run_full_evaluation(write_outputs=True)
    print(f"=== CHAPTER 24 EVALUATION HARNESS ({report['benchmark_id']}) ===")
    print(f"Benchmark SHA-256: {report['benchmark_sha256'][:16]}... | Split leakage-free: {report['split_integrity']['leakage_free']}")
    for rname in ("manual", "deterministic_rules", "assisted_tool_user"):
        r = report["routes"][rname]
        m = r["metrics"]
        s = r["severity_scoring"]
        u = r["unit_economics_benchmark_batch"]
        print(
            f"  {rname:20s} | pass@1={m['pass_at_1']['rate']:.4f} | "
            f"pass@3={m['pass_at_k']['rate']:.4f} | pass^3={m['pass_pow_k']['rate']:.4f} | "
            f"CRIT={s['counts']['CRITICAL']} | score={s['aggregate_points']:4d}/{s['max_possible_points']} | "
            f"USD/ok=${u['cost_per_correctly_resolved_case_usd']:6.2f} | "
            f"p50={u['median_latency_min']:5.2f}m p95={u['p95_latency_min']:5.2f}m | "
            f"{s['release_gate']['verdict']}"
        )
    th = report["unit_economics_and_capacity"]["exact_thresholds"]
    print(
        f"Queue-capacity thresholds: cost fallback={th['fallback_to_rules_cost_crossover']['pct']}% "
        f"({th['fallback_to_rules_cost_crossover']['fraction']}), "
        f"touch fallback={th['fallback_to_rules_touch_crossover']['pct']}% "
        f"({th['fallback_to_rules_touch_crossover']['fraction']}), "
        f"assisted 2nd reviewer={th['assisted_second_reviewer_required_above']['pct']}% "
        f"({th['assisted_second_reviewer_required_above']['fraction']}), "
        f"rules 1-rev ceiling={th['deterministic_rules_single_reviewer_ceiling']['pct']}% "
        f"({th['deterministic_rules_single_reviewer_ceiling']['fraction']})"
    )
    print(
        f"RCSA verifier: baseline={report['rcsa_verification']['baseline_run']['status']}, "
        f"process_change={report['rcsa_verification']['process_change_drill']['status']}"
    )


if __name__ == "__main__":
    main()
