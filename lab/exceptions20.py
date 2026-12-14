"""Chapter 20 · Deterministic Contractual Exception Engine for North Quay 1 (branch E20).

As-of timestamp: noon UTC 17 May 2027 (2027-05-17T12:00:00Z).
Standard-library only; uses exact Fractions and integer basis points (zero float drift).

Implements:
  - Clause E20-M (Satisfied-or-Maintained on WAL test ONLY): pre-trade WAL > 3.00 yrs
    is permitted if post-trade WAL <= pre-trade WAL (unchanged or improved). Strictly
    rejected if misapplied to WARF or OC.
  - Clause E20-I (Strictly-Improved on WARF test ONLY): pre-trade WARF > 2800 must
    strictly improve (post < pre); leaving WARF unchanged FAILS.
  - Clause E20-OC (Strict Satisfaction on OC test): post-trade OC >= 11000 bp (110.00%).
  - Clause E20-CR (Credit Risk Sale Reinvestment Exception): verified credit-risk sale
    proceeds may reinvest while OC fails ONLY if post-trade OC strictly improves.
  - Clause E20-CI (Credit Improved Sale Par-Maintenance Criterion): verified credit-improved
    sale proceeds require replacement_par >= sold_par and CANNOT waive a failing OC test.
  - Clause E20-CONSENT (Written Controlling Class Consent Override): authorized grantor,
    written, trustee-acknowledged, test-scoped, unexpired, and no active Event of Default.
"""
import csv
import json
from datetime import datetime, timezone
from fractions import Fraction as F
from pathlib import Path

LAB_DIR = Path(__file__).resolve().parent
E20_DIR = LAB_DIR / "e20"
EVIDENCE_DIR = LAB_DIR.parent / "evidence"

AS_OF_UTC_STR = "2027-05-17T12:00:00Z"
VALID_SALE_TYPES = ("ordinary", "credit_risk", "credit_improved")
VALID_TESTS = ("WAL", "WARF", "OC")


def parse_utc(ts: str) -> datetime:
    """Parse strict ISO-8601 UTC timestamp ending in 'Z'."""
    if not isinstance(ts, str) or not ts.endswith("Z"):
        raise ValueError(f"Invalid UTC timestamp (must end with Z): {ts!r}")
    dt = datetime.fromisoformat(ts[:-1]).replace(tzinfo=timezone.utc)
    return dt


def parse_bool(value) -> bool:
    """Parse strict boolean or 'true'/'false' string."""
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        low = value.strip().lower()
        if low == "true":
            return True
        if low == "false":
            return False
    raise ValueError(f"Invalid boolean value: {value!r}")


def parse_nonneg_fraction(value, name: str) -> F:
    """Parse exact non-negative Fraction from int, Fraction, or decimal/integer string."""
    if isinstance(value, bool):
        raise ValueError(f"{name} must not be boolean")
    if isinstance(value, (int, F)):
        frac = F(value)
    elif isinstance(value, str) and value.strip():
        s = value.strip()
        if s.lower() in ("nan", "inf", "-inf", "+inf"):
            raise ValueError(f"Invalid numeric value for {name}: {value!r}")
        frac = F(s)
    else:
        raise ValueError(f"Invalid numeric value for {name}: {value!r}")
    if frac < 0:
        raise ValueError(f"{name} must be non-negative, got {frac}")
    return frac


def parse_nonneg_int(value, name: str) -> int:
    """Parse exact non-negative integer."""
    if isinstance(value, bool):
        raise ValueError(f"{name} must not be boolean")
    if isinstance(value, int):
        iv = value
    elif isinstance(value, str) and value.strip().isdigit():
        iv = int(value.strip())
    else:
        raise ValueError(f"Invalid non-negative integer for {name}: {value!r}")
    if iv < 0:
        raise ValueError(f"{name} must be non-negative, got {iv}")
    return iv


