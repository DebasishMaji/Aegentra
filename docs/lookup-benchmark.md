# Local unresolved-scope lookup measurements

```sh
uv run python examples/benchmark_scope_lookup.py --records 100 --samples 100
uv run python examples/benchmark_scope_lookup.py --records 100 1000 10000 --samples 200 --seed 7
```

This opt-in, standard-library experiment measures `Runtime.find_unresolved` and
`Inspection.find_unresolved` in fresh temporary local SQLite journals. One fourth
of the seeded records remain unknown; the rest are finally excluded by a
deterministic stub that never contacts a provider. Seed controls insertion order,
not wall-clock results. Large runs are deliberately outside routine CI.

Provisioning and seeding are reported separately as `seeding_ns`. Each reader
measures an exact hit, a settled miss, an absent miss, and same-resource lookups
under different tenant/account values. Returned operation keys are checked
outside each timed interval, and adapter counters must not change during
lookups. No provider is connected or called.

JSON includes sample counts, Python/SQLite/OS versions, seed, record count,
requested padding bytes, and encoded unresolved-payload size. Padding is ASCII;
the settled payload is one byte larger because JSON `false` is longer than
`true`. Timings include the lookup call and its Python/SQLite overhead, but not
result validation. There is no warmup subtraction or hard CI latency threshold.

Median uses `statistics.median`. P95 uses **nearest rank**: sort `n` samples and
take the element at one-based rank `ceil(0.95 * n)`. A single sample therefore
has the same median and p95. Samples share local cache/filesystem conditions;
they are not independent population estimates or universal latency promises.

`Inspection` holds a pinned view throughout measurement; a live runtime lookup
is point-in-time. There are no concurrent writers here, so this experiment does
not measure update freshness or read-to-action coordination. Neither an empty
lookup nor a fast response authorizes a new provider effect.

The small smoke test checks lookup correctness and percentile calculation, not
speed. This is separate from the versioned [failure laboratory](laboratory.md),
which remains unchanged. Record hardware/filesystem conditions when comparing
your own runs, and retain [inspection freshness](inspection.md) and
[scope boundaries](semantics.md#locate-an-unresolved-operation-by-scope).
