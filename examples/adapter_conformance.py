"""A bounded, sandbox-only adapter test scaffold; not provider certification."""

import asyncio
import sqlite3
from collections.abc import Callable
from contextlib import closing, suppress
from dataclasses import dataclass, replace
from pathlib import Path
from tempfile import TemporaryDirectory

from aegentra import (
    AdapterMismatch,
    BlockedByUnresolvedEffect,
    ConfirmedApplied,
    EffectScope,
    Knowledge,
    Observation,
    Operation,
    OperationRecord,
    Runtime,
    Unresolved,
)
from aegentra.sandbox import RefundLedger, RefundTool, Scenario
from aegentra.tool import Tool

AdapterFactory = Callable[[RefundLedger, Scenario], Tool]


def _provider_state(ledger: RefundLedger) -> tuple[tuple[object, ...], ...]:
    with closing(sqlite3.connect(f"{ledger.path.as_uri()}?mode=ro", uri=True)) as database:
        return tuple(
            tuple(row)
            for row in database.execute("SELECT * FROM refund_requests ORDER BY provider_id")
        )


@dataclass
class InterruptedTool:
    delegate: Tool
    mode: str
    committed: asyncio.Event

    @property
    def name(self) -> str:
        return self.delegate.name

    @property
    def contract_version(self) -> str:
        return self.delegate.contract_version

    def validate(self, operation: Operation) -> None:
        self.delegate.validate(operation)

    async def execute(self, record: OperationRecord) -> Observation:
        if self.mode == "exception-before":
            raise ConnectionError("Synthetic interruption before submission.")
        observation = await self.delegate.execute(record)
        self.committed.set()
        if self.mode == "exception-after":
            raise ConnectionError("Synthetic interruption after submission.")
        await asyncio.Event().wait()
        return observation

    async def observe(self, record: OperationRecord) -> Observation:
        return await self.delegate.observe(record)


async def check_adapter(factory: AdapterFactory, directory: Path) -> None:
    operation = Operation(
        "approved-42",
        EffectScope("demo", "payments", "order-42", "refund"),
        "approval-42",
        {"amount_minor": 5000, "currency": "USD"},
    )
    for scenario in (Scenario.LOST_ACKNOWLEDGMENT, Scenario.DELAYED_COMMIT):
        root = directory / scenario.value
        root.mkdir()
        ledger = RefundLedger(root / "provider.db")
        tool = factory(ledger, scenario)
        journal = root / "journal.db"
        with Runtime(journal) as runtime:
            invalid = replace(operation, arguments={"amount_minor": 0, "currency": "USD"})
            try:
                await runtime.perform(invalid, tool=tool)
            except ValueError:
                pass
            else:
                raise AssertionError("validation: invalid intent was accepted")
            assert runtime.find_unresolved(operation.scope) is None, "validation reserved intent"
            assert _provider_state(ledger) == (), "validation changed provider state"
            assert isinstance(await runtime.perform(operation, tool=tool), Unresolved)
            record = runtime.inspect(operation.key)
            assert record.approval_ref == operation.approval_ref
            assert record.arguments == operation.arguments
            assert (record.tool_name, record.contract_version) == (tool.name, tool.contract_version)
            assert isinstance(
                await runtime.perform(replace(operation, operation_id="replan"), tool=tool),
                BlockedByUnresolvedEffect,
            )
        with Runtime(journal, require_existing=True) as restarted:
            mismatched = RefundTool(
                ledger, name=tool.name, contract_version=f"{tool.contract_version}/changed"
            )
            try:
                await restarted.reconcile(operation.key, tool=mismatched)
            except AdapterMismatch:
                pass
            else:
                raise AssertionError("recovery accepted a different adapter contract")
            before = (ledger.refunds(), ledger.pending_count())
            provider_before = _provider_state(ledger)
            result = await restarted.reconcile(operation.key, tool=tool)
            assert _provider_state(ledger) == provider_before, "observe changed provider state"
            if scenario is Scenario.DELAYED_COMMIT:
                assert isinstance(result, Unresolved), "non-final absence was claimed final"
                assert before == ((), 1)
                ledger.commit_pending(operation.key)
                before = (ledger.refunds(), ledger.pending_count())
                provider_before = _provider_state(ledger)
                result = await restarted.reconcile(operation.key, tool=tool)
                assert _provider_state(ledger) == provider_before, "observe changed provider state"
            assert isinstance(result, ConfirmedApplied), "matching final evidence not confirmed"
        (effect,) = ledger.refunds()
        assert (effect.key, effect.resource, effect.amount_minor, effect.currency) == (
            operation.key,
            operation.scope.resource,
            5000,
            "USD",
        )
        assert ledger.pending_count() == 0

    for mode in ("exception-before", "exception-after", "cancel-after"):
        root = directory / mode
        root.mkdir()
        ledger = RefundLedger(root / "provider.db")
        tool = InterruptedTool(factory(ledger, Scenario.LOST_ACKNOWLEDGMENT), mode, asyncio.Event())
        with Runtime(root / "journal.db") as runtime:
            if mode == "cancel-after":
                task = asyncio.create_task(runtime.perform(operation, tool=tool))
                try:
                    await asyncio.wait_for(tool.committed.wait(), timeout=5)
                    task.cancel()
                    try:
                        await task
                    except asyncio.CancelledError:
                        pass
                    else:
                        raise AssertionError("caller cancellation did not propagate")
                finally:
                    task.cancel()
                    with suppress(asyncio.CancelledError):
                        await task
            else:
                try:
                    await runtime.perform(operation, tool=tool)
                except ConnectionError:
                    pass
                else:
                    raise AssertionError("provider interruption did not propagate")
            assert runtime.inspect(operation.key).knowledge is Knowledge.UNKNOWN
            assert isinstance(
                await runtime.perform(replace(operation, operation_id="replan"), tool=tool),
                BlockedByUnresolvedEffect,
            )
            before = (ledger.refunds(), ledger.pending_count())
            provider_before = _provider_state(ledger)
            result = await runtime.reconcile(operation.key, tool=tool)
            assert _provider_state(ledger) == provider_before, "observe changed provider state"
            if mode == "exception-before":
                assert isinstance(result, Unresolved), "absent lookup was claimed final"
                assert before == ((), 0)
            else:
                assert isinstance(result, ConfirmedApplied)
                assert len(before[0]) == 1 and before[1] == 0


if __name__ == "__main__":
    with TemporaryDirectory(prefix="aegentra-conformance-") as directory:
        asyncio.run(
            check_adapter(lambda ledger, scenario: RefundTool(ledger, scenario), Path(directory))
        )
    print(
        "Sandbox adapter passed validation, evidence, restart, exception, and cancellation checks."
    )
