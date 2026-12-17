# Contributing

Contributions are licensed under Apache 2.0, as described in [LICENSE](LICENSE).

## Find a task and open a pull request

First-time contributors are welcome. Browse
[good first issues](https://github.com/DebasishMaji/Aegentra/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22good%20first%20issue%22)
for small documentation and test tasks, or
[help wanted](https://github.com/DebasishMaji/Aegentra/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22help%20wanted%22)
for deeper work. Read the issue's acceptance criteria and comment with your
intended approach so others can coordinate. A comment is not an exclusive
reservation or a promise of immediate maintainer review.

Fork the repository, clone your fork, and create a branch with
`git switch -c your-change`. Make a small, focused change, run the applicable
checks below, push the branch to your fork, and open a pull request against
`DebasishMaji/Aegentra:main`. Link the issue and include a minimal failure trace
or documentation rationale. Draft pull requests are welcome for early feedback.

Discuss public API, schema, adapter-contract, dependency, and benchmark changes
in an issue before expanding the implementation. Bug reports should use
synthetic data and the issue template; never upload credentials, private
journals, real receipts, or personal data.

## Review expectations and project policies

Use the [roadmap](ROADMAP.md) to find a bounded task and check linked pull
requests before duplicating work. `needs design` issues require an agreed
scenario and boundaries before implementation; area labels help find matching
documentation, tests, CI, or example work.

In the PR, connect each acceptance criterion to the relevant change and
evidence. State commands actually run, outcomes, and skipped checks with reasons.
For documentation, exercise runnable snippets. For behavior changes, include a
focused regression that fails without the fix; test-only coverage should state
the existing contract it exercises. Do not claim an independent test run from
reading code or someone else's CI.

CI from a first-time fork may wait for maintainer approval. A pending approval
is not a failed test; mention the run in the PR rather than bypassing the gate.
Review and revisions are collaborative and best effort, not a response-time
promise. Passing checks does not automatically approve or merge a contribution.

Follow [governance](GOVERNANCE.md) and the
[code of conduct](CODE_OF_CONDUCT.md). Vulnerabilities and sensitive findings
must use [private security reporting](SECURITY.md); ordinary bug templates are
public.

## Development and contract checks

Start with a failure trace, not another abstraction.

Changes to dispatch, intent binding, or finality should include a small scenario
showing the old behavior and the expected external effects. A timeout is not
proof of failure; a fresh planner call ID is not necessarily a fresh business
operation.

Set up the development environment with `uv sync --locked --extra langgraph`, then run:

```sh
uv run --extra langgraph pytest
uv run --extra langgraph ruff check .
uv run --extra langgraph ruff format --check .
uv run --extra langgraph mypy
uv run --extra langgraph aegentra lab
uv run --extra langgraph python examples/langgraph_refund.py
uv build
```

Keep provider writes separate from the journal transaction. Do not add generic
retry wrappers, convert unknown outcomes into final failures, or swallow adapter
exceptions to make a scenario pass.

An adapter needs documented endpoint/version semantics and counterexamples for
its finality claims. A library name, annotation, or successful sandbox request
does not establish a provider guarantee.

Use exact values in operation payloads. If normalization changes business meaning,
reject the input instead. Keep credentials out of arguments, receipts, fixtures,
and screenshots.

Read-only inspection must stay read-only, including for legacy journals.
Never open and close an existing database file outside SQLite: POSIX close can
release other connections' locks in the same process. Provision only a closed
private file, and preserve the child-process lock-retention regression.
Arguments and receipts must remain opt-in in exported traces. Exercise the
installed wheel as well as the editable checkout when changing packaging or CLI
entry points.

CI runs the complete checks and wheel exercises on Linux with Python
3.11/3.12/3.13. The Python 3.11 job also uses the lockfile's mypy version to
check valid and deliberately invalid downstream consumers against the installed
core wheel, outside the checkout and without LangGraph. It verifies `py.typed`,
outcome narrowing, and rejection of a bare-string operation key; this is not
coverage of every type checker or Python version. The checker version is logged.
A separate `macos-latest` job runs operations, crash-recovery, and synchronized
snapshot-interruption tests on Python 3.12, without the optional integration extra,
under a 10-minute job timeout. That is targeted hosted-runner coverage, not a
claim about every macOS/Python or filesystem combination. Platform failures
need evidence, not broad skips or `continue-on-error`.

### Assessing Python 3.14

The CI workflow's **Run workflow** option selects one Ubuntu Python 3.14 job
instead of the regular matrix. It reuses the source, compiled-graph and
installed-wheel exercises; the 3.11-only downstream typing check and macOS
storage job do not run on dispatch. This costs one runner job per manual run
and adds none to pushes or pull requests. A manual lane is not continuous
3.14 coverage.

At source revision `4b1aed6`, a local assessment on arm64 macOS 27.0.1 used
standard CPython 3.14.3, SQLite 3.50.4, and the repository lockfile. To repeat
the source checks in a fresh checkout:

```sh
uv sync --locked --python 3.14
uv run --locked --python 3.14 pytest -q --ignore=tests/test_langgraph.py
uv sync --locked --python 3.14 --extra langgraph
uv run --locked --python 3.14 --extra langgraph pytest -q tests/test_langgraph.py
```

The core-only run passed 355 tests; the optional module passed 27 with
LangGraph 1.2.18, langchain-core 1.7.0 and Pydantic 2.14.1. The compiled
refund graph blocked the alternate operation and confirmed one provider
refund after restart. These results concern this resolution and platform,
not free-threaded Python, Windows, or every SQLite build.

Optional integrations must not enter the core import path. Exercise their tools
inside a compiled graph, including invalid arguments, cancellation, and provider
exceptions. A framework-level successful tool response is not a confirmed
business effect. Never let a model choose the operation ID, approval reference,
scope, or approved payload through the bound-operation tool.

The laboratory's `refund-replanning/1` schedule is a versioned experimental
contract. Give every policy the same identity and budgets. Do not move a late
effect outside the evaluation horizon, count a rejection as a completed refund,
or remove the competent baseline because it matches the boundary.

The testing agent's `refund-adversary/1` harness has its own replay contract.
Preserve deterministic case interpretation, check actual provider effects
independently of client claims, and replay every shrink candidate from fresh
state. A reducer must preserve the requested invariant, not merely any failure.
Do not imply that an exhausted search proves safety or hide a recovery lookup
inside a supposedly identical comparison trace.
