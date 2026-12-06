import runpy
from pathlib import Path

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "benchmark_scope_lookup.py"
benchmark = runpy.run_path(str(EXAMPLE))
measure, summarize = benchmark["measure"], benchmark["summarize"]


async def test_benchmark_checks_scoped_results_without_lookup_side_effects(tmp_path: Path) -> None:
    report = await measure(tmp_path, records=8, samples=3, payload_bytes=4, seed=7)
    assert report["records"] == 8
    assert report["lookup_adapter_calls"] == report["provider_calls"] == 0
    results = report["results"]
    assert isinstance(results, list)
    assert {(row["reader"], row["case"]) for row in results} == {
        (reader, case)
        for reader in ("runtime", "inspection")
        for case in ("hit", "settled_miss", "absent_miss", "different_tenant", "different_account")
    }
    assert all(row["samples"] == 3 for row in results)


def test_percentile_uses_nearest_rank_including_a_single_sample() -> None:
    assert summarize([3]) == {"samples": 1, "median_ns": 3, "p95_ns": 3}
    assert summarize(list(range(100, 0, -1))) == {
        "samples": 100,
        "median_ns": 50.5,
        "p95_ns": 95,
    }
