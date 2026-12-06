# Choosing a business-effect scope

The application authenticates the approval and chooses exact identity, payload,
and scope before constructing an `Operation`. Tool names identify adapters;
operation keys identify approved intents; scopes identify conflicts between
possibly unresolved effects. None is inferred from model text.

| Application requirement | Identity and scope choice | While the first effect is unresolved |
|---|---|---|
| Two routes propose the same approved refund | Retain the approved operation identity. Both routes map to `(shop, payments, order-42, refund)`; reconciliation uses the original adapter contract. | A fresh operation ID on the alternate route is blocked. |
| Two independently approved partial refunds must not overlap | Distinct operation IDs/approvals, but deliberately share the order-level scope. | The second partial refund is blocked even though legitimately authorized. |
| Independent partial intents may overlap under application rules | Distinct operation IDs/approvals and application-defined resources such as `order-42/partial-A` and `order-42/partial-B`. Every route for partial A must map to its same resource. | The separate partial can proceed; this trades order-wide exclusion for concurrency. |
| Two distinct orders | Distinct operation IDs and `order-42` versus `order-99` resources. | The second order can proceed. |
| The same resource in distinct tenants/provider accounts | Trusted tenant/account fields differ, with independently validated approvals for each. | The independent namespace can proceed. Namespace selection is not access control. |

Choose order-level serialization if a later partial refund could violate the
order's total-refund budget while an earlier one remains unknown. A narrow
partial-intent scope is appropriate only if the application already establishes
that independence. Do not invent resources, accounts, approvals, or fresh IDs
after a blocker appears to make an uncertain request execute again.

## Run the broad-scope walkthrough

```sh
uv run python examples/refund_scopes.py
```

The existing sandbox owns a separate provider ledger and deliberately does not
deduplicate writes. One refund commits with a lost acknowledgment. An alternate
route and a separately approved partial refund remain blocked at count **1**.
A distinct order, another tenant, and another provider account bring the count
to **4**. Reopening the same live journal and confirming the original leaves
the count at **4**. Only after confirmation does the independently approved
partial execute, producing count **5**. All storage is temporary and offline.

Settlement releases the conflict scope; it is not permanent business
deduplication. Repeating the *same operation identity* returns its recorded
outcome, but a new independently approved operation in a settled scope may
execute. Previously blocked proposals are not automatically dispatched.

The walkthrough's approval references are synthetic labels, not authorization
proofs. Real applications must enforce amounts, cumulative budgets, account
ownership, and endpoint-specific finality. Read [adapter contracts](adapters.md),
[execution semantics](semantics.md), and [read-only recovery](recovery.md).
This research alpha does not infer semantic equivalence or retry provider writes.
