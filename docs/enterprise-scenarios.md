# Enterprise workflows: an obligation survives a change of plan

A SaaS billing agent is allowed to refund an approved invoice. Finance owns the
authorization, a workflow service owns the job, and a payment adapter owns the
provider contract. An acknowledgment can disappear while all three systems
retain different views of the work.

This guide follows that boundary through deployment, cancellation, recovery,
and incident review. The examples execute against separate persistent provider
state, with actual effects counted independently of returned outcomes. They do
not require a model, credentials, or an external endpoint. Replace the sandbox
only after reviewing the real provider's correlation and finality contract.

Each Python block is independent. Run it from the checkout using
`uv run python`, or paste it into `uv run python -`. Every database is disposable;
do not point these scenarios at operational state.

## 1. Put the boundary inside an authorized worker

```mermaid
flowchart LR
    Planner["Planner: proposes an action"] --> Approval["Application: authenticates and approves"]
    Approval --> Job["Workflow: retains approved intent"]
    Job --> Worker["One journal owner"]
    Worker --> Boundary["Aegentra: bind, reserve, reconcile"]
    Boundary --> Journal[("Local durable journal")]
    Boundary --> Adapter["Trusted provider adapter"]
    Adapter --> Provider["Payment provider"]
    Journal --> Operator["Read-only inspection"]
```

The planner does not choose the tenant, account, approval reference, scope, or
the meaning of final non-execution. Trusted application code constructs those
fields after checking the exact requested amount and currency.

| Component | Owned state or decision | Integration requirement |
|---|---|---|
| Finance authorization | Who may approve this invoice and amount | Validate before constructing the operation; an approval reference is not a permission token. |
| Workflow/checkpoint store | Approved operation identity and payload | Resume the original intent; do not generate a new identity on every task retry. |
| Controlled worker | Journal path, process/thread/event-loop ownership | Provision deliberately; restart with `require_existing=True`. |
| Aegentra | Reservation, unresolved scope, observations, event history | Every consequential route must cross this boundary. |
| Provider adapter | Request correlation and finality semantics | Observation is read-only; absence is not finality unless late execution is excluded. |
| Operator | Investigation and escalation | Preserve evidence; structural health does not settle a payment. |

The local reservation commits before the possible provider write. The
workflow store, authorization service, journal, and provider do **not** share
a transaction. An approval can change after a check; another component may
already have acted. Those gaps belong in the application's acceptance review,
not inside a claim of end-to-end atomicity.

An application with many tenants may partition workers by journal, but this
version does not coordinate active owners across hosts. A local advisory lock
is not a distributed lease or a failover protocol.

## 2. A changed approval cannot amend an in-flight intent

The finance team approves EUR 50. The provider applies it, but the worker sees
no acknowledgment. A revised amount or approval is a new application decision,
not a way to rewrite the reserved operation.

```python
import asyncio
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from aegentra import ConfirmedApplied, EffectScope, IntentConflict, Operation, Runtime, Unresolved
from aegentra.sandbox import RefundLedger, RefundTool, Scenario


async def run(root):
    ledger = RefundLedger(root / "provider.db")
    approved = Operation(
        "credit-42",
        EffectScope("acme", "payments-eu", "invoice-42", "refund"),
        "finance-approval-42",
        {"amount_minor": 5000, "currency": "EUR"},
    )
    tool = RefundTool(ledger, Scenario.LOST_ACKNOWLEDGMENT)
    with Runtime(root / "journal.db") as runtime:
        assert isinstance(await runtime.perform(approved, tool=tool), Unresolved)
        history = runtime.events(approved.key)
        for amended in (
            replace(approved, arguments={"amount_minor": 7000, "currency": "EUR"}),
            replace(approved, approval_ref="amended-approval"),
        ):
            try:
                await runtime.perform(amended, tool=tool)
            except IntentConflict:
                pass
            else:
                raise AssertionError("An in-flight intent was silently amended.")
        assert runtime.events(approved.key) == history
        assert isinstance(await runtime.reconcile(approved.key, tool=tool), ConfirmedApplied)
    assert len(ledger.refunds()) == 1


with TemporaryDirectory() as directory:
    asyncio.run(run(Path(directory)))
```

Reconciliation establishes what happened to the **old** approval. It does not
authorize another payment under the amendment. Approval revocation cannot undo
an already committed provider effect.

## 3. Isolate obligations without freezing unrelated accounts

Invoice numbers can collide across tenants and provider accounts. An unresolved
European payment must block an alternate route to that same effect, without
globally stopping unrelated accounts.

