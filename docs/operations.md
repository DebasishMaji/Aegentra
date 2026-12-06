# Embedded-worker operations

This is an operational baseline for a research-alpha SDK, not a production
certification, distributed runtime, or disaster-recovery service.

## Provision once; fail closed on worker startup

Provision a new journal deliberately, before admitting business writes:

```python
from aegentra import Runtime

with Runtime("/srv/agent/obligations.sqlite3"):
    pass
```

Production workers should then open it with:

```python
with Runtime("/srv/agent/obligations.sqlite3", require_existing=True) as runtime:
    # Perform only application-approved operations through the trusted adapter.
    pass
```

`require_existing=True` rejects missing files and uninitialized databases. It
does not authenticate a volume, detect replacement by another valid live
journal, or establish that the file contains all prior provider effects.
Do not implement a fallback that creates a new file, chooses a fresh namespace,
or invents new operation IDs after an open/recovery error.

Existing database files are opened only through SQLite. Opening and closing a
raw descriptor, even just to check permissions, can release another connection's
process-wide POSIX locks; see [SQLite's locking caveat, section 2.2](https://www.sqlite.org/howtocorrupt.html).
Do not independently open/read/close a live database in the same process.
Use `Inspection` and the snapshot API for diagnostics and captures.

Deliberate first-time provisioning creates a private `0600` empty file in the
same directory, closes its descriptor, and publishes it with an exclusive hard
link. The temporary name is removed before SQLite connects. A concurrent
provisioner's file is never overwritten and still undergoes normal format
validation. Existing permissions are preserved; writable startup rejects files
without effective-user read/write access. Provisioning installs an empty file,
not an initialized schema, a recovery copy, or proof of a journal's identity.

One runtime owns a journal, in one process, thread, and event loop. Await or
cancel its active operations before closing it. Offloaded operator work must
construct its own `Inspection` in the receiving thread, not share an existing
connection. Ownership locks are advisory; do not remove the retained `.lock`
file or let other applications mutate the database.

Use a trusted local filesystem with SQLite WAL support, reliable synchronization,
hard-link support for first-time provisioning and snapshots, and directory-sync
support for snapshot publication. Do not deploy on
a network share, synchronize live files with a file-sync agent, or swap database
files underneath open connections. WAL activation is checked, but that cannot
prove the hardware honors durable writes.
Do not use hard-link aliases for live SQLite files: aliases can select different
WAL/lock paths. `Runtime` and `Inspection` reject multiply-linked database files
with `RuntimeUsageError` before SQLite opens them. Snapshot capture rejects them
with `SnapshotUsageError`, including before reading the source. Both the original
name and its alias are refused: link count cannot establish which filename owns
the authoritative WAL. Read-only inspection archives also require an unaliased
database file. Normal symlinks are resolved to their target and remain supported.
Database paths must resolve to regular files: directories, FIFOs, sockets, and
devices are rejected before SQLite opens them. This avoids treating a pipe as
storage and potentially blocking during open; it does not authenticate a file.

This checks the current link count, not history completeness, a WAL's identity,
or filesystem changes after opening. Do not repair failures by blindly deleting
aliases or sidecars. Stop affected workers, preserve the files, and establish the
authoritative database/WAL pair before reopening. No automatic repair or choice
of an authoritative filename is performed. Snapshot capture also reserves
case-folded source/sidecar destinations, including on case-sensitive disks.

## Read-only diagnostics

Existing journals must retain a nonpartial unique operation-key index with
`BINARY` collation on tenant, account, and operation ID. The unresolved-scope
index also requires `BINARY` collation on every scope component. Matching column
names and schema markers are not sufficient: case-insensitive indexes can alias
distinct application identities. Runtime startup, inspection, and capture reject
these incompatible indexes with `JournalVersionError`; no automatic schema
repair is attempted. This checks declared index metadata, not authenticity or
complete history. Keep database files trusted and do not edit schema manually.

```sh
aegentra status /srv/agent/obligations.sqlite3 --timeout 5
aegentra list /srv/agent/obligations.sqlite3 --limit 100
aegentra trace /srv/agent/obligations.sqlite3 \
  --tenant shop --account payments --operation-id approved-refund-42 --limit 100
```

These commands never create or migrate the journal and do not acquire its writer
ownership lock. `status` reports a SQLite quick check, foreign-key check,
operation counts by knowledge, and event count/watermark in one pinned read view.
`healthy=true` means these structural checks passed, **not** that a provider
effect is settled, an approval is valid, or the journal has a complete history.
Use the adapter and the existing reconciliation API for business evidence.

JSON goes to stdout; operational errors go to stderr with exit 1; invalid
arguments exit 2. Failed structural checks emit JSON with `healthy=false` and
exit 3. The laboratory/testing commands also retain their documented exit-3
invariant-violation behavior. Arguments and receipts require `--include-payload`;
identifiers, approval references, and reasons can still be sensitive.

## Bounded unresolved-age report

The checkout example [unresolved_summary.py](../examples/unresolved_summary.py)
aggregates unknown operations through one read-only, pinned `Inspection`:

```sh
uv run python examples/unresolved_summary.py /srv/agent/obligations.sqlite3 \
  --max-records 10000 --max-seconds 1 --page-size 100 \
  --as-of 2026-12-05T12:00:00+00:00
```

Omit `--as-of` to use UTC now after opening the inspection. This sets the age
reference only; it does not rewind journal state. Age starts at the
journal's `created_at`, not provider completion or the last recovery attempt.
`updated_at` records journal activity, including reconciliation, not the time
the provider's state last changed.
Per-record ages are floored to whole seconds; `mean` is the floored mean of
those integer ages. Malformed, timezone-naive, unrepresentable, and future
timestamps are counted separately and excluded from age statistics. With no
valid ages, the youngest, oldest, and mean are JSON `null`, not zero.

`complete=false` means `unresolved_count` is only an observed lower bound and
age statistics describe only that subset. `stop_reason` distinguishes record
and time budgets from a complete scan. Do not publish partial counts as total
backlog gauges or interpret a partial zero as an empty journal. Exit 0 means
the report was generated, not that its scan completed; consumers must check
`complete`. Errors exit 1 and invalid arguments exit 2.

The record cap bounds processed records; pagination may fetch one lookahead
record. The cooperative time budget starts after inspection setup, checks
between reads and records, and cannot preempt a blocked SQLite call or bound
SQL work. The report holds the inspection's existing view, even if a worker
settles an operation meanwhile. Reopen for later commits and keep read views
short to avoid retaining WAL pages. Reports from inspection archives describe
archived obligations, not the live worker's backlog.

Default JSON contains no operation, tenant, account, resource, approval,
payload, receipt, or adapter-reason fields. Aggregates can still disclose
activity volumes; control access to them. The reader does not invoke providers,
retry, settle, expire, or delete obligations. Old age is not non-execution
evidence or permission to write again. Investigate old unresolved work using
the original adapter and scoped provider evidence.

## Consistent inspection snapshots

```sh
aegentra snapshot /srv/agent/obligations.sqlite3 \
  --out /srv/archives/obligations-incident.sqlite3 --timeout 30
aegentra status /srv/archives/obligations-incident.sqlite3
```

```python
from aegentra import Inspection, snapshot_database

receipt = snapshot_database("obligations.sqlite3", "incident.sqlite3")
print(receipt.as_dict())
with Inspection("incident.sqlite3") as reader:
    print(reader.status())
```

The destination directory must already exist and be trusted. Every snapshot
contains the **entire database: all tenants/accounts, raw arguments, receipts,
and events**, even when later inspection selects one tenant. This is not a
redacted or tenant-scoped export. New artifacts are mode `0600`; protect archive
directories, transfers, and any copied receipts as well.

Capture uses SQLite backup from a pinned read transaction, including committed
WAL content while a writer remains active. `Inspection.snapshot()` captures that
inspection's existing view, not commits that occurred after it opened. A long
read view can retain WAL pages; keep inspections short and monitor disk space.

The copy is integrity/foreign-key checked, converted to standalone rollback
journaling, tagged inspection-only, hashed, file-synced, and published with an
exclusive atomic hard link followed by directory sync. Existing targets,
including dangling symlinks, are never overwritten. A distinct application ID
and unsupported-for-writers version marker quarantine it; both current and
pre-hardening writers reject it. Only inspection reads understand the artifact.
Capture refuses to relabel an existing snapshot as new live evidence.

The receipt includes the snapshot ID, creation timestamp, original schema,
captured global event watermark, byte count, and SHA-256 checksum. Creation time
is not a provider-state timestamp; the checksum is not a signature or a
tamper-proof audit. Retain the receipt independently if you need to compare
archive integrity after transfer.

`snapshot_database` and the snapshot command use one deadline from capture entry,
including source validation, backup, integrity checks, hashing, and publication.
Source validation does not give copying a fresh budget. SQLite lock waits are
limited to the smaller of the remaining budget (rounded up to milliseconds) and
the connection's existing busy timeout. An earlier storage error still propagates;
this does not add retries. `Inspection.snapshot()` starts its budget when called,
because the inspection's source view is already open.

Budgets remain cooperative: SQLite VM checks, backup chunks, and hashing check
the deadline. They cannot preempt a blocked operating-system call or impose an
exact wall-clock limit on source opening, disk I/O, or synchronization. On failure,
private temporary files are cleaned up. **Failure after atomic publication can
leave a complete artifact without a successful receipt**, for example if
directory sync fails. Preserve and investigate it; do not overwrite or delete a
potentially consumed archive automatically.

The Linux/macOS interrupt regression synchronizes a child inside backup before
publication, then sends `SIGINT` to that exact process. On that path, Python's
`KeyboardInterrupt` unwinds capture, removes only private temporary artifacts,
and leaves source operations/events plus unrelated or competing files intact.
This is not a promise for hard kills, blocked filesystem calls, or interrupts
after atomic publication: a complete destination may already exist without a
success receipt. No production signal handler or global cancellation policy is
installed by the SDK.

## Incident triage: preserve evidence before changing state

Start with the exact exception type or outcome, SDK/Python/SQLite versions,
worker identity, and original operation key. Record only synthetic or
appropriately protected evidence; identifiers and adapter reasons are not
automatically safe to paste into an issue.

| Symptom | Safe next step | Do not do this |
|---|---|---|
| `Unresolved` or `recovery_exhausted` | Retain the original key/scope and use the original adapter for a deliberate, bounded read-only lookup. Escalate an unavailable evidence source. | Treat a polling deadline as proof of failure or issue a replacement write. |
| `JournalInUse` | Establish whether another worker legitimately owns this journal; coordinate shutdown before reopening. A separate `Inspection` can audit a valid journal without its writer lock. | Delete the retained `.lock` file, kill unrelated workers, or choose another journal to evade ownership. |
| Missing file with `require_existing=True` | Stop dispatch and verify the configured path/mount with the application owner. Preserve any remaining journal/WAL evidence. | Bootstrap an empty journal or choose a fresh operation identity automatically. |
| `JournalVersionError` | Record the version and refused schema/index condition. Stop affected writes and use a supported, explicitly reviewed migration path if one exists. | Edit schema/version markers until admission succeeds. |
| `RuntimeUsageError` naming a hard link or nonregular path | Stop affected workers and establish the authoritative regular file and its WAL. Preserve aliases until their relationship is understood. | Blindly unlink aliases, remove sidecars, or open a FIFO/device directly. |
| Ownership/thread/loop usage error | Route work back to the runtime's owning process, thread, and loop; await active tasks before close. | Disable SQLite thread checks or offload the same runtime into a worker thread. |
| `EvidenceMismatch`, `AdapterMismatch`, or `IntentConflict` | Compare the trusted adapter/version and original approved intent without exposing payloads. Treat this as a contract/configuration discrepancy. | Weaken identity checks, silently rebind the operation, or normalize an amount to make a retry pass. |
| Capture failed and destination exists | Protect the artifact and collect the error/target metadata. Publication may have completed before directory sync or the final deadline check failed. | Overwrite/delete a potentially consumed artifact or announce a successful capture without its receipt. |

`healthy=true` reports structural checks, not provider settlement. A blocked
proposal belongs to the original operation's event history; it is not a queued
replacement that will execute after reconciliation. Diagnosis must not itself
turn into a business write.

For a reproducible sandbox starting point, use the
[adapter walkthrough](adapters.md#check-the-distinctions-offline), then the
[bounded recovery guide](recovery.md). For CLI error routing, use the
[status recipe](recipes.md#consume-status-without-confusing-failure-classes).
If a journal cannot be opened, these recipes are not permission to repair it
in place; preserve authoritative evidence and involve the application owner.

## Recovery and production acceptance

An old journal can omit a reservation whose external effect already happened.
Opening that old state as live authority can authorize a duplicate write.
There is deliberately **no snapshot promotion, automatic restore, downgrade,
pruning, or operator override API**. Do not edit snapshot markers to bypass the
guard, copy an old live database into service, or copy just a WAL database's main
file as a backup.

For an interrupted but intact journal, restart the worker against the same live
file with `require_existing=True`, preserve operation IDs/contracts, and
reconcile through the original adapter. For missing/corrupt state, stop dispatch,
preserve available journal/WAL/provider evidence, and involve the application
owner in reconstructing authoritative state. This library does not automate
that reconstruction or claim uninterrupted availability after data loss.

Before accepting a deployment, exercise the actual provider's ambiguous outcomes,
restart/reconciliation, cancellation, volume loss, operator access, and disk-full
behavior. Establish alerts for unresolved age/counts, storage errors, WAL/disk
growth, and archive failures. Enforce payload/storage quotas in the application.
Manage encryption at rest, access control, audit export, retention, and credential
handling externally. No compliance attestation or provider-specific production
validation is implied by this local-storage baseline.

## Application integration review

Review the application and its actual provider, not only the SDK test suite.
For each row, retain a synthetic trace, the observed external effects, and the
decision made. An unchecked assumption is an open deployment question, not a
reason to bypass a fail-closed error.

| Boundary | Acceptance evidence to collect |
|---|---|
| Approved intent | Reject a modified amount, currency, approval, or payload under the same operation key; establish authorization before constructing the operation. |
| Business identity | Two tool names for the same consequential effect map to the same trusted scope; an alternate proposal is blocked while the original is unknown. |
| Independent operations | Unrelated scopes can proceed; after settlement, another write still needs new, independently validated authorization. Scope release is not permanent deduplication. |
| Provider evidence | A late commit and an empty non-final lookup remain unknown until authoritative evidence is available. Count provider effects independently of returned labels. |
| Adapter evolution | Reconciliation with another adapter name/version fails rather than silently changing the meaning of the recorded operation. |
| Crash and restart | Restart after a possible send using the same live journal and key, with `require_existing=True`; read-only reconciliation must not dispatch again. |
| Lost or wrong volume | Missing/uninitialized state stops dispatch. Validate volume identity externally: `require_existing` cannot recognize another valid but incomplete journal. |
| Worker ownership | Parallel proposals and cancellation preserve reservations. Runtime use remains in its owning process/thread/loop; shutdown awaits active calls. |
| Operator access | Diagnostic code never settles effects. Exports omit payloads by default; archives and receipts are protected because captures contain every tenant. |
| Storage failure | Exercise the actual filesystem and disk/WAL limits. Snapshot failures must not overwrite existing artifacts or imply a successful receipt. |

Use the [adapter counterexample](adapters.md#counterexample-a-false-finality-assertion-defeats-the-boundary)
as a negative control: a false provider assertion must not disappear behind
green client labels in the application's evaluation. Use
[runnable recipes](recipes.md) for controlled starting traces, not as evidence
that a real provider or deployment has been validated.

Document remaining liveness and recovery limits explicitly. This alpha has no
generic write retry, restore/promotion mechanism, distributed lease, or atomic
transaction spanning provider and journal. Application acceptance is not a
library certification or evidence of research novelty.
