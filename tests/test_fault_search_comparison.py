import runpy
from dataclasses import replace
from pathlib import Path

import pytest

from aegentra.adversary import Invariant, Target
from aegentra.sandbox import RefundLedger, Scenario

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "compare_fault_search.py"
compare = runpy.run_path(str(EXAMPLE))["compare"]


async def test_exhaustive_reference_exposes_missed_non_goal_witnesses_and_keeps_matched_inputs():
    report = await compare(
        scenarios=(Scenario.DELAYED_COMMIT,),
        enumeration_trials=10,
        search_trials=1,
        goal=Invariant.INVALID_EFFECT,
    )
    assert report["enumeration"] == {
        "trial_budget": 10,
        "cases_per_target": 5,
        "executed_trials": 10,
        "complete_within_declared_space": True,
    }
    unsafe, guarded = report["results"]
    assert [trial["case"] for trial in unsafe["enumeration"]] == [
        trial["case"] for trial in guarded["enumeration"]
    ]
    assert unsafe["missed_witness_groups"] == 2
    assert {item["invariant"] for item in unsafe["witnesses"]} == {
        "duplicate_effect",
        "false_terminal_claim",
    }
    assert all(item["actions"] == 1 for item in unsafe["witnesses"])
    assert all(item["shortest_within_declared_space"] for item in unsafe["witnesses"])
    assert guarded["witnesses"] == []
    assert unsafe["heuristic_in_space_trials"] == 0
    assert unsafe["heuristic_out_of_space_trials"] == 1
    missed = unsafe["enumerated_witnesses_not_in_exploration"]
    assert [item["case"]["actions"] for item in missed] == [["replan"], ["replan"]]
    assert {(item["invariant"], item["first_step"]) for item in missed} == {
        ("false_terminal_claim", 1),
        ("duplicate_effect", 2),
    }
    for row in report["results"]:
        for trial in row["enumeration"]:
            assert trial["trace"][-1]["action"] == "horizon"
            assert trial["pending_at_horizon"] == 0
    assert report["total_trials_including_search_and_shrinking"] == 12


async def test_truncated_enumeration_is_symmetric_repeatable_and_not_claimed_exhaustive():
    options = {
        "max_depth": 2,
        "scenarios": (Scenario.LOST_ACKNOWLEDGMENT,),
        "enumeration_trials": 11,
        "search_trials": 1,
        "shrink_trials": 0,
    }
    report = await compare(**options)
    assert report == await compare(**options)
    assert report["space"]["schedules"] == 21
    assert report["enumeration"]["cases_per_target"] == 5
    assert report["enumeration"]["executed_trials"] == 10
    assert not report["enumeration"]["complete_within_declared_space"]
    assert all(
        not witness["shortest_within_declared_space"]
        for row in report["results"]
        for witness in row["witnesses"]
    )


async def test_comparison_retains_independent_invalid_effect_findings(monkeypatch):
    original = RefundLedger.refunds

    def wrong_amount(ledger):
        return tuple(replace(refund, amount_minor=5001) for refund in original(ledger))

    monkeypatch.setattr(RefundLedger, "refunds", wrong_amount)
    report = await compare(
        max_depth=0,
        scenarios=(Scenario.ACKNOWLEDGED,),
        targets=(Target.AEGENTRA,),
        enumeration_trials=1,
        search_trials=1,
        shrink_trials=0,
    )
    row = report["results"][0]
    assert {item["invariant"] for item in row["witnesses"]} == {
        "invalid_effect",
        "false_terminal_claim",
    }
    assert row["heuristic"]["status"] == "other_failure_found"
    assert row["enumeration"][0]["actual_effects"] == 1
    assert row["missed_witness_groups"] == 0


async def test_deletion_minimality_is_reported_separately_from_shortest_reference():
    report = await compare(
        max_depth=1,
        targets=(Target.UNSAFE_RETRY,),
        enumeration_trials=25,
        search_trials=64,
        shrink_trials=8,
    )
    row = report["results"][0]
    assert row["heuristic"]["goal_found"]
    assert row["reduction_comparison"] == {
        "one_minimal": True,
        "in_declared_space": True,
        "matches_shortest_length_within_same_scenario": True,
    }
    assert report["total_trials_including_search_and_shrinking"] == (
        25 + row["heuristic"]["search_trials"] + row["heuristic"]["shrink_trials"]
    )
    missed = row["enumerated_witnesses_not_in_exploration"]
    for trial in row["enumeration"]:
        for violation in trial["violations"]:
            explored = any(
                attempt["case"] == trial["case"] and violation["invariant"] in attempt["violations"]
                for attempt in row["heuristic"]["attempts"]
            )
            listed = any(
                item["case"] == trial["case"] and item["invariant"] == violation["invariant"]
                for item in missed
            )
            assert listed is not explored


@pytest.mark.parametrize(
    "options",
    [
        {"enumeration_trials": 1},
        {"scenarios": ()},
        {"targets": ()},
        {"scenarios": (Scenario.ACKNOWLEDGED, Scenario.ACKNOWLEDGED)},
        {"max_depth": 33},
    ],
)
async def test_invalid_space_or_budget_is_rejected(options):
    with pytest.raises(ValueError):
        await compare(**options)
