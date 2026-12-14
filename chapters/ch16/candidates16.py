"""Chapter 16 deterministic candidate universe freezer and SQLite deduplication audit.

North Quay 1 (branch C16, noon UTC 19 April 2027). Standard-library Python only.
Exact integer / Fraction arithmetic. Handles:
  - Duplicate facility IDs from two dealers (keep freshest verified quote or block conflicting prices)
  - Stale / expired quotes (strict exclusive expiry: live iff freeze_utc < expires_utc)
  - Withdrawn / no-longer-offered facilities (including dealer withdrawal superseding prior firm quote)
  - Invalid lot sizes (offered par must be a positive whole multiple of USD 250,000)
  - Missing borrower / obligor group mapping (refer, never drop silently)
  - Canonical SHA-256 frozen choice-set hash and full audit ledger hash
  - Normalised SQLite DDL + parameterised deduplication audit query
"""
from __future__ import annotations

import csv
import hashlib
import json
import sqlite3
import sys
from datetime import datetime, timezone
from fractions import Fraction as F
from pathlib import Path
from typing import Any

DEAL_ID = "NQ1"
BRANCH = "C16"
FREEZE_UTC = "2027-04-19T12:00:00Z"
LOT_INCREMENT_USD = 250_000
REQUIRED_CURRENCY = "USD"
PRICE_CONFLICT_TOLERANCE_BP = 0

ALLOWED_STATUSES = frozenset({"FIRM", "WITHDRAWN"})
ALLOWED_VERIFIED = frozenset({"Y", "N"})

RAW_QUOTE_COLUMNS = (
    "quote_id",
    "facility_id",
    "dealer_id",
    "borrower_id",
    "currency",
    "offered_par_usd",
    "min_lot_usd",
    "clean_price_bp",
    "spread_bp",
    "status",
    "verified",
    "quoted_utc",
    "known_utc",
    "expires_utc",
)

RELATIONSHIP_COLUMNS = (
    "borrower_id",
    "borrower_name",
    "obligor_group_id",
    "obligor_group_name",
    "sector",
    "sponsor_id",
    "parent_entity",
    "mapping_status",
    "verified_utc",
)

SCHEMA_DDL = """
PRAGMA foreign_keys = ON;

CREATE TABLE obligor_relationships (
    borrower_id         TEXT PRIMARY KEY,
    borrower_name       TEXT NOT NULL,
    obligor_group_id    TEXT NOT NULL,
    obligor_group_name  TEXT NOT NULL,
    sector              TEXT NOT NULL,
    sponsor_id          TEXT NOT NULL,
    parent_entity       TEXT NOT NULL,
    mapping_status      TEXT NOT NULL CHECK (mapping_status IN ('VERIFIED', 'PENDING', 'UNVERIFIED')),
    verified_utc        TEXT NOT NULL
);

CREATE TABLE raw_quotes (
    quote_id            TEXT PRIMARY KEY,
    facility_id         TEXT NOT NULL,
    dealer_id           TEXT NOT NULL,
    borrower_id         TEXT NOT NULL,
    currency            TEXT NOT NULL,
    offered_par_usd     INTEGER NOT NULL CHECK (offered_par_usd > 0),
    min_lot_usd         INTEGER NOT NULL CHECK (min_lot_usd > 0),
    clean_price_bp      INTEGER NOT NULL CHECK (clean_price_bp > 0 AND clean_price_bp <= 20000),
    spread_bp           INTEGER NOT NULL CHECK (spread_bp >= 0),
    status              TEXT NOT NULL CHECK (status IN ('FIRM', 'WITHDRAWN')),
    verified            TEXT NOT NULL CHECK (verified IN ('Y', 'N')),
    quoted_utc          TEXT NOT NULL,
    known_utc           TEXT NOT NULL,
    expires_utc         TEXT NOT NULL,
    CHECK (quoted_utc <= known_utc)
);

CREATE TABLE frozen_candidates (
    deal_id             TEXT NOT NULL,
    branch              TEXT NOT NULL,
    freeze_utc          TEXT NOT NULL,
    facility_id         TEXT PRIMARY KEY,
    quote_id            TEXT NOT NULL UNIQUE REFERENCES raw_quotes(quote_id),
    dealer_id           TEXT NOT NULL,
    borrower_id         TEXT NOT NULL REFERENCES obligor_relationships(borrower_id),
    obligor_group_id    TEXT NOT NULL,
    sector              TEXT NOT NULL,
    currency            TEXT NOT NULL,
    offered_par_usd     INTEGER NOT NULL,
    lots                INTEGER NOT NULL,
    clean_price_bp      INTEGER NOT NULL,
    spread_bp           INTEGER NOT NULL,
    clean_cost_usd      TEXT NOT NULL,
    quoted_utc          TEXT NOT NULL,
    expires_utc         TEXT NOT NULL
);

CREATE TABLE quote_audit (
    quote_id            TEXT PRIMARY KEY REFERENCES raw_quotes(quote_id),
    facility_id         TEXT NOT NULL,
    dealer_id           TEXT NOT NULL,
    borrower_id         TEXT NOT NULL,
    obligor_group_id    TEXT NOT NULL,
    disposition         TEXT NOT NULL CHECK (disposition IN ('ACCEPT', 'REFER', 'REJECT')),
    reason_code         TEXT NOT NULL
);
"""