```python
import asyncio
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from aegentra import BlockedByUnresolvedEffect, ConfirmedApplied, EffectScope, Operation, Runtime
from aegentra.sandbox import RefundLedger, RefundTool, Scenario


async def run(root):
    ledger = RefundLedger(root / "provider.db")
    original = Operation(
        "credit-42",
        EffectScope("acme", "payments-eu", "invoice-42", "refund"),
        "approval-42",
        {"amount_minor": 5000, "currency": "EUR"},
    )
    with Runtime(root / "journal.db") as runtime:
        await runtime.perform(original, tool=RefundTool(ledger, Scenario.LOST_ACKNOWLEDGMENT))
        blocked = await runtime.perform(
            replace(original, operation_id="planner-new-id"),
            tool=RefundTool(ledger, name="refund_order"),
        )
        assert isinstance(blocked, BlockedByUnresolvedEffect)
        for scope in (
            replace(original.scope, account="payments-us"),
            replace(original.scope, tenant="other-company"),
        ):
            result = await runtime.perform(replace(original, scope=scope), tool=RefundTool(ledger))
            assert isinstance(result, ConfirmedApplied)
    assert {(item.key.tenant, item.key.account) for item in ledger.refunds()} == {
        ("acme", "payments-eu"),
        ("acme", "payments-us"),
        ("other-company", "payments-eu"),
    }


with TemporaryDirectory() as directory:
    asyncio.run(run(Path(directory)))
```

