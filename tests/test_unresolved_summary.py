import json
import runpy
import subprocess
import sys
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from aegentra import Inspection, Runtime
from aegentra.sandbox import RefundTool, Scenario

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "unresolved_summary.py"
AS_OF = datetime(2026, 12, 5, 12, tzinfo=UTC)


@pytest.fixture
def summarize():
    return runpy.run_path(str(EXAMPLE))["summarize"]


@pytest.fixture
async def journal(tmp_path, operation, ledger):
    path = tmp_path / "agent.sqlite3"
    timestamps = (
        "2026-12-05T11:58:59.100+00:00",
        "2026-12-05T13:59:48.900+02:00",
        "2026-12-05T12:00:01+00:00",
        "broken",
        "2026-12-05T11:00:00",
        "0001-01-01T00:00:00+01:00",
    )
    with Runtime(path) as runtime:
        operations = []
        for index, timestamp in enumerate(timestamps):
            item = replace(
                operation,
                operation_id=f"private-op-{index}",
                scope=replace(operation.scope, resource=f"private-resource-{index}"),
            )
            await runtime.perform(item, tool=RefundTool(ledger, Scenario.UNOBSERVABLE))
            runtime._journal._db.execute(
                "UPDATE operations SET created_at=? WHERE operation_id=?",
                (timestamp, item.operation_id),
            )
            operations.append(item)
        await runtime.perform(replace(operation, operation_id="settled"), tool=RefundTool(ledger))
        yield path, runtime, operations, ledger


def test_pagination_timestamp_policy_privacy_and_no_journal_changes(journal, summarize):
    path, runtime, operations, _ = journal
    before = [runtime.events(item.key) for item in operations]
    changes = runtime._journal._db.total_changes
    with Inspection(path) as reader:
        report = summarize(reader, now=AS_OF, page_size=1)
    assert report["complete"] is True
    assert report["unresolved_count"] == 6
    assert report["invalid_timestamp_count"] == 3
    assert report["future_timestamp_count"] == 1
    assert report["age_seconds"] == {"valid_count": 2, "youngest": 11, "oldest": 60, "mean": 35}
    encoded = json.dumps(report)
    for item in operations:
        for private in (
            item.operation_id,
            item.scope.tenant,
            item.scope.account,
            item.scope.resource,
            item.approval_ref,
            "amount_minor",
            "Acknowledgment lost",
        ):
            assert private not in encoded
    assert [runtime.events(item.key) for item in operations] == before
    assert runtime._journal._db.total_changes == changes


@pytest.mark.parametrize("cap,complete", [(2, False), (6, True), (10, True)])
def test_record_cap_distinguishes_exact_completion(journal, summarize, cap, complete):
    with Inspection(journal[0]) as reader:
        report = summarize(reader, now=AS_OF, max_records=cap, page_size=1)
    assert report["unresolved_count"] == min(cap, 6)
    assert report["complete"] is complete
    assert report["stop_reason"] == ("complete" if complete else "record_budget")


@pytest.mark.parametrize("ticks,count", [([0, 2], 0), ([0, 0, 0, 0, 2], 1)])
def test_cooperative_time_budget_can_stop_before_or_during_a_page(
    journal, summarize, monkeypatch, ticks, count
):
    clock = iter(ticks)
    monkeypatch.setitem(summarize.__globals__, "monotonic", lambda: next(clock))
    with Inspection(journal[0]) as reader:
        report = summarize(reader, now=AS_OF)
    assert report["complete"] is False
    assert report["stop_reason"] == "time_budget"
    assert report["unresolved_count"] == count
    assert report["age_seconds"]["valid_count"] == count
    assert report["age_seconds"]["mean"] == (60 if count else None)


async def test_pinned_view_is_not_current_provider_evidence(journal, summarize, monkeypatch):
    path, runtime, operations, ledger = journal
    with Inspection(path) as pinned:
        for item in operations:
            await runtime.reconcile(item.key, tool=RefundTool(ledger))
        monkeypatch.setattr(
            ledger, "observe", lambda *_: pytest.fail("Summary must not consult the provider.")
        )
        monkeypatch.setattr(
            ledger,
            "submit",
            lambda *_, **__: pytest.fail("Summary must not dispatch a provider write."),
        )
        assert summarize(pinned, now=AS_OF)["unresolved_count"] == 6
        with Inspection(path) as fresh:
            report = summarize(fresh, now=AS_OF)
        assert report["complete"] is True
        assert report["unresolved_count"] == 0
        assert report["age_seconds"] == {
            "valid_count": 0,
            "youngest": None,
            "oldest": None,
            "mean": None,
        }


def test_cli_reports_json_without_mutating_the_journal(journal):
    path, runtime, operations, _ = journal
    before = [runtime.events(item.key) for item in operations]
    result = subprocess.run(
        [sys.executable, str(EXAMPLE), str(path), "--as-of", AS_OF.isoformat()],
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["unresolved_count"] == 6
    assert result.stderr == ""
    assert [runtime.events(item.key) for item in operations] == before


@pytest.mark.parametrize(
    "arguments,status", [([], 1), (["--max-seconds", "nan"], 2), (["--as-of", "2026-12-05"], 2)]
)
def test_cli_missing_database_and_invalid_budget_fail_without_creating_files(
    tmp_path, arguments, status
):
    path = tmp_path / "missing.sqlite3"
    result = subprocess.run(
        [sys.executable, str(EXAMPLE), str(path), *arguments],
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert result.returncode == status
    assert result.stdout == ""
    assert not path.exists()
    assert not Path(f"{path}.lock").exists()
