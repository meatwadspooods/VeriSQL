## VeriSQL change

Describe the user-visible behavior, the smallest example and what remains unsupported. Link the issue. Mark irrelevant sections N/A with a reason.

## Change type

- [ ] Behavior change with a failing test recorded before implementation
- [ ] Refactoring with unchanged behavior and a green baseline
- [ ] Documentation, toolchain or infrastructure change with its validation attached

## Clean Code review

- [ ] Names distinguish proposed, checked and recommended results. Commands reveal side effects.
- [ ] Each function does one job. No output parameters, unexplained flags or hidden call order.
- [ ] Policy stays in its owning object. Data records are immutable and no domain type depends on a driver.
- [ ] Construction stays in main. Third-party behavior is covered by an adapter contract test.
- [ ] Error outcomes have context and resources are released on failure. Logs omit private query text.
- [ ] Formatting is consistent. Comments explain constraints. Dead code and duplicate decisions are removed.
- [ ] Tests are independent and readable. Explain skipped checks and coverage gaps.
- [ ] State which touched area became clearer. Cite Chapter 17 IDs for exceptions and name a follow-up owner.

## SQL and Lean review

- [ ] Attach sanitized input, candidate and minimal counterexample. Check output metadata and multiplicities.
- [ ] Identify required schema facts, how they are enforced and what makes evidence stale.
- [ ] Link the theorem, accepted checker version and dependency audit. Describe anything the proof assumes.
- [ ] Verify rejection on changed predicates, missing premises, invalid indices and interrupted checks.
- [ ] Replay the bundle. Compare PostgreSQL results in both directions under the same snapshot.
- [ ] Record independent review for trusted code changes before public release.

## Measurements and release

- [ ] Attach baseline and candidate plans, fixture seeds, paired samples, settings and any regressions.
- [ ] Explain the decision to recommend or withhold. No performance claim without evidence.
- [ ] Test cancellation, cleanup and stale attempts where scheduling changes.
- [ ] Record build, tests, static checks, packaging and rollback results. List any unrun checks.
- [ ] Name the versions and earlier reports affected by this change.

## Reviewer decision

Record approve, request changes or experimental only. List unresolved risks and the smallest next step.