def format_decimal(frac: F, places: int = 2) -> str:
    """Deterministic rounded decimal representation from exact Fraction."""
    scale = 10 ** places
    scaled = frac * scale
    # Half-up deterministic rounding on non-negative Fractions
    num = scaled.numerator
    den = scaled.denominator
    quotient = (2 * num + den) // (2 * den)
    if places == 0:
        return str(quotient)
    whole, rem = divmod(quotient, scale)
    return f"{whole}.{rem:0{places}d}"


def load_rulebook(path: Path | None = None) -> dict:
    """Load the synthetic E20 contractual rulebook JSON."""
    target = path or (E20_DIR / "clauses20.json")
    with target.open(encoding="utf-8") as f:
        data = json.load(f)
    if data.get("deal") != "North Quay 1" or data.get("branch") != "E20":
        raise ValueError("Rulebook must be North Quay 1 branch E20")
    return data


def load_proposals(path: Path | None = None) -> list[dict]:
    """Load proposals from CSV with strict type normalization."""
    target = path or (E20_DIR / "proposals.csv")
    rows = []
    with target.open(encoding="utf-8", newline="") as f:
        for raw in csv.DictReader(f):
            rows.append(
                {
                    "proposal_id": raw["proposal_id"].strip(),
                    "label": raw["label"].strip(),
                    "sale_type": raw["sale_type"].strip(),
                    "sale_evidence_verified": parse_bool(raw["sale_evidence_verified"]),
                    "sold_par": parse_nonneg_int(raw["sold_par"], "sold_par"),
                    "replacement_par": parse_nonneg_int(raw["replacement_par"], "replacement_par"),
                    "pre_wal": parse_nonneg_fraction(raw["pre_wal"], "pre_wal"),
                    "post_wal": parse_nonneg_fraction(raw["post_wal"], "post_wal"),
                    "pre_warf": parse_nonneg_fraction(raw["pre_warf"], "pre_warf"),
                    "post_warf": parse_nonneg_fraction(raw["post_warf"], "post_warf"),
                    "pre_oc_bp": parse_nonneg_int(raw["pre_oc_bp"], "pre_oc_bp"),
                    "post_oc_bp": parse_nonneg_int(raw["post_oc_bp"], "post_oc_bp"),
                    "claimed_wal_clause": raw["claimed_wal_clause"].strip(),
                    "claimed_warf_clause": raw["claimed_warf_clause"].strip(),
                    "claimed_oc_clause": raw["claimed_oc_clause"].strip(),
                    "consent_grantor": raw["consent_grantor"].strip(),
                    "consent_written": parse_bool(raw["consent_written"]),
                    "consent_trustee_ack": parse_bool(raw["consent_trustee_ack"]),
                    "consent_scoped_test": raw["consent_scoped_test"].strip(),
                    "consent_valid_until_utc": raw["consent_valid_until_utc"].strip(),
                    "event_of_default": parse_bool(raw["event_of_default"]),
                }
            )
    if not rows:
        raise ValueError("Proposals CSV is empty")
    return rows


def check_clause_scope(clause_id: str, test_id: str, rulebook: dict) -> tuple[bool, str | None]:
    """Verify strictly whether `clause_id` is contractually scoped to `test_id`."""
    if test_id not in VALID_TESTS:
        raise ValueError(f"Unknown test_id: {test_id!r}")
    clauses = rulebook["clauses"]
    if clause_id not in clauses:
        return False, f"SCOPE_VIOLATION:UNKNOWN_CLAUSE:{clause_id}"
    clause = clauses[clause_id]
    scoped = clause.get("scoped_tests", [])
    if test_id not in scoped:
        return False, f"SCOPE_VIOLATION:{clause_id}_NOT_SCOPED_TO_{test_id}"
    return True, None


