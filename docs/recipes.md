# Runnable operator recipes

These are disposable, offline examples for the research alpha. From a checkout,
run `uv sync --locked --extra langgraph`, then execute a complete Python block
with `uv run --locked --extra langgraph python`. Every block owns its temporary
files and requires no provider or model. They are not production repair scripts.

## Consume status without confusing failure classes

`status` exit 0 means structural checks passed; exit 3 emits a failed structural
report. Exit 1 is an operational error and exit 2 is invalid command arguments.
Parse JSON only for 0/3, and keep stderr separate. Neither a healthy report nor
a successful subprocess says that a provider applied an operation.

```python
import json
import sqlite3
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from aegentra import Runtime


def diagnose(path, *options):
    result = subprocess.run(
        [sys.executable, "-m", "aegentra", "status", str(path), *options],
        capture_output=True,
        text=True,
        check=False,
        timeout=10,
    )
    if result.returncode in (0, 3):
        report = json.loads(result.stdout)
        assert report["healthy"] is (result.returncode == 0)
        assert not result.stderr
        return result.returncode, report
    if result.returncode in (1, 2):
        assert not result.stdout and result.stderr
        return result.returncode, None
    raise RuntimeError(f"Unexpected status exit: {result.returncode}")


with TemporaryDirectory() as directory:
    root = Path(directory)
    path = root / "journal.db"
    with Runtime(path):
        pass
    assert diagnose(path)[0] == 0
    missing = root / "missing.db"
    assert diagnose(missing) == (1, None)
    assert not missing.exists()
    assert diagnose(path, "--timeout", "0") == (2, None)

    # Deliberately corrupt only this disposable fixture, never a live journal.
    with sqlite3.connect(path) as fixture:
        fixture.execute(
            "INSERT INTO events "
            "(tenant, account, operation_id, kind, reason, recorded_at) "
            "VALUES ('demo', 'demo', 'absent', 'fixture', 'synthetic', 'fixture')"
        )
    code, report = diagnose(path)
    assert code == 3 and "Foreign key check failed." in report["issues"]
    print("Observed distinct status exits: 0, 1, 2, 3.")
```

The intentional foreign-key violation exists only to exercise an error branch.
Do not use schema edits as an operational diagnosis or repair technique. This
recipe never retries dispatch, creates fallback state, or exports payloads.
Identifiers and reasons can still be sensitive even in default reports. See
[operations](operations.md) for storage protection and recovery boundaries.

## Exhaust recovery, restart, and reconcile without another write

This uses a deliberately late provider commit. The first recovery allowance
ends before final evidence exists; that is an unresolved result, not a failed
refund. The scenario driver advances the provider only after the worker closes.

```python
import asyncio
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from aegentra import (
    BlockedByUnresolvedEffect,
    EffectScope,
    Knowledge,
    Operation,
    RecoveryBudget,
    Runtime,
    Unresolved,
)
from aegentra.sandbox import RefundLedger, RefundTool, Scenario


async def demonstrate(root):
    source = root / "journal.db"
    ledger = RefundLedger(root / "provider.db")
    tool = RefundTool(ledger, Scenario.DELAYED_COMMIT)
    operation = Operation(
        "approved-42",
        EffectScope("demo", "payments", "order-42", "refund"),
        "approval-42",
        {"amount_minor": 5000, "currency": "USD"},
    )
    budget = RecoveryBudget(max_observations=1, timeout_seconds=1.0)
    with Runtime(source) as runtime:
        assert isinstance(await runtime.perform(operation, tool=tool), Unresolved)
        exhausted = await runtime.recover(operation.key, tool=tool, budget=budget)
        assert isinstance(exhausted, Unresolved)
        assert runtime.events(operation.key)[-1].kind == "recovery_exhausted"
        alternate = replace(operation, operation_id="alternate-proposal")
        blocked = await runtime.perform(alternate, tool=tool)
        assert isinstance(blocked, BlockedByUnresolvedEffect)
        assert blocked.blocking_operation.key == operation.key
        assert len(ledger.refunds()) == 0 and ledger.pending_count() == 1

    ledger.commit_pending(operation.key)
    with Runtime(source, require_existing=True) as restarted:
        confirmed = await restarted.recover(operation.key, tool=tool, budget=budget)
        assert confirmed.record.knowledge is Knowledge.APPLIED
        assert restarted.find_unresolved(operation.scope) is None
        assert len(ledger.refunds()) == 1 and ledger.pending_count() == 0
    print("One late refund confirmed after restart; no replacement was dispatched.")


with TemporaryDirectory() as directory:
    asyncio.run(demonstrate(Path(directory)))
```

Budget counts limit started observations, including an interrupted lookup, and
deadlines are cooperative. Provider exceptions and caller cancellation are not
silently treated as final non-execution. Preserve the same live journal and
adapter name/version across restart. The blocked proposal has no operation row
and is never queued for automatic execution after the original settles.

