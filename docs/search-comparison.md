# A finite reference for heuristic fault search

```sh
uv run python examples/compare_fault_search.py > comparison.json
uv run pytest tests/test_fault_search_comparison.py
```

This opt-in experiment compares the unchanged `FaultSearchAgent` with short
schedule enumeration under `refund-adversary/1`. It uses no model, external
service, new provider, or production journal. Defaults enumerate all **25
schedules** of length 0 or 1 across all five scenarios, with two targets and a
100-trial enumeration allowance. Each target gets the identical schedule prefix
and fresh provider/journal state for every trial.

## What is actually finite

The alphabet is exactly `observe`, `advance`, `restart`, and `replan`, in that
order. These actions have **no configurable arguments** in this harness:
`advance` commits the pending original request once; `replan` uses the fixed
alternate adapter/intent and only proposes while the client is unresolved.
There are no variable advance ticks, replan flags, or concurrency schedules.
The [existing harness](adversarial-testing.md#versioned-harness-refund-adversary1)
defines the fixed identity, payload, independent oracle, and final horizon.

Enumeration order is depth, supplied scenario order, then alphabet product order.
The space size is `scenario_count * sum(4**depth, depth=0..max_depth)`. The trial
allowance counts **schedule/target executions**. Enumeration stops only between
matched cases, so a remainder smaller than the target count is unused.
`complete_within_declared_space` is false if that allowance truncates the space.
Larger spaces are outside routine CI:

```sh
uv run python examples/compare_fault_search.py \
  --max-depth 2 --enumeration-trials 210 --search-trials 32 --shrink-trials 16 \
  --scenarios acknowledged lost_acknowledgment delayed_commit rejected unobservable
```

## Reading the comparison

The report includes harness/environment details, all enumerated trial results,
case counts, actual provider effects and pending requests, every observed
invariant witness, and the original heuristic report. Search and shrink
allowances apply **per target**, separately from enumeration. The default
heuristic budget is 12 exploration trials and 8 shrink probes per target, with
the same maximum depth; total executed trials include all three categories.
There are no timings, receipt IDs, or wall-clock timestamps; identical runs in
the same environment produce identical output.

Witness groups are `(scenario, invariant)`, **not unique failing schedules**.
The first breadth-first witness is shortest within that scenario and the declared
space only when enumeration is complete. A missed group means enumeration
observed that invariant/scenario but the heuristic's exploration attempts within
the declared space did not. The heuristic is unchanged and always explores its
own five-scenario frontier, even if enumeration selects fewer scenarios. Those
out-of-space exploration trials are explicitly counted and do not get credit
for an in-space discovery.

`enumerated_witnesses_not_in_exploration` also lists each exact case/invariant
pair absent from exploration, including its first violating step. A discovered
group can still contain unvisited failing schedules. These comparisons concern
exploration only: reduction results are reported separately, and intermediate
shrink probes are not an exploration log. "Missed" does not assert that a
shrinking probe never visited that input.

The heuristic stops on its requested goal; non-goal invariant failures remain in
both reports. This comparison therefore measures observed discovery under the
stated budgets, not proof that a heuristic can never find a missed witness.
Behavioral signatures are not source-code coverage.

The reducer's `one_minimal` means no single deletion retains the goal, not that
the witness is globally shortest. `reduction_comparison` separately checks its
length against the shortest enumerated witness in the **same scenario**, and
returns null when the reference space is incomplete or excludes that scenario.
Even agreement is not a minimality proof over other fault configurations or
larger alphabets.

Every replay retains the final horizon and the independent actual-effect oracle.
The unsafe retry client is intentionally defective, not a competent production
baseline. No failure in the guarded target, or exhaustive coverage of this small
space, establishes real-provider safety, production readiness, superiority,
or a probability of failure.