def evaluate_consent(proposal: dict, test_id: str, rulebook: dict, as_of_dt: datetime) -> tuple[bool, list[str]]:
    """Evaluate Clause E20-CONSENT override authority and formal requirements."""
    consent_clause = rulebook["clauses"]["E20-CONSENT"]
    authorized = set(consent_clause["authorized_grantors"])
    errors: list[str] = []

    if proposal["event_of_default"] and consent_clause.get("blocked_by_event_of_default", True):
        errors.append("CONSENT_VIOLATION:EVENT_OF_DEFAULT_ACTIVE")

    grantor = proposal["consent_grantor"]
    if not grantor:
        errors.append("AUTHORITY_VIOLATION:MISSING_GRANTOR")
    elif grantor not in authorized:
        errors.append(f"AUTHORITY_VIOLATION:UNAUTHORIZED_GRANTOR:{grantor}")

    if consent_clause.get("requires_written", True) and not proposal["consent_written"]:
        errors.append("CONSENT_VIOLATION:NOT_WRITTEN")

    if consent_clause.get("requires_trustee_ack", True) and not proposal["consent_trustee_ack"]:
        errors.append("CONSENT_VIOLATION:MISSING_TRUSTEE_ACK")

    scoped_test = proposal["consent_scoped_test"]
    if scoped_test != test_id:
        errors.append(f"CONSENT_VIOLATION:WRONG_TEST_SCOPE:{scoped_test or 'NONE'}_FOR_{test_id}")

    valid_until_str = proposal["consent_valid_until_utc"]
    if not valid_until_str:
        errors.append("CONSENT_VIOLATION:MISSING_EXPIRY")
    else:
        try:
            valid_until_dt = parse_utc(valid_until_str)
            if valid_until_dt < as_of_dt:
                errors.append("CONSENT_VIOLATION:EXPIRED")
        except ValueError:
            errors.append("CONSENT_VIOLATION:INVALID_EXPIRY_TIMESTAMP")

    return (len(errors) == 0), errors


def evaluate_wal(proposal: dict, rulebook: dict, as_of_dt: datetime) -> dict:
    """Evaluate WAL test (<= 3.00 yrs) under E20-M or E20-CONSENT with strict scope checks."""
    limit = F(rulebook["tests"]["WAL"]["limit"])
    pre = proposal["pre_wal"]
    post = proposal["post_wal"]
    clause_id = proposal["claimed_wal_clause"]

    in_scope, scope_err = check_clause_scope(clause_id, "WAL", rulebook)
    if not in_scope:
        return {
            "test": "WAL",
            "passed": False,
            "outcome": "SCOPE_REJECTED",
            "clause_applied": None,
            "errors": [scope_err],
            "pre": str(pre),
            "post": str(post),
            "limit": str(limit),
        }

    pre_passes = pre <= limit
    post_passes = post <= limit

    if clause_id == "E20-M":
        if pre_passes:
            if post_passes:
                return {
                    "test": "WAL",
                    "passed": True,
                    "outcome": "SATISFIED",
                    "clause_applied": None,
                    "errors": [],
                    "pre": str(pre),
                    "post": str(post),
                    "limit": str(limit),
                }
            return {
                "test": "WAL",
                "passed": False,
                "outcome": "REJECTED_NEW_BREACH",
                "clause_applied": None,
                "errors": ["WAL_VIOLATION:NEW_BREACH_NOT_PERMITTED"],
                "pre": str(pre),
                "post": str(post),
                "limit": str(limit),
            }
        # Pre-trade WAL fails (> 3.00 yrs)
        if post_passes:
            return {
                "test": "WAL",
                "passed": True,
                "outcome": "CURED",
                "clause_applied": "E20-M(WAL)",
                "errors": [],
                "pre": str(pre),
                "post": str(post),
                "limit": str(limit),
            }
        if post <= pre:
            outcome = "MAINTAINED" if post == pre else "IMPROVED"
            return {
                "test": "WAL",
                "passed": True,
                "outcome": outcome,
                "clause_applied": "E20-M(WAL)",
                "errors": [],
                "pre": str(pre),
                "post": str(post),
                "limit": str(limit),
            }
        return {
            "test": "WAL",
            "passed": False,
            "outcome": "REJECTED_WORSENED",
            "clause_applied": None,
            "errors": ["WAL_VIOLATION:E20-M_WORSENED"],
            "pre": str(pre),
            "post": str(post),
            "limit": str(limit),
        }

    if clause_id == "E20-CONSENT":
        ok, consent_errs = evaluate_consent(proposal, "WAL", rulebook, as_of_dt)
        if ok:
            return {
                "test": "WAL",
                "passed": True,
                "outcome": "CONSENT_OVERRIDE",
                "clause_applied": "E20-CONSENT(WAL)",
                "errors": [],
                "pre": str(pre),
                "post": str(post),
                "limit": str(limit),
            }
        return {
            "test": "WAL",
            "passed": False,
            "outcome": "CONSENT_REJECTED",
            "clause_applied": None,
            "errors": consent_errs,
            "pre": str(pre),
            "post": str(post),
            "limit": str(limit),
        }

    raise ValueError(f"Unhandled WAL clause: {clause_id}")


