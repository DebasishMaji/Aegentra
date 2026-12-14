# Shipping labels: uncertain creation is not permission to purchase again

Run the offline example from the checkout:

```sh
uv run python examples/shipping_label_recovery.py
```

It uses opaque synthetic shipment identifiers, separate temporary SQLite files
for provider state and the live runtime journal, and no model, credentials,
carrier API, or network. The JSON report counts actual provider submissions,
historical label creations, and still-pending submissions, not successful client
responses. The fake provider deliberately does **not** deduplicate operation IDs.

## Application-owned intent and conflict scope

One business intent is one already-approved label purchase for one shipment/package.
The application supplies the operation ID, approval reference, exact payload, and
scope `demo-merchant / carrier-demo / shipment-a / create-label`. The adapter only
checks the synthetic payload/scope contract; it does not authenticate approval.

`create_shipping_label` and `purchase_shipment_label` are alternate routes to that
same effect and therefore share a scope. A fresh planner call ID cannot bypass
an unresolved purchase. A separately approved `shipment-c` has a different scope
and can proceed while `shipment-b` is pending. Multiple packages require explicit
distinct package intent, not an arbitrary new ID after an error.

## Deterministic walkthrough

| Stage | Provider submissions | Historical labels | Pending |
|---|---:|---:|---:|
| A creates a label; acknowledgment disappears | 1 | 1 | 0 |
| Reopen the same journal and provider state; confirm A by lookup | 1 | 1 | 0 |
| B submits, but creation is delayed | 2 | 1 | 1 |
| Reopen again; B remains unknown and its alternate route is blocked | 2 | 1 | 1 |
| Independently approved C creates a label | 3 | 2 | 1 |
| The scenario driver explicitly advances pending B | 3 | 3 | 0 |
| Read-only reconciliation confirms B; repeating A adds nothing | 3 | 3 | 0 |

The last stage's three labels correspond to A, B, and C, not three
acknowledgments. The example also submits A twice **without** the runtime to a
separate control provider: two submissions create two labels. This control is not
a fair comparison with a competent idempotent client; it exposes whether hidden
provider deduplication could mask a broken boundary.

The original operation must be recovered using its original adapter route/name
and contract version. The alternate route is used only for the blocked fresh
proposal, not to reconcile an intent bound to a different adapter.

## What remains hypothetical

The adapter contract `synthetic-shipping/1` is implemented only by this example.
It assumes authoritative exact lookup by merchant, carrier account, and original
operation ID, with a matching shipment and exact persisted payload digest.
Each applied row represents one durable historical label creation. Duplicate or
mismatching evidence is unknown, not confirmation. A missing row or pending
request is also unknown: it cannot establish that the label will never appear.

`observe` opens a read-only provider connection and neither submits nor advances
requests. Only the scenario driver calls `commit_pending`; this is not hidden
inside recovery. Both provider and runtime are reconstructed against their same
live files to demonstrate persistence, not a process-kill or distributed-system
crash test.

Real carriers may not provide these identities, receipts, visibility guarantees,
or finality semantics. A runtime-bound digest is not receipt authentication.
Provider-side idempotency remains valuable. No carrier integration, production
certification, cross-store transaction, or exactly-once delivery is claimed.
The two SQLite files are intentionally independent, not an atomic unit.

Cancellation, label voiding, refunds, and credits are outside this model. A later
compensation would be a separate historical event; it must not delete an earlier
creation or turn an already-applied observation into final non-execution.
After settlement the scope is released; it is not permanent business
deduplication. The application still decides whether a new purchase is authorized.

## Tests and design credit

`tests/test_shipping_label_recovery.py` checks the trace against independent
provider rows and journal state, rejected scope/payload/route mismatches, and
read-only observation under absent, pending, applied, duplicate, wrong-account,
wrong-payload, and wrong-shipment evidence.

The domain trace builds on
[@chcbz's design suggestion on issue #13](https://github.com/DebasishMaji/Aegentra/issues/13#issuecomment-7438589556).
That was proposed design input, not a claim that the commenter implemented or
independently verified this example.
