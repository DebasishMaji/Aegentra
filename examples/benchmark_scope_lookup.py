"""Opt-in local lookup measurements; no model, network, or latency thresholds."""

import argparse
import asyncio
import json
import math
import platform
import random
import sqlite3
from dataclasses import dataclass, replace
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from aegentra import EffectScope, Inspection, Observation, Operation, OperationRecord, Runtime
from aegentra.models import encode_arguments


@dataclass
class NoProviderTool:
    name: str = "synthetic-lookup-stub"
    contract_version: str = "lookup-stub/1"
    execute_calls: int = 0
    observation_calls: int = 0

    def validate(self, operation: Operation) -> None:
        if set(operation.arguments) != {"unresolved", "padding"}:
            raise ValueError("Expected the synthetic benchmark payload.")

    async def execute(self, record: OperationRecord) -> Observation:
        self.execute_calls += 1
        if record.arguments["unresolved"]:
            return Observation.unknown(record, reason="Synthetic unresolved history.")
        return Observation.not_applied(record, reason="This stub never contacts a provider.")

    async def observe(self, record: OperationRecord) -> Observation:
        self.observation_calls += 1
        return Observation.unknown(record, reason="No provider exists in this benchmark.")


def summarize(samples: list[int]) -> dict[str, int | float]:
    ordered = sorted(samples)
    return {
        "samples": len(ordered),
        "median_ns": median(ordered),
        "p95_ns": ordered[math.ceil(0.95 * len(ordered)) - 1],
    }


async def measure(
    directory: Path, *, records: int, samples: int, payload_bytes: int, seed: int
) -> dict[str, object]:
    if records < 4 or samples < 1 or payload_bytes < 0:
        raise ValueError("records >= 4, samples >= 1, and payload_bytes >= 0 are required.")
    tool = NoProviderTool()
    scope = EffectScope("tenant-a", "account-a", "resource-0", "synthetic")
    keys = []
    rng = random.Random(seed)
    indices = list(range(records))
    rng.shuffle(indices)
    started = perf_counter_ns()
    with Runtime(directory / "journal.db") as runtime:
        for index in indices:
            operation = Operation(
                f"operation-{index}",
                replace(scope, resource=f"resource-{index}"),
                f"approval-{index}",
                {"unresolved": index % 4 == 0, "padding": "x" * payload_bytes},
            )
            await runtime.perform(operation, tool=tool)
            if index == 0:
                hit_key = operation.key
            keys.append(operation.key)
        seeding_ns = perf_counter_ns() - started
        before = (tool.execute_calls, tool.observation_calls)
        queries = (
            ("hit", scope, hit_key),
            ("settled_miss", replace(scope, resource="resource-1"), None),
            ("absent_miss", replace(scope, resource="absent"), None),
            ("different_tenant", replace(scope, tenant="tenant-b"), None),
            ("different_account", replace(scope, account="account-b"), None),
        )
        results: list[dict[str, object]] = []
        with Inspection(directory / "journal.db") as inspection:
            for name, reader in (("runtime", runtime), ("inspection", inspection)):
                for case, requested, expected in queries:
                    timings = []
                    for _ in range(samples):
                        start = perf_counter_ns()
                        found = reader.find_unresolved(requested)
                        timings.append(perf_counter_ns() - start)
                        assert (found.key if found is not None else None) == expected, case
                    results.append({"reader": name, "case": case, **summarize(timings)})
            assert len(inspection.list_operations(knowledge=None, limit=1000).records) == min(
                records, 1000
            )
        assert (tool.execute_calls, tool.observation_calls) == before == (records, 0)
        assert len(keys) == len(set(keys)) == records
        payload_size = len(
            encode_arguments({"unresolved": True, "padding": "x" * payload_bytes}).encode()
        )
    return {
        "format_version": 1,
        "kind": "local_scope_lookup",
        "python": platform.python_version(),
        "sqlite": sqlite3.sqlite_version,
        "os": platform.platform(),
        "records": records,
        "seed": seed,
        "padding_bytes": payload_bytes,
        "unresolved_payload_bytes": payload_size,
        "seeding_ns": seeding_ns,
        "lookup_adapter_calls": 0,
        "provider_calls": 0,
        "results": results,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--records", type=int, nargs="+", default=[100])
    parser.add_argument("--samples", type=int, default=100)
    parser.add_argument("--payload-bytes", type=int, default=64)
    parser.add_argument("--seed", type=int, default=7)
    arguments = parser.parse_args()
    if min(arguments.records) < 4 or arguments.samples < 1 or arguments.payload_bytes < 0:
        parser.error("records >= 4, samples >= 1, and payload-bytes >= 0 are required")
    reports = []
    for count in arguments.records:
        with TemporaryDirectory(prefix="aegentra-lookup-") as directory:
            reports.append(
                asyncio.run(
                    measure(
                        Path(directory),
                        records=count,
                        samples=arguments.samples,
                        payload_bytes=arguments.payload_bytes,
                        seed=arguments.seed,
                    )
                )
            )
    print(json.dumps(reports, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