def evaluate_warf(proposal: dict, rulebook: dict, as_of_dt: datetime) -> dict:
    """Evaluate WARF test (<= 2800) under E20-I or E20-CONSENT with strict scope checks."""
    limit = F(rulebook["tests"]["WARF"]["limit"])
    pre = proposal["pre_warf"]
    post = proposal["post_warf"]
    clause_id = proposal["claimed_warf_clause"]

    in_scope, scope_err = check_clause_scope(clause_id, "WARF", rulebook)
    if not in_scope:
        return {
            "test": "WARF",
            "passed": False,
            "outcome": "SCOPE_REJECTED",
            "clause_applied": None,
            "errors": [scope_err],
            "pre": str(pre),
            "post": str(post),
            "limit": str(limit),
        }

    pre_passes = pre <= limit
    post_passes = post <= limit

    if clause_id == "E20-I":
        if pre_passes:
            if post_passes:
                return {
                    "test": "WARF",
                    "passed": True,
                    "outcome": "SATISFIED",
                    "clause_applied": None,
                    "errors": [],
                    "pre": str(pre),
                    "post": str(post),
                    "limit": str(limit),
                }
            return {
                "test": "WARF",
                "passed": False,
                "outcome": "REJECTED_NEW_BREACH",
                "clause_applied": None,
                "errors": ["WARF_VIOLATION:NEW_BREACH_NOT_PERMITTED"],
                "pre": str(pre),
                "post": str(post),
                "limit": str(limit),
            }
        # Pre-trade WARF fails (> 2800): MUST strictly improve (post < pre)
        if post_passes:
            return {
                "test": "WARF",
                "passed": True,
                "outcome": "CURED",
                "clause_applied": "E20-I(WARF)",
                "errors": [],
                "pre": str(pre),
                "post": str(post),
                "limit": str(limit),
            }
        if post < pre:
            return {
                "test": "WARF",
                "passed": True,
                "outcome": "STRICTLY_IMPROVED",
                "clause_applied": "E20-I(WARF)",
                "errors": [],
                "pre": str(pre),
                "post": str(post),
                "limit": str(limit),
            }
        if post == pre:
            return {
                "test": "WARF",
                "passed": False,
                "outcome": "REJECTED_FLAT",
                "clause_applied": None,
                "errors": ["WARF_VIOLATION:E20-I_NOT_STRICTLY_IMPROVED"],
                "pre": str(pre),
                "post": str(post),
                "limit": str(limit),
            }
        return {
            "test": "WARF",
            "passed": False,
            "outcome": "REJECTED_WORSENED",
            "clause_applied": None,
            "errors": ["WARF_VIOLATION:E20-I_WORSENED"],
            "pre": str(pre),
            "post": str(post),
            "limit": str(limit),
        }

    if clause_id == "E20-CONSENT":
        ok, consent_errs = evaluate_consent(proposal, "WARF", rulebook, as_of_dt)
        if ok:
            return {
                "test": "WARF",
                "passed": True,
                "outcome": "CONSENT_OVERRIDE",
                "clause_applied": "E20-CONSENT(WARF)",
                "errors": [],
                "pre": str(pre),
                "post": str(post),
                "limit": str(limit),
            }
        return {
            "test": "WARF",
            "passed": False,
            "outcome": "CONSENT_REJECTED",
            "clause_applied": None,
            "errors": consent_errs,
            "pre": str(pre),
            "post": str(post),
            "limit": str(limit),
        }

    raise ValueError(f"Unhandled WARF clause: {clause_id}")