DEDUP_AUDIT_SQL = """
WITH dealer_ranked AS (
    SELECT
        q.*,
        CASE
            WHEN q.known_utc > :freeze_utc THEN NULL
            ELSE ROW_NUMBER() OVER (
                PARTITION BY q.facility_id, q.dealer_id
                ORDER BY q.quoted_utc DESC, q.known_utc DESC, q.quote_id DESC
            )
        END AS rn_dealer,
        CASE
            WHEN q.known_utc > :freeze_utc THEN NULL
            ELSE FIRST_VALUE(q.status) OVER (
                PARTITION BY q.facility_id, q.dealer_id
                ORDER BY q.quoted_utc DESC, q.known_utc DESC, q.quote_id DESC
            )
        END AS dealer_latest_status
    FROM raw_quotes q
),
stage2 AS (
    SELECT
        d.*,
        CASE
            WHEN d.known_utc > :freeze_utc THEN 'REJECT_FUTURE_KNOWN'
            WHEN d.dealer_latest_status = 'WITHDRAWN' THEN 'REJECT_WITHDRAWN'
            WHEN d.rn_dealer > 1 THEN 'REJECT_DEALER_SUPERSEDED'
            WHEN d.verified <> 'Y' THEN 'REJECT_UNVERIFIED'
            WHEN d.currency <> :required_currency THEN 'REJECT_WRONG_CURRENCY'
            WHEN d.expires_utc <= :freeze_utc THEN 'REJECT_STALE_EXPIRED'
            WHEN d.offered_par_usd <= 0
              OR (d.offered_par_usd % :lot_size) <> 0
              OR d.min_lot_usd <> :lot_size
              OR d.offered_par_usd < d.min_lot_usd THEN 'REJECT_INVALID_LOT_SIZE'
            ELSE 'STAGE2_PASS'
        END AS stage2_status
    FROM dealer_ranked d
),
facility_dedup AS (
    SELECT
        s.*,
        CASE
            WHEN s.stage2_status = 'STAGE2_PASS' THEN
                COUNT(*) OVER (
                    PARTITION BY s.facility_id, s.stage2_status
                )
            ELSE 0
        END AS live_dealer_count,
        CASE
            WHEN s.stage2_status = 'STAGE2_PASS' THEN
                MIN(s.clean_price_bp) OVER (
                    PARTITION BY s.facility_id, s.stage2_status
                )
            ELSE NULL
        END AS min_price_bp,
        CASE
            WHEN s.stage2_status = 'STAGE2_PASS' THEN
                MAX(s.clean_price_bp) OVER (
                    PARTITION BY s.facility_id, s.stage2_status
                )
            ELSE NULL
        END AS max_price_bp,
        CASE
            WHEN s.stage2_status = 'STAGE2_PASS' THEN
                ROW_NUMBER() OVER (
                    PARTITION BY s.facility_id, s.stage2_status
                    ORDER BY s.quoted_utc DESC, s.known_utc DESC, s.quote_id ASC
                )
            ELSE NULL
        END AS rn_fresh
    FROM stage2 s
),
classified AS (
    SELECT
        f.quote_id,
        f.facility_id,
        f.dealer_id,
        f.borrower_id,
        COALESCE(
            CASE
                WHEN r.borrower_id IS NOT NULL
                 AND r.mapping_status = 'VERIFIED'
                 AND r.verified_utc <= :freeze_utc
                 AND TRIM(r.obligor_group_id) <> ''
                THEN r.obligor_group_id
                ELSE ''
            END,
            ''
        ) AS obligor_group_id,
        f.offered_par_usd,
        f.clean_price_bp,
        f.spread_bp,
        f.quoted_utc,
        f.expires_utc,
        f.live_dealer_count,
        f.min_price_bp,
        f.max_price_bp,
        CASE
            WHEN f.stage2_status <> 'STAGE2_PASS' THEN f.stage2_status
            WHEN f.live_dealer_count > 1
             AND (f.max_price_bp - f.min_price_bp) > :price_conflict_tol_bp
                THEN 'REJECT_DUPLICATE_PRICE_CONFLICT'
            WHEN f.live_dealer_count > 1 AND f.rn_fresh > 1
                THEN 'REJECT_DUPLICATE_SUPERSEDED'
            WHEN r.borrower_id IS NULL
              OR r.mapping_status <> 'VERIFIED'
              OR r.verified_utc > :freeze_utc
              OR TRIM(COALESCE(r.obligor_group_id, '')) = ''
                THEN 'REFER_UNMAPPED_OBLIGOR'
            ELSE 'ACCEPT'
        END AS reason_code
    FROM facility_dedup f
    LEFT JOIN obligor_relationships r
           ON f.borrower_id = r.borrower_id
)
SELECT
    quote_id,
    facility_id,
    dealer_id,
    borrower_id,
    obligor_group_id,
    offered_par_usd,
    clean_price_bp,
    spread_bp,
    quoted_utc,
    expires_utc,
    live_dealer_count,
    min_price_bp,
    max_price_bp,
    CASE
        WHEN reason_code = 'ACCEPT' THEN 'ACCEPT'
        WHEN reason_code LIKE 'REFER_%' THEN 'REFER'
        ELSE 'REJECT'
    END AS disposition,
    reason_code
FROM classified
ORDER BY quote_id ASC;
"""


