"""Run with: uv run python examples/refund_scopes.py"""

import asyncio
import json
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from aegentra import BlockedByUnresolvedEffect, ConfirmedApplied, EffectScope, Operation, Runtime
from aegentra.sandbox import RefundLedger, RefundTool, Scenario


async def demonstrate(directory: Path) -> dict[str, int]:
    ledger = RefundLedger(directory / "provider.db")
    journal = directory / "journal.db"
    scope = EffectScope("shop-a", "payments-a", "order-42", "refund")
    original = Operation(
        "refund-first", scope, "approval-first", {"amount_minor": 1000, "currency": "USD"}
    )
    partial = Operation(
        "refund-partial", scope, "approval-partial", {"amount_minor": 500, "currency": "USD"}
    )
    lost_ack = RefundTool(ledger, Scenario.LOST_ACKNOWLEDGMENT)
    normal = RefundTool(ledger)
    counts: dict[str, int] = {}

    with Runtime(journal) as runtime:
        await runtime.perform(original, tool=lost_ack)
        counts["initial"] = len(ledger.refunds())
        alternate = replace(original, operation_id="alternate-route")
        blocked = await runtime.perform(alternate, tool=RefundTool(ledger, name="refund_order"))
        assert isinstance(blocked, BlockedByUnresolvedEffect)
        counts["alternate_route"] = len(ledger.refunds())
        blocked_partial = await runtime.perform(partial, tool=normal)
        assert isinstance(blocked_partial, BlockedByUnresolvedEffect)
        counts["independent_partial_serialized"] = len(ledger.refunds())

        for name, independent_scope in (
            ("distinct_order", replace(scope, resource="order-99")),
            ("different_tenant", replace(scope, tenant="shop-b")),
            ("different_account", replace(scope, account="payments-b")),
        ):
            independent = Operation(name, independent_scope, f"approval-{name}", original.arguments)
            assert isinstance(await runtime.perform(independent, tool=normal), ConfirmedApplied)
            counts[name] = len(ledger.refunds())

    with Runtime(journal, require_existing=True) as restarted:
        assert isinstance(await restarted.reconcile(original.key, tool=lost_ack), ConfirmedApplied)
        counts["after_confirmation"] = len(ledger.refunds())
        assert isinstance(await restarted.perform(partial, tool=normal), ConfirmedApplied)
        counts["new_authorized_partial"] = len(ledger.refunds())
    assert ledger.pending_count() == 0
    return counts


if __name__ == "__main__":
    with TemporaryDirectory(prefix="aegentra-scopes-") as directory:
        print(json.dumps(asyncio.run(demonstrate(Path(directory))), sort_keys=True))