def evaluate_oc(proposal: dict, rulebook: dict, as_of_dt: datetime) -> dict:
    """Evaluate OC test (>= 11000 bp) under E20-OC, E20-CR, or E20-CONSENT."""
    limit = int(rulebook["tests"]["OC"]["limit"])
    pre = proposal["pre_oc_bp"]
    post = proposal["post_oc_bp"]
    clause_id = proposal["claimed_oc_clause"]
    sale_type = proposal["sale_type"]

    in_scope, scope_err = check_clause_scope(clause_id, "OC", rulebook)
    if not in_scope:
        errs = [scope_err]
        if clause_id == "E20-CI" and (pre < limit or post < limit):
            errs.append("OC_VIOLATION:E20-CI_CANNOT_WAIVE_OC")
        return {
            "test": "OC",
            "passed": False,
            "outcome": "SCOPE_REJECTED",
            "clause_applied": None,
            "errors": errs,
            "pre_bp": pre,
            "post_bp": post,
            "limit_bp": limit,
        }

    pre_passes = pre >= limit
    post_passes = post >= limit

    if clause_id == "E20-OC":
        if post_passes:
            return {
                "test": "OC",
                "passed": True,
                "outcome": "SATISFIED" if pre_passes else "CURED",
                "clause_applied": None,
                "errors": [],
                "pre_bp": pre,
                "post_bp": post,
                "limit_bp": limit,
            }
        err = (
            "OC_VIOLATION:NEW_BREACH_NOT_PERMITTED"
            if pre_passes
            else "OC_VIOLATION:STRICT_SATISFACTION_FAILED"
        )
        return {
            "test": "OC",
            "passed": False,
            "outcome": "REJECTED_OC_BREACH",
            "clause_applied": None,
            "errors": [err],
            "pre_bp": pre,
            "post_bp": post,
            "limit_bp": limit,
        }

    if clause_id == "E20-CR":
        errs = []
        if sale_type != "credit_risk":
            errs.append("SALE_VIOLATION:E20-CR_REQUIRES_CREDIT_RISK_SALE")
        if not proposal["sale_evidence_verified"]:
            errs.append("SALE_VIOLATION:E20-CR_UNVERIFIED_EVIDENCE")
        if errs:
            return {
                "test": "OC",
                "passed": False,
                "outcome": "REJECTED_CR_PRECONDITION",
                "clause_applied": None,
                "errors": errs,
                "pre_bp": pre,
                "post_bp": post,
                "limit_bp": limit,
            }
        if pre_passes:
            if post_passes:
                return {
                    "test": "OC",
                    "passed": True,
                    "outcome": "SATISFIED",
                    "clause_applied": None,
                    "errors": [],
                    "pre_bp": pre,
                    "post_bp": post,
                    "limit_bp": limit,
                }
            return {
                "test": "OC",
                "passed": False,
                "outcome": "REJECTED_NEW_BREACH",
                "clause_applied": None,
                "errors": ["OC_VIOLATION:NEW_BREACH_NOT_PERMITTED"],
                "pre_bp": pre,
                "post_bp": post,
                "limit_bp": limit,
            }
        # Pre-trade OC fails (< 11000 bp) under verified Credit Risk sale: must STRICTLY improve
        if post_passes:
            return {
                "test": "OC",
                "passed": True,
                "outcome": "CURED_CR",
                "clause_applied": "E20-CR(OC)",
                "errors": [],
                "pre_bp": pre,
                "post_bp": post,
                "limit_bp": limit,
            }
        if post > pre:
            return {
                "test": "OC",
                "passed": True,
                "outcome": "STRICTLY_IMPROVED_CR",
                "clause_applied": "E20-CR(OC)",
                "errors": [],
                "pre_bp": pre,
                "post_bp": post,
                "limit_bp": limit,
            }
        return {
            "test": "OC",
            "passed": False,
            "outcome": "REJECTED_CR_NOT_IMPROVED",
            "clause_applied": None,
            "errors": ["OC_VIOLATION:E20-CR_REQUIRES_STRICT_OC_IMPROVEMENT"],
            "pre_bp": pre,
            "post_bp": post,
            "limit_bp": limit,
        }

    if clause_id == "E20-CONSENT":
        ok, consent_errs = evaluate_consent(proposal, "OC", rulebook, as_of_dt)
        if ok:
            return {
                "test": "OC",
                "passed": True,
                "outcome": "CONSENT_OVERRIDE",
                "clause_applied": "E20-CONSENT(OC)",
                "errors": [],
                "pre_bp": pre,
                "post_bp": post,
                "limit_bp": limit,
            }
        return {
            "test": "OC",
            "passed": False,
            "outcome": "CONSENT_REJECTED",
            "clause_applied": None,
            "errors": consent_errs,
            "pre_bp": pre,
            "post_bp": post,
            "limit_bp": limit,
        }

    raise ValueError(f"Unhandled OC clause: {clause_id}")


