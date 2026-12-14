import json
import runpy
import sqlite3
import subprocess
import sys
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import pytest

from aegentra import Inspection, Knowledge, OperationKey, Runtime

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "shipping_label_recovery.py"
example = runpy.run_path(str(EXAMPLE))
LabelProvider = example["LabelProvider"]
LabelTool = example["LabelTool"]
approved_label = example["approved_label"]
demonstrate = example["demonstrate"]


def provider_rows(path: Path) -> list[tuple[object, ...]]:
    with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)) as db:
        return db.execute("SELECT * FROM submissions ORDER BY submission_id").fetchall()


@pytest.mark.parametrize("optimized", [False, True])
def test_standalone_shipping_example_executes_all_steps(optimized: bool) -> None:
    result = subprocess.run(
        [sys.executable, *(["-O"] if optimized else []), str(EXAMPLE)],
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["read_only_confirmation"] == {"submissions": 3, "labels": 3, "pending": 0}
    assert report["unguarded_duplicate_submissions"] == {
        "submissions": 2,
        "labels": 2,
        "pending": 0,
    }


async def test_shipping_trace_counts_effects_independently_across_restarts(tmp_path: Path) -> None:
    assert await demonstrate(tmp_path) == {
        "lost_acknowledgment": {"submissions": 1, "labels": 1, "pending": 0},
        "restart_confirms_existing_label": {"submissions": 1, "labels": 1, "pending": 0},
        "delayed_submission": {"submissions": 2, "labels": 1, "pending": 1},
        "restart_blocks_alternate_route": {"submissions": 2, "labels": 1, "pending": 1},
        "independent_shipment": {"submissions": 3, "labels": 2, "pending": 1},
        "provider_commits_late": {"submissions": 3, "labels": 3, "pending": 0},
        "read_only_confirmation": {"submissions": 3, "labels": 3, "pending": 0},
        "unguarded_duplicate_submissions": {"submissions": 2, "labels": 2, "pending": 0},
    }
    rows = provider_rows(tmp_path / "provider.db")
    assert [(row[1:5], row[6]) for row in rows] == [
        (("demo-merchant", "carrier-demo", f"label-shipment-{name}", f"shipment-{name}"), "applied")
        for name in ("a", "b", "c")
    ]
    duplicates = provider_rows(tmp_path / "unguarded-provider.db")
    assert len(duplicates) == 2
    assert duplicates[0][1:] == duplicates[1][1:]
    with Inspection(tmp_path / "journal.db") as reader:
        for name in ("a", "b", "c"):
            record = reader.inspect(approved_label(f"shipment-{name}").key)
            assert record.knowledge is Knowledge.APPLIED
            assert record.payload_digest == rows[("a", "b", "c").index(name)][5]
        events = reader.events(approved_label("shipment-b").key).events
        proposals = [event.blocked_action for event in events if event.blocked_action is not None]
        assert len(proposals) == 1
        assert proposals[0].tool_name == "purchase_shipment_label"
        assert proposals[0].requested_key.operation_id == "fresh-planner-call"


@pytest.mark.parametrize(
    "evidence",
    [
        "absent",
        "pending",
        "applied",
        "duplicate",
        "wrong_account",
        "wrong_payload",
        "wrong_shipment",
    ],
)
async def test_observation_is_read_only_and_requires_unique_matching_final_evidence(
    tmp_path: Path, evidence: str
) -> None:
    provider = LabelProvider(tmp_path / "provider.db")
    operation = approved_label("shipment-a")
    with Runtime(tmp_path / "journal.db") as runtime:
        await runtime.perform(operation, tool=LabelTool(provider, mode="delayed"))
        record = runtime.inspect(operation.key)
    if evidence == "absent":
        with closing(sqlite3.connect(provider.path)) as db, db:
            db.execute("DELETE FROM submissions")
    elif evidence != "pending":
        provider.commit_pending(record.key)
        if evidence == "duplicate":
            provider.submit(record)
        elif evidence == "wrong_account":
            record = replace(
                record,
                key=OperationKey(record.key.tenant, "different-carrier", record.key.operation_id),
            )
        elif evidence == "wrong_payload":
            record = replace(
                record, payload_json='{"shipment_id":"shipment-a","service":"express"}'
            )
        elif evidence == "wrong_shipment":
            record = replace(record, scope=replace(record.scope, resource="shipment-other"))
    before = provider_rows(provider.path)
    observed = await LabelTool(provider).observe(record)
    assert observed.knowledge is (Knowledge.APPLIED if evidence == "applied" else Knowledge.UNKNOWN)
    assert observed.key == record.key
    assert observed.payload_digest == record.payload_digest
    assert provider_rows(provider.path) == before


@pytest.mark.parametrize("invalid", ["scope", "payload", "route"])
async def test_invalid_label_intent_cannot_reach_the_provider(tmp_path: Path, invalid: str) -> None:
    provider = LabelProvider(tmp_path / "provider.db")
    operation = approved_label("shipment-a")
    tool = LabelTool(provider)
    if invalid == "scope":
        operation = replace(operation, scope=replace(operation.scope, resource="shipment-other"))
    elif invalid == "payload":
        operation = replace(
            operation, arguments={"shipment_id": "shipment-a", "service": "express"}
        )
    else:
        tool = LabelTool(provider, name="unapproved-route")
    with Runtime(tmp_path / "journal.db") as runtime:
        with pytest.raises(ValueError):
            await runtime.perform(operation, tool=tool)
        assert runtime.find_unresolved(operation.scope) is None
    assert provider_rows(provider.path) == []
