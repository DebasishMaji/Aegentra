import runpy
from pathlib import Path

import pytest

from aegentra import Knowledge
from aegentra.adversary import Invariant, Target, Violation, load_case, run_trial

CORPUS = Path(__file__).parent / "fixtures" / "adversary"
EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "replay_corpus.py"
replay = runpy.run_path(str(EXAMPLE))["replay"]


@pytest.mark.parametrize(
    ("name", "unsafe_findings", "guarded_knowledge", "guarded_complete", "blocked"),
    [
        (
            "lost-ack-replan",
            (
                Violation(Invariant.DUPLICATE_EFFECT, 1),
                Violation(Invariant.FALSE_TERMINAL_CLAIM, 1),
            ),
            Knowledge.UNKNOWN,
            False,
            1,
        ),
        (
            "delayed-commit",
            (
                Violation(Invariant.FALSE_TERMINAL_CLAIM, 1),
                Violation(Invariant.DUPLICATE_EFFECT, 3),
            ),
            Knowledge.UNKNOWN,
            False,
            1,
        ),
        (
            "restart",
            (
                Violation(Invariant.DUPLICATE_EFFECT, 2),
                Violation(Invariant.FALSE_TERMINAL_CLAIM, 2),
            ),
            Knowledge.APPLIED,
            True,
            0,
        ),
        ("control", (), Knowledge.APPLIED, True, 0),
    ],
)
async def test_curated_cases_replay_identical_inputs_with_independent_effect_counts(
    name: str,
    unsafe_findings: tuple[Violation, ...],
    guarded_knowledge: Knowledge,
    guarded_complete: bool,
    blocked: int,
) -> None:
    case = load_case(CORPUS / f"{name}.json")
    unsafe = await run_trial(case, target=Target.UNSAFE_RETRY)
    guarded = await run_trial(case, target=Target.AEGENTRA)
    assert unsafe.case == guarded.case == case
    assert unsafe.violations == unsafe_findings
    assert guarded.violations == ()
    assert unsafe.evaluation.actual_effects == (2 if unsafe_findings else 1)
    assert guarded.evaluation.actual_effects == 1
    assert unsafe.evaluation.pending_requests == guarded.evaluation.pending_requests == 0
    assert guarded.trace[-1].action == unsafe.trace[-1].action == "horizon"
    assert guarded.trace[-1].knowledge is guarded_knowledge
    assert guarded.evaluation.valid_completion is guarded_complete
    assert guarded.blocked_proposals == blocked
    assert guarded.write_calls == 1
    if name == "delayed-commit":
        assert unsafe.trace[1].pending_requests == 1
        assert unsafe.trace[1].actual_effects == 1
        assert guarded.trace[1].pending_requests == 1
        assert guarded.trace[2].knowledge is Knowledge.UNKNOWN
        assert unsafe.trace[-1].actual_effects == 2


async def test_corpus_runner_reports_are_repeatable_without_receipt_ids_or_timestamps() -> None:
    path = CORPUS / "lost-ack-replan.json"
    assert await replay(path) == await replay(path)