def parse_utc(ts: str, field_name: str = "timestamp") -> str:
    """Validate strict ISO-8601 UTC timestamp YYYY-MM-DDTHH:MM:SSZ."""
    if not isinstance(ts, str) or len(ts) != 20 or not ts.endswith("Z"):
        raise ValueError(f"invalid UTC timestamp for {field_name}: {ts!r}")
    try:
        dt = datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError as exc:
        raise ValueError(f"invalid UTC timestamp for {field_name}: {ts!r}") from exc
    canonical = dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    if canonical != ts:
        raise ValueError(f"non-canonical UTC timestamp for {field_name}: {ts!r}")
    return canonical


def _parse_int(val: Any, field_name: str, *, allow_zero: bool = False) -> int:
    if isinstance(val, bool):
        raise ValueError(f"boolean not allowed for {field_name}")
    if isinstance(val, int):
        out = val
    elif isinstance(val, str) and val.isascii() and val.isdigit():
        out = int(val)
    else:
        raise ValueError(f"invalid integer for {field_name}: {val!r}")
    if allow_zero:
        if out < 0:
            raise ValueError(f"negative value for {field_name}: {out}")
    else:
        if out <= 0:
            raise ValueError(f"non-positive value for {field_name}: {out}")
    return out


def _clean_cost_fraction(par_usd: int, clean_price_bp: int) -> F:
    return F(par_usd * clean_price_bp, 10_000)


def _format_usd(amount: F) -> str:
    cents = amount * 100
    if cents.denominator == 1:
        total_cents = cents.numerator
        dollars, rem = divmod(total_cents, 100)
        return f"{dollars}.{rem:02d}"
    return f"{float(amount):.2f}"


def load_fixtures(folder: str | Path | None = None) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """Load raw_quotes.csv and relationships.csv from lab/c16/."""
    root = Path(folder) if folder is not None else Path(__file__).resolve().parent / "c16"
    with (root / "raw_quotes.csv").open(newline="", encoding="utf-8") as f:
        raw_quotes = list(csv.DictReader(f))
    with (root / "relationships.csv").open(newline="", encoding="utf-8") as f:
        relationships = list(csv.DictReader(f))
    return raw_quotes, relationships


def validate_inputs(
    raw_quotes: list[dict[str, Any]],
    relationships: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, dict[str, str]]]:
    """Validate schemas, types, primary keys, and causal timestamps."""
    seen_quotes: set[str] = set()
    clean_quotes: list[dict[str, Any]] = []
    for row in raw_quotes:
        if set(row.keys()) != set(RAW_QUOTE_COLUMNS):
            raise ValueError(f"raw_quotes schema mismatch: {sorted(row.keys())}")
        qid = str(row["quote_id"]).strip()
        fid = str(row["facility_id"]).strip()
        did = str(row["dealer_id"]).strip()
        bid = str(row["borrower_id"]).strip()
        ccy = str(row["currency"]).strip()
        if not all((qid, fid, did, bid, ccy)):
            raise ValueError(f"blank key field in quote: {row!r}")
        if qid in seen_quotes:
            raise ValueError(f"duplicate quote_id: {qid}")
        seen_quotes.add(qid)

        par = _parse_int(row["offered_par_usd"], "offered_par_usd")
        min_lot = _parse_int(row["min_lot_usd"], "min_lot_usd")
        price_bp = _parse_int(row["clean_price_bp"], "clean_price_bp")
        if price_bp > 20_000:
            raise ValueError(f"clean_price_bp out of range: {price_bp}")
        spread_bp = _parse_int(row["spread_bp"], "spread_bp", allow_zero=True)

        status = str(row["status"]).strip()
        if status not in ALLOWED_STATUSES:
            raise ValueError(f"invalid quote status: {status!r}")
        verified = str(row["verified"]).strip()
        if verified not in ALLOWED_VERIFIED:
            raise ValueError(f"invalid verified flag: {verified!r}")

        quoted_utc = parse_utc(str(row["quoted_utc"]).strip(), "quoted_utc")
        known_utc = parse_utc(str(row["known_utc"]).strip(), "known_utc")
        expires_utc = parse_utc(str(row["expires_utc"]).strip(), "expires_utc")
        if quoted_utc > known_utc:
            raise ValueError(f"premature quote {qid}: quoted_utc {quoted_utc} > known_utc {known_utc}")

        clean_quotes.append(
            {
                "quote_id": qid,
                "facility_id": fid,
                "dealer_id": did,
                "borrower_id": bid,
                "currency": ccy,
                "offered_par_usd": par,
                "min_lot_usd": min_lot,
                "clean_price_bp": price_bp,
                "spread_bp": spread_bp,
                "status": status,
                "verified": verified,
                "quoted_utc": quoted_utc,
                "known_utc": known_utc,
                "expires_utc": expires_utc,
            }
        )

    rel_map: dict[str, dict[str, str]] = {}
    for row in relationships:
        if set(row.keys()) != set(RELATIONSHIP_COLUMNS):
            raise ValueError(f"relationships schema mismatch: {sorted(row.keys())}")
        bid = str(row["borrower_id"]).strip()
        if not bid:
            raise ValueError("blank borrower_id in relationships")
        if bid in rel_map:
            raise ValueError(f"duplicate borrower_id in relationships: {bid}")
        status = str(row["mapping_status"]).strip()
        if status not in {"VERIFIED", "PENDING", "UNVERIFIED"}:
            raise ValueError(f"invalid mapping_status for {bid}: {status!r}")
        verified_utc = parse_utc(str(row["verified_utc"]).strip(), "verified_utc")
        rel_map[bid] = {
            "borrower_id": bid,
            "borrower_name": str(row["borrower_name"]).strip(),
            "obligor_group_id": str(row["obligor_group_id"]).strip(),
            "obligor_group_name": str(row["obligor_group_name"]).strip(),
            "sector": str(row["sector"]).strip(),
            "sponsor_id": str(row["sponsor_id"]).strip(),
            "parent_entity": str(row["parent_entity"]).strip(),
            "mapping_status": status,
            "verified_utc": verified_utc,
        }
    return clean_quotes, rel_map


