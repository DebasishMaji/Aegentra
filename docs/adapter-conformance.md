# Failure-oriented sandbox adapter checks

```sh
uv run python examples/adapter_conformance.py
uv run pytest tests/test_adapter_conformance.py
```

`check_adapter(factory, directory)` is an **example-level**, offline scaffold.
The factory receives a separate `RefundLedger` and a scripted sandbox scenario
and supplies a `Tool`. The directory must be new, empty, and disposable. There
is no production connector registry, provider credential, model, or network.

The runner checks invalid intent before reservation; commit with lost
acknowledgment; alternate proposals blocked by the unresolved scope; reopen
against the same live journal; original adapter contract binding; delayed
visibility; and final receipt agreement with the independent provider ledger.
It compares complete committed provider request rows before and after each
observation, including rejected requests that do not change refund or pending
counts: an observer must not mutate provider state. The comparison uses a
separate read-only SQLite connection to the sandbox ledger.

Scripted wrappers interrupt before submission, after submission, and by caller
cancellation after a synchronized commit. Errors/cancellation must propagate;
the original reservation stays unknown and a new proposal cannot dispatch.
An empty lookup after the pre-submit interruption remains unknown, even though
the scenario driver knows it sent nothing. Cancellation waits are bounded and
cancelled tasks are awaited before closing the runtime.

Focused negative controls supply observers that write applied or rejected
requests and one that falsely labels a pending request finally absent. Rejected
writes are checked at every observation boundary, including before and after
delayed completion and in each interruption trace. The scaffold must fail those
named checks. The provider intentionally does not deduplicate repeated writes,
so a broken adapter cannot hide duplicate effects behind provider-side idempotency.

Passing covers only these scripted traces and this fake provider's authoritative
receipt/visibility assumptions. It does not authenticate a real source, prove
endpoint finality, certify an adapter, model arbitrary cancellation behavior,
or establish production readiness. No provider write is retried. Adapt the
scenario driver and independent effect oracle to a separately reviewed provider
contract rather than pointing this refund scaffold at a real service.

See [authoring observation contracts](adapters.md),
[execution semantics](semantics.md), and [read-only recovery](recovery.md).
