"""Compare heuristic discovery with an explicitly finite sandbox schedule space."""

import argparse
import asyncio
import json
import platform
import sqlite3
from itertools import product

from aegentra.adversary import (
    HARNESS,
    MAX_ACTIONS,
    Action,
    FaultCase,
    FaultSearchAgent,
    Invariant,
    SearchBudget,
    Target,
    TrialResult,
    run_trial,
)
from aegentra.models import JSONValue
from aegentra.sandbox import Scenario


async def compare(
    *,
    max_depth: int = 1,
    scenarios: tuple[Scenario, ...] = tuple(Scenario),
    targets: tuple[Target, ...] = tuple(Target),
    enumeration_trials: int = 100,
    search_trials: int = 12,
    shrink_trials: int = 8,
    goal: Invariant = Invariant.DUPLICATE_EFFECT,
) -> dict[str, JSONValue]:
    budget = SearchBudget(search_trials, max_depth, shrink_trials)
    if type(enumeration_trials) is not int or enumeration_trials < len(targets):
        raise ValueError("enumeration_trials must allow at least one case for every target.")
    if (
        not scenarios
        or not targets
        or len(set(scenarios)) != len(scenarios)
        or len(set(targets)) != len(targets)
        or not all(isinstance(item, Scenario) for item in scenarios)
        or not all(isinstance(item, Target) for item in targets)
        or not isinstance(goal, Invariant)
    ):
        raise ValueError("Use nonempty unique scenarios/targets and an explicit invariant.")
    space_size = len(scenarios) * sum(len(Action) ** depth for depth in range(max_depth + 1))
    case_limit = enumeration_trials // len(targets)
    cases = []
    for depth in range(max_depth + 1):
        for scenario in scenarios:
            for actions in product(Action, repeat=depth):
                cases.append(FaultCase(scenario, actions))
                if len(cases) == case_limit:
                    break
            if len(cases) == case_limit:
                break
        if len(cases) == case_limit:
            break
    complete = len(cases) == space_size
    rows: list[JSONValue] = []
    total_trials = len(cases) * len(targets)
    for target in targets:
        results = [await run_trial(case, target=target) for case in cases]
        search = await FaultSearchAgent(budget).search(target=target, goal=goal)
        total_trials += len(search.attempts)
        total_trials += search.reduction.trials if search.reduction is not None else 0
        in_space = [
            attempt
            for attempt in search.attempts
            if attempt.case.scenario in scenarios and len(attempt.case.actions) <= max_depth
        ]
        observed = {
            (attempt.case.scenario, invariant)
            for attempt in in_space
            for invariant in attempt.violations
        }
        explored_cases = {attempt.case: attempt.violations for attempt in in_space}
        unexplored_witnesses: list[JSONValue] = [
            {
                "case": result.case.as_dict(),
                "invariant": violation.invariant.value,
                "first_step": violation.step,
            }
            for result in results
            for violation in result.violations
            if violation.invariant not in explored_cases.get(result.case, ())
        ]
        shortest: dict[tuple[Scenario, Invariant], TrialResult] = {}
        for result in results:
            for violation in result.violations:
                shortest.setdefault((result.case.scenario, violation.invariant), result)
        witnesses: list[JSONValue] = [
            {
                "scenario": scenario.value,
                "invariant": invariant.value,
                "case": result.case.as_dict(),
                "actions": len(result.case.actions),
                "shortest_within_declared_space": complete,
                "not_observed_in_exploration": (scenario, invariant) not in observed,
            }
            for (scenario, invariant), result in shortest.items()
        ]
        reduction: JSONValue = None
        if search.reduction is not None:
            reduced = search.reduction.result
            reference = shortest.get((reduced.case.scenario, goal))
            within_space = reduced.case.scenario in scenarios
            reduction = {
                "one_minimal": search.reduction.one_minimal,
                "in_declared_space": within_space,
                "matches_shortest_length_within_same_scenario": (
                    len(reduced.case.actions) == len(reference.case.actions)
                    if complete and within_space and reference is not None
                    else None
                ),
            }
        enumerated: list[JSONValue] = [result.as_dict() for result in results]
        rows.append(
            {
                "target": target.value,
                "enumeration": enumerated,
                "witnesses": witnesses,
                "missed_witness_groups": sum(
                    (scenario, invariant) not in observed for scenario, invariant in shortest
                ),
                "enumerated_witnesses_not_in_exploration": unexplored_witnesses,
                "heuristic": search.as_dict(),
                "heuristic_in_space_trials": len(in_space),
                "heuristic_out_of_space_trials": len(search.attempts) - len(in_space),
                "reduction_comparison": reduction,
            }
        )
    actions_report: list[JSONValue] = [action.value for action in Action]
    scenarios_report: list[JSONValue] = [scenario.value for scenario in scenarios]
    targets_report: list[JSONValue] = [target.value for target in targets]
    return {
        "format_version": 1,
        "kind": "bounded_fault_search_comparison",
        "harness": HARNESS,
        "environment": {
            "python": platform.python_version(),
            "sqlite": sqlite3.sqlite_version,
            "platform": platform.platform(),
        },
        "space": {
            "max_depth": max_depth,
            "scenarios": scenarios_report,
            "targets": targets_report,
            "action_alphabet": actions_report,
            "action_arguments": "none: harness actions have fixed semantics, no ticks or flags",
            "schedules": space_size,
            "ordering": "depth, supplied scenario order, Action enum product order",
        },
        "enumeration": {
            "trial_budget": enumeration_trials,
            "cases_per_target": len(cases),
            "executed_trials": len(cases) * len(targets),
            "complete_within_declared_space": complete,
        },
        "total_trials_including_search_and_shrinking": total_trials,
        "results": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--max-depth", type=int, default=1, choices=range(MAX_ACTIONS + 1))
    parser.add_argument("--enumeration-trials", type=int, default=100)
    parser.add_argument("--search-trials", type=int, default=12)
    parser.add_argument("--shrink-trials", type=int, default=8)
    parser.add_argument("--scenarios", nargs="+", choices=[item.value for item in Scenario])
    parser.add_argument("--targets", nargs="+", choices=[item.value for item in Target])
    parser.add_argument(
        "--goal", choices=[item.value for item in Invariant], default="duplicate_effect"
    )
    arguments = parser.parse_args()
    try:
        report = asyncio.run(
            compare(
                max_depth=arguments.max_depth,
                scenarios=tuple(Scenario(value) for value in arguments.scenarios)
                if arguments.scenarios
                else tuple(Scenario),
                targets=tuple(Target(value) for value in arguments.targets)
                if arguments.targets
                else tuple(Target),
                enumeration_trials=arguments.enumeration_trials,
                search_trials=arguments.search_trials,
                shrink_trials=arguments.shrink_trials,
                goal=Invariant(arguments.goal),
            )
        )
    except ValueError as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
