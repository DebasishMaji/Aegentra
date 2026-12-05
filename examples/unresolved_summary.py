"""Aggregate unknown-operation ages without invoking an adapter or changing state."""

from __future__ import annotations

import argparse
import json
import math
import sqlite3
import sys
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic

from aegentra import AegentraError, Inspection, JSONValue, Knowledge, OperationKey


def _limits(max_records: int, max_seconds: float, page_size: int) -> None:
    for name, value, maximum in (
        ("max_records", max_records, None),
        ("page_size", page_size, 1000),
    ):
        if (
            isinstance(value, bool)
            or not isinstance(value, int)
            or value < 1
            or (maximum is not None and value > maximum)
        ):
            raise ValueError(f"{name} must be a positive integer within its supported range.")
    if (
        isinstance(max_seconds, bool)
        or not isinstance(max_seconds, int | float)
        or not math.isfinite(max_seconds)
        or max_seconds <= 0
    ):
        raise ValueError("max_seconds must be positive and finite.")


def _utc(value: datetime) -> datetime:
    try:
        if value.utcoffset() is None:
            raise ValueError("A timezone-aware timestamp is required.")
        return value.astimezone(UTC)
    except (OverflowError, ValueError) as error:
        raise ValueError("A representable timezone-aware timestamp is required.") from error


def summarize(
    reader: Inspection,
    *,
    now: datetime,
    max_records: int = 10_000,
    max_seconds: float = 1.0,
    page_size: int = 100,
) -> dict[str, JSONValue]:
    """Summarize a caller-owned pinned view; limits bound processing, not SQLite work."""
    _limits(max_records, max_seconds, page_size)
    as_of = _utc(now)
    started = monotonic()
    cursor: OperationKey | None = None
    count = valid = invalid = future = total_age = 0
    youngest: int | None = None
    oldest: int | None = None
    stop = "record_budget"
    while count < max_records:
        if monotonic() - started >= max_seconds:
            stop = "time_budget"
            break
        page = reader.list_operations(
            knowledge=Knowledge.UNKNOWN,
            after=cursor,
            limit=min(page_size, max_records - count),
        )
        if monotonic() - started >= max_seconds:
            stop = "time_budget"
            break
        for record in page.records:
            if monotonic() - started >= max_seconds:
                stop = "time_budget"
                break
            count += 1
            try:
                created = _utc(datetime.fromisoformat(record.created_at))
            except (TypeError, ValueError, OverflowError):
                invalid += 1
                continue
            if created > as_of:
                future += 1
                continue
            delta = as_of - created
            age = delta.days * 86_400 + delta.seconds
            valid += 1
            total_age += age
            youngest = age if youngest is None else min(youngest, age)
            oldest = age if oldest is None else max(oldest, age)
        else:
            if page.next_cursor is None:
                stop = "complete"
                break
            cursor = page.next_cursor
            continue
        break
    return {
        "format_version": 1,
        "report": "unresolved-age-summary",
        "view": "pinned-inspection",
        "as_of": as_of.isoformat(),
        "age_basis": "created_at",
        "complete": stop == "complete",
        "stop_reason": stop,
        "unresolved_count": count,
        "invalid_timestamp_count": invalid,
        "future_timestamp_count": future,
        "age_seconds": {
            "valid_count": valid,
            "youngest": youngest,
            "oldest": oldest,
            "mean": total_age // valid if valid else None,
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("--as-of", help="Timezone-aware ISO timestamp; defaults to UTC now.")
    parser.add_argument("--max-records", type=int, default=10_000)
    parser.add_argument("--max-seconds", type=float, default=1.0)
    parser.add_argument("--page-size", type=int, default=100)
    args = parser.parse_args()
    try:
        _limits(args.max_records, args.max_seconds, args.page_size)
        as_of = _utc(datetime.fromisoformat(args.as_of)) if args.as_of else None
    except (ValueError, OverflowError) as error:
        parser.error(str(error))
    try:
        with Inspection(args.database) as reader:
            report = summarize(
                reader,
                now=as_of if as_of is not None else datetime.now(UTC),
                max_records=args.max_records,
                max_seconds=args.max_seconds,
                page_size=args.page_size,
            )
    except (AegentraError, OSError, sqlite3.Error) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
