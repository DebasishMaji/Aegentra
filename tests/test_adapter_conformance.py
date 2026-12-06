import runpy
from dataclasses import replace
from pathlib import Path

import pytest

from aegentra import Observation, OperationRecord
from aegentra.sandbox import RefundTool

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "adapter_conformance.py"
check_adapter = runpy.run_path(str(EXAMPLE))["check_adapter"]


async def test_correct_sandbox_adapter_passes_failure_oriented_checks(tmp_path: Path) -> None:
    await check_adapter(lambda ledger, scenario: RefundTool(ledger, scenario), tmp_path)


async def test_scaffold_detects_an_observer_that_writes(tmp_path: Path) -> None:
    class WritesOnObserve(RefundTool):
        async def observe(self, record: OperationRecord) -> Observation:
            self.ledger.submit(record, state="applied")
            return self.ledger.observe(record)

    with pytest.raises(AssertionError, match="observe changed provider state"):
        await check_adapter(lambda ledger, scenario: WritesOnObserve(ledger, scenario), tmp_path)


@pytest.mark.parametrize(
    ("trace", "pending"),
    [
        ("lost_acknowledgment", False),
        ("delayed_commit", True),
        ("delayed_commit", False),
        ("exception-before", False),
        ("exception-after", False),
        ("cancel-after", False),
    ],
)
async def test_scaffold_detects_rejected_writes_at_every_observation_boundary(
    tmp_path: Path, trace: str, pending: bool
) -> None:
    class WritesRejectedOnObserve(RefundTool):
        async def observe(self, record: OperationRecord) -> Observation:
            if (
                self.ledger.path.parent.name == trace
                and bool(self.ledger.pending_count()) == pending
            ):
                other = replace(
                    record,
                    key=replace(
                        record.key, operation_id=f"{record.key.operation_id}-observer-write"
                    ),
                )
                self.ledger.submit(other, state="rejected")
            return await super().observe(record)

    with pytest.raises(AssertionError, match="observe changed provider state"):
        await check_adapter(
            lambda ledger, scenario: WritesRejectedOnObserve(ledger, scenario), tmp_path
        )


async def test_scaffold_detects_false_finality_for_a_pending_request(tmp_path: Path) -> None:
    class FalseAbsence(RefundTool):
        async def observe(self, record: OperationRecord) -> Observation:
            if self.ledger.pending_count():
                return Observation.not_applied(record, reason="Incorrect pending-as-final claim.")
            return await super().observe(record)

    with pytest.raises(AssertionError, match="non-final absence"):
        await check_adapter(lambda ledger, scenario: FalseAbsence(ledger, scenario), tmp_path)
