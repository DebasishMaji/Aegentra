# Authoring an observation contract

An adapter implements [`Tool`](../src/aegentra/tool.py), but method signatures
alone do not establish that a provider receipt is authoritative. Record your
endpoint, API version, request-correlation scheme, and finality assumptions
before binding the adapter to consequential actions.

The [failure-oriented sandbox scaffold](adapter-conformance.md) exercises a
supplied adapter factory against independent provider effects and includes
deliberately incorrect observers. Passing it is not provider certification.

## Allowed effects and evidence

| Method or observation | Required meaning |
|---|---|
| `validate(operation)` | Synchronous local validation before a new reservation; no provider write. Reject invalid intent rather than normalizing business meaning. |
| `execute(record)` | At most one possible provider write for this dispatch reservation. Use the persisted `record.arguments`, not a caller-owned mutable payload. |
| `observe(record)` | Read-only evidence gathering correlated to the original operation and payload. It must not create, resume, or retry a provider write. |
| `Observation.applied(...)` | A matching historical effect is confirmed; include the matching receipt. A transport-level successful response alone is insufficient. |
| `Observation.not_applied(...)` | This attempt cannot execute, including later. An empty lookup, timeout, or expired client deadline alone is insufficient. |
| `Observation.unknown(...)` | Neither application nor final non-execution has been established. The scope stays reserved. |

The runtime checks operation-key and payload-digest binding. Adapter name and
contract version must match when reconciling an existing operation. These
checks do not authenticate a provider response or verify a business approval.
The application owns the tenant, account, effect scope, operation identity,
approval, and exact payload; the model must not invent them.

For example, a provider contract record should answer:

- Which exact endpoint/version correlates a lookup with the original request?
- Can a negative result be followed by a late commit, and for how long?
- What authoritative state excludes every remaining execution path?
- How are mismatching, duplicate, or partial receipts handled?
- Which cancellation and transport exceptions can occur after a possible send?

If these questions are unresolved, return uncertainty instead of inventing a
final exclusion. Provider-side idempotency remains valuable but is not assumed
by the sandbox below.

## Check the distinctions offline

Run this complete block from the checkout using
`uv run --locked --extra langgraph python`. It uses only disposable sandbox
state; the effect counts come from the provider ledger, not the client labels.

```python
import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory

from aegentra import EffectScope, Knowledge, Operation, Runtime
from aegentra.sandbox import RefundLedger, RefundTool, Scenario


class FailsBeforeSubmit(RefundTool):
    async def execute(self, record):
        raise ConnectionError("Synthetic interruption before provider submission.")


async def demonstrate(root):
    for scenario in (
        Scenario.ACKNOWLEDGED,
        Scenario.LOST_ACKNOWLEDGMENT,
        Scenario.DELAYED_COMMIT,
        Scenario.REJECTED,
    ):
        ledger = RefundLedger(root / f"{scenario}-provider.db")
        operation = Operation(
            "approved-42",
            EffectScope("demo", "payments", "order-42", "refund"),
            "approval-42",
            {"amount_minor": 5000, "currency": "USD"},
        )
        tool = RefundTool(ledger, scenario)
        with Runtime(root / f"{scenario}-journal.db") as runtime:
            await runtime.perform(operation, tool=tool)
            before = len(ledger.refunds())
            if scenario is Scenario.DELAYED_COMMIT:
                assert before == 0 and ledger.pending_count() == 1
                assert runtime.inspect(operation.key).knowledge is Knowledge.UNKNOWN
                ledger.commit_pending(operation.key)
            result = await runtime.reconcile(operation.key, tool=tool)
            expected = (
                Knowledge.NOT_APPLIED_FINAL if scenario is Scenario.REJECTED else Knowledge.APPLIED
            )
            assert result.record.knowledge is expected
            assert len(ledger.refunds()) == (0 if scenario is Scenario.REJECTED else 1)

    ledger = RefundLedger(root / "absent-provider.db")
    tool = FailsBeforeSubmit(ledger)
    with Runtime(root / "absent-journal.db") as runtime:
        try:
            await runtime.perform(operation, tool=tool)
        except ConnectionError:
            pass
        else:
            raise AssertionError("Expected the synthetic interruption.")
        outcome = await runtime.reconcile(operation.key, tool=tool)
        assert outcome.record.knowledge is Knowledge.UNKNOWN
        assert ledger.refunds() == ()
    print("Final receipts, late effects, rejection, and absence remain distinct.")


with TemporaryDirectory() as directory:
    asyncio.run(demonstrate(Path(directory)))
```

In the last case, this scenario driver knows no request was submitted. The
runtime cannot establish that from the durable reservation and empty lookup,
so it deliberately remains uncertain. This is a liveness cost, not a bug to
repair by executing again.

Validation rejection before reservation differs from an exception after a
possible dispatch. The latter preserves uncertainty; adapter exceptions and
caller cancellation propagate. Await cancelled tasks before closing the
runtime. Read [semantics](semantics.md) and [bounded recovery](recovery.md)
before choosing polling behavior. Passing these sandbox cases is not provider
certification, a proof over arbitrary endpoints, or production readiness.

## Counterexample: a false finality assertion defeats the boundary

The runtime cannot discover that an adapter's well-bound observation is false.
This intentionally incorrect adapter labels a pending request finally absent.
It preserves the original operation key and payload digest, so identity binding
cannot detect the lie. Run only in this disposable sandbox.

```python
import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory

from aegentra import EffectScope, Knowledge, Observation, Operation, Runtime
from aegentra.sandbox import RefundLedger, RefundTool, Scenario


class IncorrectAbsenceAdapter(RefundTool):
    async def observe(self, record):
        return Observation.not_applied(
            record, reason="Incorrectly treating a non-final lookup as final absence."
        )


async def demonstrate(root):
    ledger = RefundLedger(root / "provider.db")
    adapter = IncorrectAbsenceAdapter(ledger, Scenario.DELAYED_COMMIT)
    operation = Operation(
        "approved-42",
        EffectScope("demo", "payments", "order-42", "refund"),
        "approval-42",
        {"amount_minor": 5000, "currency": "USD"},
    )
    with Runtime(root / "journal.db") as runtime:
        initial = await runtime.perform(operation, tool=adapter)
        assert initial.record.knowledge is Knowledge.UNKNOWN
        assert ledger.pending_count() == 1
        false_finality = await runtime.reconcile(operation.key, tool=adapter)
        assert false_finality.record.knowledge is Knowledge.NOT_APPLIED_FINAL
        assert runtime.find_unresolved(operation.scope) is None
        ledger.commit_pending(operation.key)
        assert len(ledger.refunds()) == 1
        assert runtime.inspect(operation.key).knowledge is Knowledge.NOT_APPLIED_FINAL
    print("Counterexample retained: provider effect contradicts trusted finality.")


with TemporaryDirectory() as directory:
    asyncio.run(demonstrate(Path(directory)))
```

The journal is structurally valid but its knowledge claim is wrong. The
independent provider effect exposes the contract violation; observing the
client outcome alone would miss it. Do not copy this adapter or weaken checks
to make it appear correct. Real adapters must establish final exclusion from
authoritative endpoint semantics, including pending and late execution.

Settled scope release is conditional on that trusted claim. It is not proof
that a future refund is appropriate, nor is the scope a permanent deduplication
key. Neither the core library nor a generic response-status check can certify
an arbitrary provider's finality semantics.
