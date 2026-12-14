"""Offline example: uv run python examples/shipping_label_recovery.py"""

import asyncio
import json
import sqlite3
from contextlib import closing
from dataclasses import dataclass, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

from aegentra import (
    BlockedByUnresolvedEffect,
    ConfirmedApplied,
    EffectScope,
    Observation,
    Operation,
    OperationKey,
    OperationRecord,
    Runtime,
    Unresolved,
)


class LabelProvider:
    """Synthetic provider state, deliberately without operation-ID deduplication."""

    def __init__(self, path: Path) -> None:
        self.path = path.resolve()
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(
                """CREATE TABLE IF NOT EXISTS submissions (
                    submission_id INTEGER PRIMARY KEY,
                    tenant TEXT NOT NULL,
                    account TEXT NOT NULL,
                    operation_id TEXT NOT NULL,
                    shipment_id TEXT NOT NULL,
                    payload_digest TEXT NOT NULL,
                    state TEXT NOT NULL CHECK (state IN ('pending', 'applied'))
                )"""
            )

    def _connect(self, *, read_only: bool = False) -> sqlite3.Connection:
        mode = "ro" if read_only else "rw"
        db = sqlite3.connect(f"{self.path.as_uri()}?mode={mode}", uri=True)
        db.row_factory = sqlite3.Row
        return db

    def submit(self, record: OperationRecord, *, pending: bool = False) -> None:
        with closing(self._connect()) as db, db:
            db.execute(
                """INSERT INTO submissions
                   (tenant, account, operation_id, shipment_id, payload_digest, state)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (
                    record.key.tenant,
                    record.key.account,
                    record.key.operation_id,
                    record.scope.resource,
                    record.payload_digest,
                    "pending" if pending else "applied",
                ),
            )

    def observe(self, record: OperationRecord) -> Observation:
        with closing(self._connect(read_only=True)) as db:
            rows = db.execute(
                """SELECT * FROM submissions
                   WHERE tenant = ? AND account = ? AND operation_id = ?""",
                (record.key.tenant, record.key.account, record.key.operation_id),
            ).fetchall()
        if (
            len(rows) != 1
            or rows[0]["shipment_id"] != record.scope.resource
            or rows[0]["payload_digest"] != record.payload_digest
        ):
            return Observation.unknown(
                record, reason="No unique matching label evidence; absence is not final exclusion."
            )
        row = rows[0]
        if row["state"] == "pending":
            return Observation.unknown(
                record, reason="No final label yet; the pending submission can still create one."
            )
        return Observation.applied(
            record,
            receipt={
                "label_id": f"label-{row['submission_id']}",
                "shipment_id": row["shipment_id"],
                "carrier_account": row["account"],
            },
            reason="The synthetic provider confirms this exact historical label creation.",
        )

    def commit_pending(self, key: OperationKey) -> None:
        """Scenario-driver action, never called by an observer."""
        with closing(self._connect()) as db, db:
            changed = db.execute(
                """UPDATE submissions SET state = 'applied'
                   WHERE tenant = ? AND account = ? AND operation_id = ? AND state = 'pending'""",
                (key.tenant, key.account, key.operation_id),
            ).rowcount
            if changed == 0:
                raise ValueError("No matching pending label submission.")

    def counts(self) -> dict[str, int]:
        """Independent evaluator view; not an agent tool or client-outcome count."""
        with closing(self._connect(read_only=True)) as db:
            row = db.execute(
                """SELECT COUNT(*) AS submissions,
                          COUNT(CASE WHEN state = 'applied' THEN 1 END) AS labels,
                          COUNT(CASE WHEN state = 'pending' THEN 1 END) AS pending
                   FROM submissions"""
            ).fetchone()
        return {key: int(row[key]) for key in ("submissions", "labels", "pending")}


@dataclass(frozen=True)
class LabelTool:
    provider: LabelProvider
    mode: Literal["acknowledged", "lost_acknowledgment", "delayed"] = "acknowledged"
    name: str = "create_shipping_label"
    contract_version: str = "synthetic-shipping/1"

    def validate(self, operation: Operation) -> None:
        shipment = operation.arguments.get("shipment_id")
        if (
            not isinstance(shipment, str)
            or not shipment.strip()
            or shipment != shipment.strip()
            or dict(operation.arguments) != {"shipment_id": shipment, "service": "ground"}
            or operation.scope
            != EffectScope("demo-merchant", "carrier-demo", shipment, "create-label")
        ):
            raise ValueError("The exact shipment payload and synthetic carrier scope must match.")
        if self.name not in {"create_shipping_label", "purchase_shipment_label"}:
            raise ValueError("Unknown synthetic label route.")
        if self.mode not in {"acknowledged", "lost_acknowledgment", "delayed"}:
            raise ValueError("Unknown synthetic submission mode.")

    async def execute(self, record: OperationRecord) -> Observation:
        self.provider.submit(record, pending=self.mode == "delayed")
        if self.mode != "acknowledged":
            return Observation.unknown(record, reason="No conclusive label acknowledgment.")
        return self.provider.observe(record)

    async def observe(self, record: OperationRecord) -> Observation:
        return self.provider.observe(record)


def approved_label(shipment: str) -> Operation:
    """Application-owned opaque identities for this synthetic, already-approved trace."""
    return Operation(
        f"label-{shipment}",
        EffectScope("demo-merchant", "carrier-demo", shipment, "create-label"),
        f"approval-{shipment}",
        {"shipment_id": shipment, "service": "ground"},
    )


async def demonstrate(directory: Path) -> dict[str, dict[str, int]]:
    journal = directory / "journal.db"
    provider_path = directory / "provider.db"
    provider = LabelProvider(provider_path)
    first, delayed, independent = (approved_label(f"shipment-{name}") for name in ("a", "b", "c"))
    report: dict[str, dict[str, int]] = {}
    with Runtime(journal) as runtime:
        outcome = await runtime.perform(first, tool=LabelTool(provider, mode="lost_acknowledgment"))
        assert isinstance(outcome, Unresolved)
        first_record = runtime.inspect(first.key)
        report["lost_acknowledgment"] = provider.counts()

    provider = LabelProvider(provider_path)
    with Runtime(journal, require_existing=True) as restarted:
        outcome = await restarted.perform(first, tool=LabelTool(provider))
        assert isinstance(outcome, ConfirmedApplied)
        report["restart_confirms_existing_label"] = provider.counts()
        outcome = await restarted.perform(delayed, tool=LabelTool(provider, mode="delayed"))
        assert isinstance(outcome, Unresolved)
        report["delayed_submission"] = provider.counts()

    provider = LabelProvider(provider_path)
    with Runtime(journal, require_existing=True) as restarted:
        outcome = await restarted.perform(delayed, tool=LabelTool(provider))
        assert isinstance(outcome, Unresolved)
        alternate = replace(delayed, operation_id="fresh-planner-call")
        blocked = await restarted.perform(
            alternate, tool=LabelTool(provider, name="purchase_shipment_label")
        )
        assert isinstance(blocked, BlockedByUnresolvedEffect)
        report["restart_blocks_alternate_route"] = provider.counts()
        outcome = await restarted.perform(independent, tool=LabelTool(provider))
        assert isinstance(outcome, ConfirmedApplied)
        report["independent_shipment"] = provider.counts()
        provider.commit_pending(delayed.key)
        report["provider_commits_late"] = provider.counts()
        outcome = await restarted.reconcile(delayed.key, tool=LabelTool(provider))
        assert isinstance(outcome, ConfirmedApplied)
        outcome = await restarted.perform(first, tool=LabelTool(provider))
        assert isinstance(outcome, ConfirmedApplied)
        report["read_only_confirmation"] = provider.counts()

    unguarded = LabelProvider(directory / "unguarded-provider.db")
    unguarded.submit(first_record)
    unguarded.submit(first_record)
    report["unguarded_duplicate_submissions"] = unguarded.counts()
    assert report["read_only_confirmation"] == {"submissions": 3, "labels": 3, "pending": 0}
    assert report["unguarded_duplicate_submissions"] == {
        "submissions": 2,
        "labels": 2,
        "pending": 0,
    }
    return report


if __name__ == "__main__":
    with TemporaryDirectory(prefix="aegentra-shipping-") as directory:
        print(json.dumps(asyncio.run(demonstrate(Path(directory))), indent=2))