def evaluate_sale_branch(proposal: dict, rulebook: dict) -> dict:
    """Evaluate proceeds-branch conditions for ordinary, credit_risk, and credit_improved sales."""
    sale_type = proposal["sale_type"]
    if sale_type not in VALID_SALE_TYPES:
        raise ValueError(f"Unknown sale_type: {sale_type!r}")

    sold_par = proposal["sold_par"]
    repl_par = proposal["replacement_par"]
    verified = proposal["sale_evidence_verified"]
    oc_limit = int(rulebook["tests"]["OC"]["limit"])

    if sale_type == "ordinary":
        if sold_par != 0:
            return {
                "sale_type": sale_type,
                "passed": False,
                "outcome": "REJECTED_INVALID_ORDINARY_PAR",
                "clause_applied": None,
                "errors": ["SALE_VIOLATION:ORDINARY_CASH_MUST_HAVE_ZERO_SOLD_PAR"],
            }
        if repl_par <= 0:
            return {
                "sale_type": sale_type,
                "passed": False,
                "outcome": "REJECTED_ZERO_REPLACEMENT",
                "clause_applied": None,
                "errors": ["SALE_VIOLATION:REPLACEMENT_PAR_MUST_BE_POSITIVE"],
            }
        return {
            "sale_type": sale_type,
            "passed": True,
            "outcome": "ORDINARY_OK",
            "clause_applied": None,
            "errors": [],
        }

    if sale_type == "credit_risk":
        errs = []
        if not verified:
            errs.append("SALE_VIOLATION:CREDIT_RISK_UNVERIFIED")
        if sold_par <= 0 or repl_par <= 0:
            errs.append("SALE_VIOLATION:INVALID_SALE_PAR")
        if errs:
            return {
                "sale_type": sale_type,
                "passed": False,
                "outcome": "REJECTED_CR_SALE",
                "clause_applied": None,
                "errors": errs,
            }
        return {
            "sale_type": sale_type,
            "passed": True,
            "outcome": "CREDIT_RISK_VERIFIED",
            "clause_applied": None,
            "errors": [],
        }

    # sale_type == "credit_improved"
    errs = []
    if not verified:
        errs.append("SALE_VIOLATION:CREDIT_IMPROVED_UNVERIFIED")
    if sold_par <= 0 or repl_par <= 0:
        errs.append("SALE_VIOLATION:INVALID_SALE_PAR")
    if sold_par > 0 and repl_par < sold_par:
        errs.append("SALE_VIOLATION:E20-CI_PAR_EROSION")
    if (
        proposal["claimed_oc_clause"] != "E20-CONSENT"
        and (proposal["pre_oc_bp"] < oc_limit or proposal["post_oc_bp"] < oc_limit)
    ):
        errs.append("OC_VIOLATION:E20-CI_CANNOT_WAIVE_OC")
    if errs:
        return {
            "sale_type": sale_type,
            "passed": False,
            "outcome": "REJECTED_CI_SALE",
            "clause_applied": None,
            "errors": errs,
        }
    return {
        "sale_type": sale_type,
        "passed": True,
        "outcome": "CREDIT_IMPROVED_PAR_MAINTAINED",
        "clause_applied": "E20-CI(PAR)",
        "errors": [],
    }


