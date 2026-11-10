"""Run with: uv run python examples/deployment_handoff.py"""

import asyncio
import multiprocessing
from multiprocessing.connection import Connection
from pathlib import Path
from tempfile import TemporaryDirectory

from aegentra import (
    ConfirmedApplied,
    EffectScope,
    JournalInUse,
    Operation,
    OperationKey,
    Runtime,
    Unresolved,
)
from aegentra.sandbox import RefundLedger, RefundTool, Scenario


def recover_in_worker(directory: Path, result: Connection) -> None:
    try:
        with Runtime(directory / "journal.sqlite3", require_existing=True) as runtime:
            ledger = RefundLedger(directory / "provider.sqlite3")
            outcome = asyncio.run(
                runtime.reconcile(
                    OperationKey("acme", "payments-eu", "approved-credit-42"),
                    tool=RefundTool(ledger),
                )
            )
            if not isinstance(outcome, ConfirmedApplied):
                raise RuntimeError("The replacement worker did not confirm the original effect.")
            result.send(("confirmed", len(ledger.refunds())))
    except JournalInUse:
        result.send(("owner-active", 0))
    finally:
        result.close()


def run_worker(directory: Path) -> tuple[str, int]:
    context = multiprocessing.get_context("spawn")
    receive, send = context.Pipe(duplex=False)
    worker = context.Process(target=recover_in_worker, args=(directory, send))
    worker.start()
    send.close()
    try:
        if not receive.poll(15):
            raise RuntimeError("Replacement worker did not report within its lifetime budget.")
        report = receive.recv()
        worker.join(timeout=5)
        if worker.is_alive() or worker.exitcode != 0:
            raise RuntimeError("Replacement worker failed or did not exit.")
        if (
            not isinstance(report, tuple)
            or len(report) != 2
            or not isinstance(report[0], str)
            or type(report[1]) is not int
        ):
            raise RuntimeError("Unexpected worker report.")
        return report[0], report[1]
    finally:
        receive.close()
        if worker.is_alive():
            worker.terminate()
            worker.join(timeout=5)
        if worker.is_alive():
            worker.kill()
            worker.join(timeout=5)
        worker.close()


async def demonstrate(directory: Path) -> None:
    ledger = RefundLedger(directory / "provider.sqlite3")
    operation = Operation(
        "approved-credit-42",
        EffectScope("acme", "payments-eu", "invoice-42", "refund"),
        "finance-approval-42",
        {"amount_minor": 5000, "currency": "EUR"},
    )
    with Runtime(directory / "journal.sqlite3") as runtime:
        outcome = await runtime.perform(
            operation, tool=RefundTool(ledger, Scenario.LOST_ACKNOWLEDGMENT)
        )
        assert isinstance(outcome, Unresolved)
        assert run_worker(directory) == ("owner-active", 0)
    assert run_worker(directory) == ("confirmed", 1)
    assert len(ledger.refunds()) == 1
    print("Overlapping owner refused; replacement worker reconciled; provider effects: 1.")


if __name__ == "__main__":
    with TemporaryDirectory(prefix="aegentra-handoff-") as directory:
        asyncio.run(demonstrate(Path(directory)))
