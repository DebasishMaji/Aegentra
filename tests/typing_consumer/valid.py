from pathlib import Path
from typing import assert_type

from aegentra import (
    BlockedByUnresolvedEffect,
    ConfirmedApplied,
    ConfirmedNotApplied,
    EffectScope,
    JSONValue,
    Operation,
    OperationKey,
    OperationRecord,
    Outcome,
    Runtime,
    Tool,
    Unresolved,
)


async def consume(path: Path, tool: Tool) -> OperationRecord:
    operation = Operation(
        "refund-42",
        EffectScope("demo", "payments", "order-42", "refund"),
        "approval-42",
        {"amount_minor": 5000, "currency": "USD"},
    )
    assert_type(operation.key, OperationKey)
    with Runtime(path, require_existing=True) as runtime:
        outcome = await runtime.perform(operation, tool=tool)
        assert_type(outcome, Outcome)
        if isinstance(outcome, ConfirmedApplied):
            assert_type(outcome.receipt, dict[str, JSONValue])
            assert_type(outcome.record, OperationRecord)
            return outcome.record
        if isinstance(outcome, BlockedByUnresolvedEffect):
            assert_type(outcome.requested_key, OperationKey)
            assert_type(outcome.blocking_operation, OperationRecord)
            return outcome.blocking_operation
        assert_type(outcome, ConfirmedNotApplied | Unresolved)
        return outcome.record