## Verify a transferred archive without mistaking it for a redacted export

Retain the capture receipt independently. Its size/SHA-256 detects accidental
transfer changes only relative to that trusted receipt, not a malicious change
to both files. Verify a standalone archive in a separate diagnostic process;
never raw-open a live journal while this process holds SQLite connections to it.

```python
import asyncio
import hashlib
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from aegentra import (
    EffectScope,
    Inspection,
    Operation,
    Runtime,
    SnapshotUsageError,
    snapshot_database,
)
from aegentra.sandbox import RefundLedger, RefundTool


async def seed(root):
    ledger = RefundLedger(root / "provider.db")
    with Runtime(root / "journal.db") as runtime:
        for tenant in ("demo-a", "demo-b"):
            await runtime.perform(
                Operation(
                    "approved-42",
                    EffectScope(tenant, "payments", "order-42", "refund"),
                    "approval-42",
                    {"amount_minor": 5000, "currency": "USD"},
                ),
                tool=RefundTool(ledger),
            )


def matches_receipt(path, receipt):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return path.stat().st_size == receipt["size_bytes"] and digest.hexdigest() == receipt["sha256"]


with TemporaryDirectory() as directory:
    root = Path(directory)
    asyncio.run(seed(root))
    archive = root / "incident.db"
    captured = snapshot_database(root / "journal.db", archive)
    retained_receipt = captured.as_dict()
    assert matches_receipt(archive, retained_receipt)
    with Inspection(archive) as audit:
        assert audit.snapshot_info == captured.info
        assert len(audit.list_operations(tenant="demo-a", knowledge=None).records) == 1
        all_records = audit.list_operations(knowledge=None).records
        assert {record.key.tenant for record in all_records} == {"demo-a", "demo-b"}
        assert all(record.arguments["amount_minor"] == 5000 for record in all_records)
    try:
        Runtime(archive, require_existing=True)
    except SnapshotUsageError:
        pass
    else:
        raise AssertionError("An archive cannot become live write authority.")
    transferred = root / "transferred.db"
    shutil.copyfile(archive, transferred)
    assert matches_receipt(transferred, retained_receipt)
    with transferred.open("ab") as stream:
        stream.write(b"synthetic transfer damage")
    assert not matches_receipt(transferred, retained_receipt)
    print("Both tenants were captured; transferred damage was detected.")
```

Filtering inspection output did not filter the artifact. It contains every
tenant's arguments, receipts, and events. Protect the archive directory,
receipt, transport, and retention independently; inspect only trusted files.
The receipt timestamp is not the time of a provider effect, and a valid hash
does not authorize restoration, overwrite, or snapshot promotion.

## Page a pinned inspection while a writer continues

Keep the same reader and filters while following `next_cursor`. Operation
cursors are the full `(tenant, account, operation_id)` key, not an integer
offset or an operation ID alone. Separate CLI invocations do not share this
pinned view.

```python
import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory

from aegentra import EffectScope, Inspection, Operation, Runtime
from aegentra.sandbox import RefundLedger, RefundTool, Scenario


async def demonstrate(root):
    source = root / "journal.db"
    ledger = RefundLedger(root / "provider.db")
    tool = RefundTool(ledger, Scenario.UNOBSERVABLE)

    def operation(identifier):
        return Operation(
            identifier,
            EffectScope("demo", "payments", f"order-{identifier}", "refund"),
            f"approval-{identifier}",
            {"amount_minor": 5000, "currency": "USD"},
        )

    with Runtime(source) as runtime:
        for identifier in ("b", "d", "f"):
            await runtime.perform(operation(identifier), tool=tool)
        with Inspection(source) as reader:
            page = reader.list_operations(tenant="demo", knowledge=None, limit=1)
            seen = [record.key for record in page.records]
            assert seen[0].operation_id == "b" and page.next_cursor is not None
            await runtime.perform(operation("c"), tool=tool)
            while page.next_cursor is not None:
                page = reader.list_operations(
                    tenant="demo", knowledge=None, after=page.next_cursor, limit=1
                )
                seen.extend(record.key for record in page.records)
            assert [key.operation_id for key in seen] == ["b", "d", "f"]
            assert len(set(seen)) == 3
        with Inspection(source) as fresh:
            now = fresh.list_operations(tenant="demo", knowledge=None)
            assert [record.key.operation_id for record in now.records] == [
                "b",
                "c",
                "d",
                "f",
            ]
    print("Pinned pages stayed consistent; a fresh inspection saw the new commit.")


with TemporaryDirectory() as directory:
    asyncio.run(demonstrate(Path(directory)))
```

End when `next_cursor is None`, not when a page happens to be full. Keep
inspections short so they do not retain WAL pages indefinitely. Page limits
bound record count, not the size of one payload or the total scan. This recipe
is an audit traversal, not a change feed or authorization to perform a write.