These are trusted business namespaces, not access-control checks. Selecting a
different tenant/account to evade a blocker is an application isolation failure.
The [scope-design contribution](https://github.com/DebasishMaji/Aegentra/issues/10)
tracks the separate problem of choosing resource/effect granularity.

## 4. Deploy a new worker without acquiring new dispatch authority

Run the process-level handoff:

```sh
uv run python examples/deployment_handoff.py
```

The parent persists a lost acknowledgment. A separately spawned worker is
refused while that parent owns the journal. After the owner closes, a fresh
process opens the **same** journal with `require_existing=True` and confirms the
provider's existing effect. The independently read provider count remains one.
The child has a bounded lifetime and never inherits an open runtime connection.

| Deployment condition | Correct action |
|---|---|
| Previous owner is still live | Keep ownership refusal; do not remove its lock file. |
| Owner exited; original journal is present | Reopen that journal and reconcile the original operation. |
| New adapter name/contract differs | Retain a compatible original adapter or stop; `AdapterMismatch` is not a request to submit again. |
| Journal mount is absent | Fail startup; a graph checkpoint alone is not the obligation ledger. |
| Only an inspection archive is available | Audit and investigate; it cannot be promoted to dispatch authority. |

Schema upgrades and provider-contract upgrades are separate. Updating the
journal layout does not rewrite the pinned adapter contract or establish that a
new endpoint observes the same request. See [storage operations](operations.md)
before planning version rollback.

## 5. Cancel a task without interpreting cancellation as non-execution

During shutdown, a provider may already have committed while its coroutine is
still waiting to return. Cancel and await the active task before closing the
runtime; preserve the unknown reservation for the next owner.

```python
import asyncio
from contextlib import suppress
from pathlib import Path
from tempfile import TemporaryDirectory

from aegentra import ConfirmedApplied, EffectScope, Knowledge, Operation, Runtime
from aegentra.sandbox import RefundLedger, RefundTool


async def run(root):
    entered = asyncio.Event()
    ledger = RefundLedger(root / "provider.db")
    operation = Operation(
        "credit-42",
        EffectScope("acme", "payments-eu", "invoice-42", "refund"),
        "approval-42",
        {"amount_minor": 5000, "currency": "EUR"},
    )

    class SlowAcknowledgment(RefundTool):
        async def execute(self, record):
            await super().execute(record)
            entered.set()
            await asyncio.Event().wait()
            raise AssertionError("The controller should cancel this wait.")

    path = root / "journal.db"
    with Runtime(path) as runtime:
        task = asyncio.create_task(runtime.perform(operation, tool=SlowAcknowledgment(ledger)))
        try:
            await asyncio.wait_for(entered.wait(), timeout=5)
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
        assert runtime.inspect(operation.key).knowledge is Knowledge.UNKNOWN
    with Runtime(path, require_existing=True) as replacement:
        result = await replacement.reconcile(operation.key, tool=RefundTool(ledger))
        assert isinstance(result, ConfirmedApplied)
    assert len(ledger.refunds()) == 1


with TemporaryDirectory() as directory:
    asyncio.run(run(Path(directory)))
```

This is ordered cooperative shutdown, not a way to cancel the remote payment.
Abrupt process-exit coverage is a separate part of the test suite.

## 6. Budget evidence gathering at the correct layer

A support escalation may allow two observations before handing the case to an
operator. That allowance counts started `observe` calls, not every HTTP request
an adapter might make internally.

```python
import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory

from aegentra import EffectScope, Observation, Operation, RecoveryBudget, Runtime, Unresolved
from aegentra.sandbox import RefundLedger, RefundTool, Scenario


async def run(root):
    reads = []
    ledger = RefundLedger(root / "provider.db")
    operation = Operation(
        "credit-42",
        EffectScope("acme", "payments-eu", "invoice-42", "refund"),
        "approval-42",
        {"amount_minor": 5000, "currency": "EUR"},
    )

    class TwoReadsPerObservation(RefundTool):
        async def observe(self, record):
            for endpoint in ("request-status", "ledger-status"):
                self.ledger.observe(record)
                reads.append(endpoint)
            return Observation.unknown(record, reason="Application policy requires more evidence.")

    tool = TwoReadsPerObservation(ledger, Scenario.LOST_ACKNOWLEDGMENT)
    with Runtime(root / "journal.db") as runtime:
        await runtime.perform(operation, tool=tool)
        result = await runtime.recover(
            operation.key, tool=tool, budget=RecoveryBudget(max_observations=2)
        )
        assert isinstance(result, Unresolved)
        assert len(reads) == 4
        assert runtime.events(operation.key)[-1].kind == "recovery_exhausted"
    assert len(ledger.refunds()) == 1


with TemporaryDirectory() as directory:
    asyncio.run(run(Path(directory)))
```

The two named reads model an adapter's internal endpoints; they are local
provider queries here. Transport timeouts, rate limits, retries of **read-only**
requests, and request accounting remain adapter-owned. Deadlines are cooperative,
not preemption of a blocked system call. Escalation does not free the scope.

## 7. Make a read-only adapter contract independently falsifiable

A reconciliation method that secretly writes can create a second effect even
when the runtime never calls `execute` twice. Retain this negative control in
adapter review instead of trusting a method name.

```python
import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory

from aegentra import EffectScope, Observation, Operation, Runtime
from aegentra.sandbox import RefundLedger, RefundTool, Scenario


async def run(root):
    executes = []
    ledger = RefundLedger(root / "provider.db")
    operation = Operation(
        "credit-42",
        EffectScope("acme", "payments-eu", "invoice-42", "refund"),
        "approval-42",
        {"amount_minor": 5000, "currency": "EUR"},
    )

    class IncorrectObserver(RefundTool):
        async def execute(self, record):
            executes.append(record.key)
            return await super().execute(record)

        async def observe(self, record):
            self.ledger.submit(record, state="applied")  # Deliberate contract violation.
            return Observation.unknown(record, reason="Incorrect adapter wrote during lookup.")

    tool = IncorrectObserver(ledger, Scenario.LOST_ACKNOWLEDGMENT)
    with Runtime(root / "journal.db") as runtime:
        await runtime.perform(operation, tool=tool)
        await runtime.reconcile(operation.key, tool=tool)
    assert len(executes) == 1
    assert len(ledger.refunds()) == 2  # Independent oracle exposes the broken adapter.


with TemporaryDirectory() as directory:
    asyncio.run(run(Path(directory)))
```

This adapter is intentionally invalid. The runtime cannot inspect a provider's
network implementation or make side effects impossible inside arbitrary Python.
Adapter acceptance therefore needs independent effect counts, not only assertions
about which SDK method ran. The [adapter guide](adapters.md) covers the different
failure of falsely declaring a late request finally absent.

## 8. Separate operational telemetry from incident evidence

Default payload omission is not anonymization. Tenant/resource identifiers,
approval references, and adapter reasons can contain sensitive data. Use a
small application-owned telemetry allowlist; keep detailed evidence in a
separately access-controlled incident path.

```python
import asyncio
import json
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from aegentra import EffectScope, Operation, Runtime
from aegentra.sandbox import RefundLedger, RefundTool, Scenario


async def run(root):
    sensitive = "synthetic-internal-case-identifier"
    ledger = RefundLedger(root / "provider.db")
    operation = Operation(
        "credit-42",
        EffectScope("acme", "payments-eu", "invoice-42", "refund"),
        "approval-42",
        {"amount_minor": 5000, "currency": "EUR"},
    )

    class DetailedAdapter(RefundTool):
        async def execute(self, record):
            observation = await super().execute(record)
            return replace(observation, reason=sensitive)

    with Runtime(root / "journal.db") as runtime:
        result = await runtime.perform(
            operation, tool=DetailedAdapter(ledger, Scenario.LOST_ACKNOWLEDGMENT)
        )
        record = runtime.inspect(operation.key)
        safe_event = {
            "component": "payment-obligation",
            "knowledge": record.knowledge.value,
            "phase": record.phase.value,
        }
        assert sensitive in repr(result)
        assert sensitive not in json.dumps(safe_event)
        assert set(safe_event) == {"component", "knowledge", "phase"}


with TemporaryDirectory() as directory:
    asyncio.run(run(Path(directory)))
```

This intentionally omits per-customer correlation. Add an application-controlled
correlation identifier only after assessing its disclosure/cardinality risk.
Never forward arbitrary exception strings or traces to public dashboards.
The [unresolved-age report proposal](https://github.com/DebasishMaji/Aegentra/issues/12)
is separate tooling work, not an existing monitoring service.

## 9. A confirmed refund does not commit the rest of the workflow

After payment confirmation, the application may still need a customer message,
an accounting entry, or a case update. Retrying that workflow stage must not
reinterpret the already-confirmed payment as a new authorized refund.

```python
import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory

from aegentra import ConfirmedApplied, EffectScope, Operation, Runtime
from aegentra.sandbox import RefundLedger, RefundTool


async def run(root):
    ledger = RefundLedger(root / "provider.db")
    operation = Operation(
        "credit-42",
        EffectScope("acme", "payments-eu", "invoice-42", "refund"),
        "approval-42",
        {"amount_minor": 5000, "currency": "EUR"},
    )
    with Runtime(root / "journal.db") as runtime:
        confirmed = await runtime.perform(operation, tool=RefundTool(ledger))
        assert isinstance(confirmed, ConfirmedApplied)
        try:
            raise ConnectionError("Simulated CRM outage after payment confirmation.")
        except ConnectionError:
            replayed = await runtime.perform(operation, tool=RefundTool(ledger))
        assert replayed == confirmed
    assert len(ledger.refunds()) == 1


with TemporaryDirectory() as directory:
    asyncio.run(run(Path(directory)))
```

The exception represents the separate CRM stage, not a swallowed provider error.
No CRM connector is included. Each independently authorized external effect
needs its own application identity and adapter; there is no cross-provider
transaction or automatic compensation.

An applied receipt describes a historical effect. A later dispute, reversal,
or account-balance change does not make that historical dispatch never happen.
Do not overwrite a settled operation to represent a new business event.

## 10. Authenticate an archive transfer without granting restore authority

The SDK's SHA-256 receipt detects a content mismatch; it does not authenticate
who supplied the receipt. An application can place an archive digest and purpose
inside an authenticated envelope before transferring evidence.

```python
import hashlib
import hmac
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from aegentra import Inspection, Runtime, snapshot_database

with TemporaryDirectory() as directory:
    root = Path(directory)
    live, archive = root / "journal.db", root / "incident.db"
    with Runtime(live):
        pass
    snapshot_database(live, archive)
    key = os.urandom(32)  # Test-only; production key distribution is application-owned.
    envelope = json.dumps(
        {
            "sha256": hashlib.sha256(archive.read_bytes()).hexdigest(),
            "purpose": "inspection-only",
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode()
    tag = hmac.digest(key, envelope, "sha256")
    received_bytes, received_tag = envelope, tag
    if not hmac.compare_digest(received_tag, hmac.digest(key, received_bytes, "sha256")):
        raise ValueError("Untrusted evidence envelope.")
    verified = json.loads(received_bytes)
    assert verified["purpose"] == "inspection-only"
    assert verified["sha256"] == hashlib.sha256(archive.read_bytes()).hexdigest()
    assert not hmac.compare_digest(tag, hmac.digest(key, envelope + b" ", "sha256"))
    with Inspection(archive) as evidence:
        assert evidence.status()["healthy"]
```

The archive is closed while its bytes are read. Never use raw file-descriptor
reads of an existing live main database in a process with SQLite connections;
doing so can release process-wide SQLite locks.

This is a shared-secret authentication example, not a digital signature,
encryption system, key-management service, or new SDK format. Both parties must
protect and authenticate the key through a separate channel. Authentication
does not establish provider truth, archive freshness, or completeness of an
incident history. It also never changes the archive's inspection-only status.
Use the [transfer receipt recipe](recipes.md) and [incident runbook](operations.md)
for the SDK's own integrity and evidence-preservation contracts.