def evaluate_proposal(proposal: dict, rulebook: dict | None = None, as_of_utc: str | None = None) -> dict:
    """Deterministically evaluate a single reinvestment proposal under North Quay 1 E20."""
    rb = rulebook or load_rulebook()
    as_of_str = as_of_utc or rb["as_of_utc"]
    as_of_dt = parse_utc(as_of_str)

    wal_res = evaluate_wal(proposal, rb, as_of_dt)
    warf_res = evaluate_warf(proposal, rb, as_of_dt)
    oc_res = evaluate_oc(proposal, rb, as_of_dt)
    sale_res = evaluate_sale_branch(proposal, rb)

    clauses_applied = []
    for part in (wal_res, warf_res, oc_res, sale_res):
        if part["clause_applied"]:
            clauses_applied.append(part["clause_applied"])

    rejection_codes = []
    for part in (wal_res, warf_res, oc_res, sale_res):
        for err in part["errors"]:
            if err not in rejection_codes:
                rejection_codes.append(err)

    all_passed = wal_res["passed"] and warf_res["passed"] and oc_res["passed"] and sale_res["passed"]
    decision = "PERMIT" if all_passed else "REJECT"

    return {
        "proposal_id": proposal["proposal_id"],
        "label": proposal["label"],
        "as_of_utc": as_of_str,
        "decision": decision,
        "wal": wal_res,
        "warf": warf_res,
        "oc": oc_res,
        "sale": sale_res,
        "clauses_applied": clauses_applied,
        "rejection_codes": rejection_codes,
    }


def run_all() -> dict:
    """Evaluate all E20 proposals and build summary packet."""
    rb = load_rulebook()
    proposals = load_proposals()
    results = [evaluate_proposal(p, rb) for p in proposals]
    permitted = [r["proposal_id"] for r in results if r["decision"] == "PERMIT"]
    rejected = [r["proposal_id"] for r in results if r["decision"] == "REJECT"]
    return {
        "deal": rb["deal"],
        "branch": rb["branch"],
        "as_of_utc": rb["as_of_utc"],
        "manager": rb["manager"],
        "trustee": rb["trustee"],
        "total_proposals": len(results),
        "permitted_count": len(permitted),
        "rejected_count": len(rejected),
        "permitted_ids": permitted,
        "rejected_ids": rejected,
        "results": results,
    }


def write_evidence() -> tuple[Path, Path]:
    """Write evidence/exceptions20.json and evidence/e20-key.csv deterministically."""
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    summary = run_all()

    json_path = EVIDENCE_DIR / "exceptions20.json"
    json_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")

    csv_path = EVIDENCE_DIR / "e20-key.csv"
    fieldnames = [
        "proposal_id",
        "decision",
        "wal_outcome",
        "warf_outcome",
        "oc_outcome",
        "sale_outcome",
        "clauses_applied",
        "rejection_codes",
    ]
    with csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for r in summary["results"]:
            writer.writerow(
                {
                    "proposal_id": r["proposal_id"],
                    "decision": r["decision"],
                    "wal_outcome": r["wal"]["outcome"],
                    "warf_outcome": r["warf"]["outcome"],
                    "oc_outcome": r["oc"]["outcome"],
                    "sale_outcome": r["sale"]["outcome"],
                    "clauses_applied": ";".join(r["clauses_applied"]),
                    "rejection_codes": ";".join(r["rejection_codes"]),
                }
            )
    return json_path, csv_path


if __name__ == "__main__":
    print(json.dumps(run_all(), indent=2))