def canonical_sha256(payload: Any) -> str:
    """Compute deterministic SHA-256 hex digest over canonical UTF-8 JSON."""
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def freeze_universe(
    raw_quotes: list[dict[str, Any]] | None = None,
    relationships: list[dict[str, Any]] | None = None,
    *,
    freeze_utc: str = FREEZE_UTC,
    lot_increment_usd: int = LOT_INCREMENT_USD,
    required_currency: str = REQUIRED_CURRENCY,
    price_conflict_tolerance_bp: int = PRICE_CONFLICT_TOLERANCE_BP,
) -> dict[str, Any]:
    """Deterministically deduplicate, filter, enrich, and SHA-256 freeze the C16 candidate universe."""
    freeze_ts = parse_utc(freeze_utc, "freeze_utc")
    lot_inc = _parse_int(lot_increment_usd, "lot_increment_usd")
    tol_bp = _parse_int(price_conflict_tolerance_bp, "price_conflict_tolerance_bp", allow_zero=True)
    if not isinstance(required_currency, str) or not required_currency.strip():
        raise ValueError("required_currency must be a non-empty string")
    req_ccy = required_currency.strip()

    if raw_quotes is None or relationships is None:
        loaded_q, loaded_r = load_fixtures()
        if raw_quotes is None:
            raw_quotes = loaded_q
        if relationships is None:
            relationships = loaded_r

    quotes, rel_map = validate_inputs(raw_quotes, relationships)

    audit_by_qid: dict[str, dict[str, Any]] = {}
    visible_by_fd: dict[tuple[str, str], list[dict[str, Any]]] = {}

    def _record(q: dict[str, Any], disposition: str, reason_code: str, detail: str, rel: dict[str, str] | None = None) -> None:
        cost = _clean_cost_fraction(q["offered_par_usd"], q["clean_price_bp"])
        lots = q["offered_par_usd"] // lot_inc if (q["offered_par_usd"] % lot_inc == 0) else 0
        rec = {
            "quote_id": q["quote_id"],
            "facility_id": q["facility_id"],
            "dealer_id": q["dealer_id"],
            "borrower_id": q["borrower_id"],
            "borrower_name": rel["borrower_name"] if rel else "",
            "obligor_group_id": rel["obligor_group_id"] if rel else "",
            "obligor_group_name": rel["obligor_group_name"] if rel else "",
            "sector": rel["sector"] if rel else "",
            "sponsor_id": rel["sponsor_id"] if rel else "",
            "parent_entity": rel["parent_entity"] if rel else "",
            "currency": q["currency"],
            "offered_par_usd": q["offered_par_usd"],
            "min_lot_usd": q["min_lot_usd"],
            "lots": lots,
            "clean_price_bp": q["clean_price_bp"],
            "clean_price_pct": f"{q['clean_price_bp'] / 100:.2f}",
            "spread_bp": q["spread_bp"],
            "clean_cost_usd": _format_usd(cost),
            "clean_cost_exact": str(cost),
            "status": q["status"],
            "verified": q["verified"],
            "quoted_utc": q["quoted_utc"],
            "known_utc": q["known_utc"],
            "expires_utc": q["expires_utc"],
            "disposition": disposition,
            "reason_code": reason_code,
            "detail": detail,
        }
        audit_by_qid[q["quote_id"]] = rec

    def _valid_rel(borrower_id: str) -> dict[str, str] | None:
        rel = rel_map.get(borrower_id)
        if rel is None:
            return None
        if rel["mapping_status"] != "VERIFIED":
            return None
        if rel["verified_utc"] > freeze_ts:
            return None
        if not rel["obligor_group_id"]:
            return None
        return rel

    # Stage 0: Point-in-time visibility filter
    for q in quotes:
        if q["known_utc"] > freeze_ts:
            _record(
                q,
                "REJECT",
                "REJECT_FUTURE_KNOWN",
                f"Quote known_utc {q['known_utc']} is after freeze cutoff {freeze_ts}.",
                _valid_rel(q["borrower_id"]),
            )
        else:
            visible_by_fd.setdefault((q["facility_id"], q["dealer_id"]), []).append(q)

    # Stage 1 & 2: Per-dealer latest state (withdrawal / dealer supersession) + single-quote checks
    stage2_survivors: dict[str, list[dict[str, Any]]] = {}
    for (fid, did), dquotes in sorted(visible_by_fd.items()):
        ordered = sorted(
            dquotes,
            key=lambda x: (x["quoted_utc"], x["known_utc"], x["quote_id"]),
            reverse=True,
        )
        latest = ordered[0]
        if latest["status"] == "WITHDRAWN":
            for q in ordered:
                detail = (
                    f"Dealer {did} withdrew facility {fid} at {latest['quoted_utc']}."
                    if q["quote_id"] == latest["quote_id"]
                    else f"Prior firm quote from {did} superseded by withdrawal {latest['quote_id']} at {latest['quoted_utc']}."
                )
                _record(q, "REJECT", "REJECT_WITHDRAWN", detail, _valid_rel(q["borrower_id"]))
            continue

        for older in ordered[1:]:
            _record(
                older,
                "REJECT",
                "REJECT_DEALER_SUPERSEDED",
                f"Superseded by fresher quote {latest['quote_id']} from same dealer {did} at {latest['quoted_utc']}.",
                _valid_rel(older["borrower_id"]),
            )

        # Stage 2 single-quote checks on dealer's latest FIRM quote
        rel_preview = _valid_rel(latest["borrower_id"])
        if latest["verified"] != "Y":
            _record(latest, "REJECT", "REJECT_UNVERIFIED", "Quote is not dealer-verified (verified != Y).", rel_preview)
        elif latest["currency"] != req_ccy:
            _record(
                latest,
                "REJECT",
                "REJECT_WRONG_CURRENCY",
                f"Currency {latest['currency']} does not match required {req_ccy}.",
                rel_preview,
            )
        elif latest["expires_utc"] <= freeze_ts:
            _record(
                latest,
                "REJECT",
                "REJECT_STALE_EXPIRED",
                f"Quote expires_utc {latest['expires_utc']} is at or before exclusive freeze cutoff {freeze_ts}.",
                rel_preview,
            )
        elif (
            latest["offered_par_usd"] <= 0
            or latest["offered_par_usd"] % lot_inc != 0
            or latest["min_lot_usd"] != lot_inc
            or latest["offered_par_usd"] < latest["min_lot_usd"]
        ):
            _record(
                latest,
                "REJECT",
                "REJECT_INVALID_LOT_SIZE",
                f"Offered par {latest['offered_par_usd']} (min lot {latest['min_lot_usd']}) violates USD {lot_inc} whole-lot increment.",
                rel_preview,
            )
        else:
            stage2_survivors.setdefault(fid, []).append(latest)

    # Stage 3: Cross-dealer facility deduplication or conflict blocking
    stage3_survivors: list[dict[str, Any]] = []
    for fid, fquotes in sorted(stage2_survivors.items()):
        if len(fquotes) == 1:
            stage3_survivors.append(fquotes[0])
            continue
        prices = [q["clean_price_bp"] for q in fquotes]
        min_p, max_p = min(prices), max(prices)
        if (max_p - min_p) > tol_bp:
            dealers_desc = ", ".join(
                f"{q['dealer_id']}@{q['clean_price_bp']}bp"
                for q in sorted(fquotes, key=lambda x: x["quote_id"])
            )
            for q in fquotes:
                _record(
                    q,
                    "REJECT",
                    "REJECT_DUPLICATE_PRICE_CONFLICT",
                    f"Conflicting live verified prices across dealers ({dealers_desc}; diff {max_p - min_p}bp > {tol_bp}bp). Blocked.",
                    _valid_rel(q["borrower_id"]),
                )
        else:
            # Keep freshest verified quote: quoted_utc DESC, known_utc DESC, quote_id ASC
            ranked = sorted(
                fquotes,
                key=lambda x: (-int(datetime.strptime(x["quoted_utc"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()),
                               -int(datetime.strptime(x["known_utc"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()),
                               x["quote_id"]),
            )
            winner = ranked[0]
            stage3_survivors.append(winner)
            for loser in ranked[1:]:
                _record(
                    loser,
                    "REJECT",
                    "REJECT_DUPLICATE_SUPERSEDED",
                    f"Duplicate facility {fid} at matching price {loser['clean_price_bp']}bp superseded by fresher verified quote {winner['quote_id']} ({winner['dealer_id']} at {winner['quoted_utc']}).",
                    _valid_rel(loser["borrower_id"]),
                )

    # Stage 4: Borrower / obligor group relationship check (refer, never drop silently)
    for q in stage3_survivors:
        rel = _valid_rel(q["borrower_id"])
        if rel is None:
            raw_rel = rel_map.get(q["borrower_id"])
            if raw_rel is None:
                detail = f"Borrower {q['borrower_id']} absent from relationships registry; referred (never silently dropped)."
            elif not raw_rel["obligor_group_id"]:
                detail = f"Borrower {q['borrower_id']} has blank obligor_group_id; referred for entity resolution."
            elif raw_rel["mapping_status"] != "VERIFIED":
                detail = f"Borrower {q['borrower_id']} mapping_status is {raw_rel['mapping_status']}; referred."
            else:
                detail = f"Borrower {q['borrower_id']} mapping verified_utc {raw_rel['verified_utc']} > freeze_utc {freeze_ts}; referred."
            _record(q, "REFER", "REFER_UNMAPPED_OBLIGOR", detail, None)
        else:
            _record(
                q,
                "ACCEPT",
                "ACCEPT",
                f"Verified live quote mapped to obligor group {rel['obligor_group_id']} ({rel['obligor_group_name']}).",
                rel,
            )

    all_quotes = [audit_by_qid[k] for k in sorted(audit_by_qid)]
    accepted = sorted((r for r in all_quotes if r["disposition"] == "ACCEPT"), key=lambda x: x["facility_id"])
    referred = sorted((r for r in all_quotes if r["disposition"] == "REFER"), key=lambda x: x["facility_id"])
    rejected = sorted(
        (r for r in all_quotes if r["disposition"] == "REJECT"),
        key=lambda x: (x["facility_id"], x["quote_id"]),
    )

    # Canonical frozen choice-set payload (strictly independent of CSV row ordering & rejected noise)
    canonical_accepted = [
        {
            "facility_id": r["facility_id"],
            "quote_id": r["quote_id"],
            "dealer_id": r["dealer_id"],
            "borrower_id": r["borrower_id"],
            "obligor_group_id": r["obligor_group_id"],
            "sector": r["sector"],
            "currency": r["currency"],
            "offered_par_usd": r["offered_par_usd"],
            "lots": r["lots"],
            "clean_price_bp": r["clean_price_bp"],
            "spread_bp": r["spread_bp"],
            "clean_cost_usd": r["clean_cost_usd"],
            "quoted_utc": r["quoted_utc"],
            "expires_utc": r["expires_utc"],
        }
        for r in accepted
    ]

    choice_set_envelope = {
        "deal_id": DEAL_ID,
        "branch": BRANCH,
        "freeze_utc": freeze_ts,
        "lot_increment_usd": lot_inc,
        "required_currency": req_ccy,
        "accepted": canonical_accepted,
    }
    frozen_hash = canonical_sha256(choice_set_envelope)

    audit_envelope = {
        "deal_id": DEAL_ID,
        "branch": BRANCH,
        "freeze_utc": freeze_ts,
        "accepted": canonical_accepted,
        "referred": [
            {
                "facility_id": r["facility_id"],
                "quote_id": r["quote_id"],
                "dealer_id": r["dealer_id"],
                "borrower_id": r["borrower_id"],
                "offered_par_usd": r["offered_par_usd"],
                "clean_price_bp": r["clean_price_bp"],
                "reason_code": r["reason_code"],
            }
            for r in referred
        ],
        "rejected": [
            {
                "facility_id": r["facility_id"],
                "quote_id": r["quote_id"],
                "dealer_id": r["dealer_id"],
                "borrower_id": r["borrower_id"],
                "offered_par_usd": r["offered_par_usd"],
                "clean_price_bp": r["clean_price_bp"],
                "reason_code": r["reason_code"],
            }
            for r in rejected
        ],
    }
    audit_hash = canonical_sha256(audit_envelope)

    # Obligor group roll-up over accepted choice set
    og_rollup: dict[str, dict[str, Any]] = {}
    for r in accepted:
        og = r["obligor_group_id"]
        entry = og_rollup.setdefault(
            og,
            {
                "obligor_group_id": og,
                "obligor_group_name": r["obligor_group_name"],
                "sector": r["sector"],
                "facilities": [],
                "borrowers": [],
                "total_offered_par_usd": 0,
                "total_lots": 0,
                "total_clean_cost_exact": F(0),
            },
        )
        entry["facilities"].append(r["facility_id"])
        entry["borrowers"].append(r["borrower_id"])
        entry["total_offered_par_usd"] += r["offered_par_usd"]
        entry["total_lots"] += r["lots"]
        entry["total_clean_cost_exact"] += F(r["clean_cost_exact"])

    obligor_groups = []
    for og in sorted(og_rollup):
        e = og_rollup[og]
        obligor_groups.append(
            {
                "obligor_group_id": e["obligor_group_id"],
                "obligor_group_name": e["obligor_group_name"],
                "sector": e["sector"],
                "facilities": sorted(e["facilities"]),
                "borrowers": sorted(set(e["borrowers"])),
                "total_offered_par_usd": e["total_offered_par_usd"],
                "total_lots": e["total_lots"],
                "total_clean_cost_usd": _format_usd(e["total_clean_cost_exact"]),
            }
        )

    total_acc_par = sum(r["offered_par_usd"] for r in accepted)
    total_acc_lots = sum(r["lots"] for r in accepted)
    total_acc_cost = sum((F(r["clean_cost_exact"]) for r in accepted), F(0))
    total_ref_par = sum(r["offered_par_usd"] for r in referred)
    wa_price_bp = (total_acc_cost * 10_000 / total_acc_par) if total_acc_par > 0 else F(0)
    wa_spread_bp = (
        F(sum(r["offered_par_usd"] * r["spread_bp"] for r in accepted), total_acc_par)
        if total_acc_par > 0
        else F(0)
    )

    distinct_facilities = sorted({q["facility_id"] for q in quotes})
    accepted_fids = sorted({r["facility_id"] for r in accepted})
    referred_fids = sorted({r["facility_id"] for r in referred})
    fully_rejected_fids = sorted(set(distinct_facilities) - set(accepted_fids) - set(referred_fids))

    reason_counts: dict[str, int] = {}
    for r in all_quotes:
        reason_counts[r["reason_code"]] = reason_counts.get(r["reason_code"], 0) + 1

    return {
        "metadata": {
            "deal_id": DEAL_ID,
            "branch": BRANCH,
            "freeze_utc": freeze_ts,
            "lot_increment_usd": lot_inc,
            "required_currency": req_ccy,
            "price_conflict_tolerance_bp": tol_bp,
        },
        "frozen_choice_set_hash": frozen_hash,
        "audit_ledger_hash": audit_hash,
        "summary": {
            "total_raw_quotes": len(quotes),
            "accepted_quotes": len(accepted),
            "referred_quotes": len(referred),
            "rejected_quotes": len(rejected),
            "quote_conservation_ok": (len(accepted) + len(referred) + len(rejected) == len(quotes)),
            "distinct_facilities": len(distinct_facilities),
            "accepted_facilities": accepted_fids,
            "referred_facilities": referred_fids,
            "fully_rejected_facilities": fully_rejected_fids,
            "facility_conservation_ok": (
                len(accepted_fids) + len(referred_fids) + len(fully_rejected_fids) == len(distinct_facilities)
            ),
            "distinct_accepted_obligor_groups": len(obligor_groups),
            "accepted_total_par_usd": total_acc_par,
            "accepted_total_lots": total_acc_lots,
            "accepted_total_clean_cost_usd": _format_usd(total_acc_cost),
            "accepted_total_clean_cost_exact": str(total_acc_cost),
            "accepted_wa_clean_price_bp_exact": str(wa_price_bp),
            "accepted_wa_clean_price_bp": round(float(wa_price_bp), 4),
            "accepted_wa_spread_bp_exact": str(wa_spread_bp),
            "accepted_wa_spread_bp": round(float(wa_spread_bp), 4),
            "referred_total_par_usd": total_ref_par,
            "reason_counts": dict(sorted(reason_counts.items())),
        },
        "obligor_group_summary": obligor_groups,
        "accepted": accepted,
        "referred": referred,
        "rejected": rejected,
        "all_quotes": all_quotes,
    }


def run_sqlite_audit(
    raw_quotes: list[dict[str, Any]] | None = None,
    relationships: list[dict[str, Any]] | None = None,
    *,
    freeze_utc: str = FREEZE_UTC,
    lot_increment_usd: int = LOT_INCREMENT_USD,
    required_currency: str = REQUIRED_CURRENCY,
    price_conflict_tolerance_bp: int = PRICE_CONFLICT_TOLERANCE_BP,
) -> dict[str, Any]:
    """Load validated C16 tables into SQLite, run parameterised DEDUP_AUDIT_SQL, and populate frozen tables."""
    freeze_ts = parse_utc(freeze_utc, "freeze_utc")
    lot_inc = _parse_int(lot_increment_usd, "lot_increment_usd")
    tol_bp = _parse_int(price_conflict_tolerance_bp, "price_conflict_tolerance_bp", allow_zero=True)

    if raw_quotes is None or relationships is None:
        loaded_q, loaded_r = load_fixtures()
        if raw_quotes is None:
            raw_quotes = loaded_q
        if relationships is None:
            relationships = loaded_r

    quotes, rel_map = validate_inputs(raw_quotes, relationships)

    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    try:
        conn.executescript(SCHEMA_DDL)
        conn.executemany(
            """
            INSERT INTO obligor_relationships (
                borrower_id, borrower_name, obligor_group_id, obligor_group_name,
                sector, sponsor_id, parent_entity, mapping_status, verified_utc
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    r["borrower_id"],
                    r["borrower_name"],
                    r["obligor_group_id"],
                    r["obligor_group_name"],
                    r["sector"],
                    r["sponsor_id"],
                    r["parent_entity"],
                    r["mapping_status"],
                    r["verified_utc"],
                )
                for r in rel_map.values()
            ],
        )
        conn.executemany(
            """
            INSERT INTO raw_quotes (
                quote_id, facility_id, dealer_id, borrower_id, currency,
                offered_par_usd, min_lot_usd, clean_price_bp, spread_bp,
                status, verified, quoted_utc, known_utc, expires_utc
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    q["quote_id"],
                    q["facility_id"],
                    q["dealer_id"],
                    q["borrower_id"],
                    q["currency"],
                    q["offered_par_usd"],
                    q["min_lot_usd"],
                    q["clean_price_bp"],
                    q["spread_bp"],
                    q["status"],
                    q["verified"],
                    q["quoted_utc"],
                    q["known_utc"],
                    q["expires_utc"],
                )
                for q in quotes
            ],
        )

        params = {
            "freeze_utc": freeze_ts,
            "lot_size": lot_inc,
            "required_currency": required_currency.strip(),
            "price_conflict_tol_bp": tol_bp,
        }
        rows = [dict(r) for r in conn.execute(DEDUP_AUDIT_SQL, params).fetchall()]

        for r in rows:
            conn.execute(
                """
                INSERT INTO quote_audit (
                    quote_id, facility_id, dealer_id, borrower_id,
                    obligor_group_id, disposition, reason_code
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    r["quote_id"],
                    r["facility_id"],
                    r["dealer_id"],
                    r["borrower_id"],
                    r["obligor_group_id"],
                    r["disposition"],
                    r["reason_code"],
                ),
            )
            if r["disposition"] == "ACCEPT":
                rel = rel_map[r["borrower_id"]]
                cost = _clean_cost_fraction(r["offered_par_usd"], r["clean_price_bp"])
                conn.execute(
                    """
                    INSERT INTO frozen_candidates (
                        deal_id, branch, freeze_utc, facility_id, quote_id, dealer_id,
                        borrower_id, obligor_group_id, sector, currency,
                        offered_par_usd, lots, clean_price_bp, spread_bp,
                        clean_cost_usd, quoted_utc, expires_utc
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        DEAL_ID,
                        BRANCH,
                        freeze_ts,
                        r["facility_id"],
                        r["quote_id"],
                        r["dealer_id"],
                        r["borrower_id"],
                        r["obligor_group_id"],
                        rel["sector"],
                        required_currency.strip(),
                        r["offered_par_usd"],
                        r["offered_par_usd"] // lot_inc,
                        r["clean_price_bp"],
                        r["spread_bp"],
                        _format_usd(cost),
                        r["quoted_utc"],
                        r["expires_utc"],
                    ),
                )

        frozen_count = conn.execute("SELECT COUNT(*) FROM frozen_candidates").fetchone()[0]
        audit_count = conn.execute("SELECT COUNT(*) FROM quote_audit").fetchone()[0]
        frozen_rows = [
            dict(r)
            for r in conn.execute("SELECT * FROM frozen_candidates ORDER BY facility_id ASC").fetchall()
        ]
        return {
            "params": params,
            "audit_rows": rows,
            "frozen_rows": frozen_rows,
            "frozen_count": frozen_count,
            "audit_count": audit_count,
        }
    finally:
        conn.close()


def write_evidence(
    result: dict[str, Any],
    sqlite_result: dict[str, Any] | None = None,
    evidence_dir: str | Path | None = None,
) -> tuple[Path, Path]:
    """Write evidence/candidates16.json and evidence/c16-key.csv."""
    out_dir = Path(evidence_dir) if evidence_dir is not None else Path(__file__).resolve().parent.parent / "evidence"
    out_dir.mkdir(parents=True, exist_ok=True)

    payload = dict(result)
    if sqlite_result is not None:
        payload["sqlite_audit"] = {
            "frozen_count": sqlite_result["frozen_count"],
            "audit_count": sqlite_result["audit_count"],
            "matches_python_freezer": (
                [(r["quote_id"], r["disposition"], r["reason_code"]) for r in sqlite_result["audit_rows"]]
                == [(r["quote_id"], r["disposition"], r["reason_code"]) for r in result["all_quotes"]]
            ),
            "params": sqlite_result["params"],
        }

    json_path = out_dir / "candidates16.json"
    json_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    csv_path = out_dir / "c16-key.csv"
    fieldnames = [
        "quote_id",
        "facility_id",
        "dealer_id",
        "borrower_id",
        "obligor_group_id",
        "offered_par_usd",
        "clean_price_bp",
        "lots",
        "clean_cost_usd",
        "disposition",
        "reason_code",
    ]
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for r in result["all_quotes"]:
            writer.writerow({k: r[k] for k in fieldnames})

    return json_path, csv_path


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    res = freeze_universe()
    sql_res = run_sqlite_audit()

    sql_pairs = [(r["quote_id"], r["disposition"], r["reason_code"]) for r in sql_res["audit_rows"]]
    py_pairs = [(r["quote_id"], r["disposition"], r["reason_code"]) for r in res["all_quotes"]]
    if sql_pairs != py_pairs:
        raise RuntimeError("SQLite audit does not match Python freezer")

    if "--write-evidence" in args:
        json_path, csv_path = write_evidence(res, sql_res)
        print(f"Wrote {json_path} and {csv_path}")

    s = res["summary"]
    print(f"North Quay 1 ({BRANCH}) Freeze @ {res['metadata']['freeze_utc']}")
    print(
        f"Quotes: {s['total_raw_quotes']} total | {s['accepted_quotes']} accepted | "
        f"{s['referred_quotes']} referred | {s['rejected_quotes']} rejected"
    )
    print(f"Accepted facilities : {s['accepted_facilities']} (par USD {s['accepted_total_par_usd']:,}, clean cost USD {s['accepted_total_clean_cost_usd']})")
    print(f"Referred facilities : {s['referred_facilities']} (par USD {s['referred_total_par_usd']:,})")
    print(f"Rejected facilities : {s['fully_rejected_facilities']}")
    print(f"Frozen choice hash  : {res['frozen_choice_set_hash']}")
    print(f"Audit ledger hash   : {res['audit_ledger_hash']}")
    print(f"SQLite parity check : PASS ({sql_res['frozen_count']} frozen, {sql_res['audit_count']} audited)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
