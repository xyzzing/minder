"""MCP certificate validation and savings summarization.

Validates windroos.mcp-certificate/v1 records and aggregates token
savings across runs. Stdlib-only, no external dependencies.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

SCHEMA_VERSION = "windroos.mcp-certificate/v1"
EVENT_NAME = "windroos_mcp_certificate"

REQUIRED_KEYS: tuple[str, ...] = (
    "schema",
    "run_id",
    "task_id",
    "verdict",
    "patch_digest",
    "result_digest",
    "attempts",
    "local_prompt_tokens",
    "local_completion_tokens",
    "local_total_tokens",
    "certificate_tokens_est",
    "savings_ratio",
    "advisory_risk_count",
    "suppression_count",
    "out_of_scope_count",
)

_POSITIVE_INT_KEYS = ("attempts", "certificate_tokens_est")
_NON_NEG_INT_KEYS = (
    "local_prompt_tokens",
    "local_completion_tokens",
    "local_total_tokens",
    "advisory_risk_count",
    "suppression_count",
    "out_of_scope_count",
)
_NON_EMPTY_STR_KEYS = ("run_id", "task_id", "patch_digest", "result_digest")


def validate_certificate_record(record: object) -> list[str]:
    """Validate a single MCP certificate record.

    Returns a sorted list of error strings; empty list means valid.
    """
    if not isinstance(record, dict):
        return ["record must be a dict"]

    errors: list[str] = []

    if record.get("schema") != SCHEMA_VERSION:
        errors.append(f"schema must be {SCHEMA_VERSION!r}")

    for key in REQUIRED_KEYS:
        if key not in record:
            errors.append(f"missing required key: {key}")

    for key in _NON_EMPTY_STR_KEYS:
        val = record.get(key)
        if key in record and (not isinstance(val, str) or not val):
            errors.append(f"{key} must be a non-empty string")

    verdict = record.get("verdict")
    if "verdict" in record and verdict not in ("PASS", "FAIL"):
        errors.append("verdict must be 'PASS' or 'FAIL'")

    for key in _POSITIVE_INT_KEYS:
        val = record.get(key)
        if key in record:
            if isinstance(val, bool) or not isinstance(val, int):
                errors.append(f"{key} must be a non-bool int")
            elif val < 1:
                errors.append(f"{key} must be >= 1")

    for key in _NON_NEG_INT_KEYS:
        val = record.get(key)
        if key in record:
            if isinstance(val, bool) or not isinstance(val, int):
                errors.append(f"{key} must be a non-bool int")
            elif val < 0:
                errors.append(f"{key} must be >= 0")

    ratio = record.get("savings_ratio")
    if "savings_ratio" in record and ratio is not None:
        if isinstance(ratio, bool):
            errors.append(
                "savings_ratio must be None or a positive number"
            )
        elif not isinstance(ratio, (int, float)):
            errors.append(
                "savings_ratio must be None or a positive number"
            )
        elif ratio <= 0:
            errors.append(
                "savings_ratio must be None or a positive number"
            )

    return sorted(errors)


def summarize_records(
    records: Any,
    since: float | None = None,
) -> dict[str, object]:
    """Summarize valid MCP certificate records from an iterable."""
    runs = 0
    pass_count = 0
    fail_count = 0
    invalid_records = 0
    local_tokens_total = 0
    certificate_tokens_total = 0

    for r in records:
        if not isinstance(r, dict):
            continue
        if r.get("event") != EVENT_NAME:
            continue

        if since is not None:
            ts = r.get("ts")
            if not isinstance(ts, (int, float)) or ts < since:
                continue

        errors = validate_certificate_record(r)
        if errors:
            invalid_records += 1
            continue

        runs += 1
        verdict = r.get("verdict")
        if verdict == "PASS":
            pass_count += 1
        elif verdict == "FAIL":
            fail_count += 1

        local_tokens_total += int(r.get("local_total_tokens", 0) or 0)
        certificate_tokens_total += int(
            r.get("certificate_tokens_est", 0) or 0
        )

    if certificate_tokens_total > 0 and local_tokens_total > 0:
        frontier_savings_ratio = round(
            local_tokens_total / certificate_tokens_total, 2
        )
    else:
        frontier_savings_ratio = None

    return {
        "runs": runs,
        "pass_count": pass_count,
        "fail_count": fail_count,
        "invalid_records": invalid_records,
        "local_tokens_total": local_tokens_total,
        "certificate_tokens_total": certificate_tokens_total,
        "frontier_savings_ratio": frontier_savings_ratio,
    }


def summarize_file(
    events_path: Path,
    since: float | None = None,
) -> dict[str, object]:
    """Read a JSONL events file and summarize MCP certificate records."""
    if not events_path.is_file():
        return summarize_records([], since=since)

    records: list[dict[str, Any]] = []
    try:
        with open(events_path, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    parsed = json.loads(line)
                except (json.JSONDecodeError, ValueError):
                    continue
                if isinstance(parsed, dict):
                    records.append(parsed)
    except OSError:
        pass

    return summarize_records(records, since=since)
