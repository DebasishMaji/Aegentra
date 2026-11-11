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

