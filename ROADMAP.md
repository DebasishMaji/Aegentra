# Contributor roadmap

The goal is a small, auditable boundary for uncertain external effects, not an
all-purpose agent framework. Current functionality and evidence are described
in the [README](README.md). Rows below distinguish published starting resources
from remaining proposals; an issue link alone does not mean work is delivered.

Issue threads are the source of truth for status, assignees, design decisions,
and linked pull requests. These stages express priorities, not release dates,
mandatory dependencies, or promises that every proposal will merge.

## 1. Make safe use and contract coverage easier

| Opportunity | Starting point |
|---|---|
| [CLI diagnostic automation](https://github.com/DebasishMaji/Aegentra/issues/1) | Published [four-exit-code recipe](docs/recipes.md#consume-status-without-confusing-failure-classes); further refinements should coordinate in the issue. |
| [Literal-percent/Unicode path coverage](https://github.com/DebasishMaji/Aegentra/issues/2) | Check the assigned volunteer and [PR #5](https://github.com/DebasishMaji/Aegentra/pull/5) before starting overlapping work. |
| [Adapter observation decision table](https://github.com/DebasishMaji/Aegentra/issues/6) | Published [adapter guide](docs/adapters.md), including a false-finality negative control. |
| [Operator triage runbook](https://github.com/DebasishMaji/Aegentra/issues/7) | Published [incident triage](docs/operations.md#incident-triage-preserve-evidence-before-changing-state) and [restart/recovery recipe](docs/recipes.md#exhaust-recovery-restart-and-reconcile-without-another-write). |
| [Focused macOS storage CI](https://github.com/DebasishMaji/Aegentra/issues/8) | A Python 3.12 storage/crash job is configured; consult actual workflow results rather than assuming a platform pass. |

Evidence gate: runnable examples and deterministic regressions must preserve
intent binding, unresolved obligations, read-only recovery, and snapshot
quarantine. A format or filesystem error must not become permission to start
fresh business state.

Use the [application integration review](docs/operations.md#application-integration-review)
to record the evidence still needed outside the SDK. The current core also
rejects nonregular database paths and nonboolean payload-export flags.

## 2. Establish measured adapter and scaling evidence

| Opportunity | Evidence required |
|---|---|
| [Unresolved-scope lookup benchmark](https://github.com/DebasishMaji/Aegentra/issues/3) | Correct hit/miss/scoping results, reproducible environment and timings, seeding reported separately. |
| [Adapter conformance scaffold](https://github.com/DebasishMaji/Aegentra/issues/4) | Independent provider-effect counts and deliberately incorrect adapters that the scaffold detects. |

Benchmarks are opt-in engineering measurements, not fixed wall-clock CI gates
or research novelty. Adapter scenarios must retain ambiguous/late effects and
show their observation limits; passing a fake provider does not certify a
real endpoint. Design discussion precedes reusable public interfaces.

## 3. Demonstrate honest application composition

[Compose evidence-gated plans with unresolved-effect protection](https://github.com/DebasishMaji/Aegentra/issues/9)
is an opt-in application example with Revisyn. It must expose the gap between a
memory read and an external write rather than claiming cross-store atomicity.
The issue is the single tracking thread for the shared example.

Evidence gate: scripted, independently counted outcomes; restart against the
same live journal; an explicit counterexample for evidence changing after a
read; no new core dependency or combined exactly-once/freshness guarantee.

## 4. Extend operational tooling and application evidence

The [enterprise scenarios](docs/enterprise-scenarios.md) are published starting
resources, not implementations of the proposals below. Each issue records its
own scope and acceptance evidence; check live assignees and linked PRs first.

The [bounded unresolved-age example](examples/unresolved_summary.py) is now
published for [#12](https://github.com/DebasishMaji/Aegentra/issues/12), pending
issue review. Its reports are pinned-view aggregates, not provider evidence.

| Contribution area | Open proposals |
|---|---|
| Application and evaluation entry points | [Business-scope cookbook #10](https://github.com/DebasishMaji/Aegentra/issues/10), [curated replay corpus #11](https://github.com/DebasishMaji/Aegentra/issues/11), [shipping-label sandbox #13](https://github.com/DebasishMaji/Aegentra/issues/13) |
| Failure-oriented storage coverage | [Post-effect persistence faults #14](https://github.com/DebasishMaji/Aegentra/issues/14), [snapshot interruption #15](https://github.com/DebasishMaji/Aegentra/issues/15) |
| Operational and research tooling | [Unresolved-age summary #12](https://github.com/DebasishMaji/Aegentra/issues/12) (implementation published; review), [offline trace viewer #19](https://github.com/DebasishMaji/Aegentra/issues/19), [bounded exhaustive comparison #21](https://github.com/DebasishMaji/Aegentra/issues/21) |
| Compatibility evidence | [Downstream wheel typing #16](https://github.com/DebasishMaji/Aegentra/issues/16), [optional dependency floors #17](https://github.com/DebasishMaji/Aegentra/issues/17), [Python 3.14 assessment #18](https://github.com/DebasishMaji/Aegentra/issues/18) |
| Provider-evidence integration | [Authenticated evidence inbox #20](https://github.com/DebasishMaji/Aegentra/issues/20) |

`needs design` means the boundary must be discussed before implementation;
it is not approval of a public API, dependency, connector, or release commitment.

## What is deliberately not promised

There is no planned date for production certification, a stable 1.0 API,
automatic journal restoration, generic write retries, Windows support,
distributed coordination, or provider connectors. Proposals require evidence
and explicit scope agreement, not a roadmap checkbox.

Research publication is a separate process governed by the
[research evidence gates](docs/research.md). Community PRs, issue count, or a
matching local baseline do not establish novelty or adoption.

To start, read [CONTRIBUTING.md](CONTRIBUTING.md), the
[governance policy](GOVERNANCE.md), and the
[code of conduct](CODE_OF_CONDUCT.md). Report sensitive findings through
[SECURITY.md](SECURITY.md).
