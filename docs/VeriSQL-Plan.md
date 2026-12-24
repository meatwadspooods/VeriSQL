# VeriSQL engineering plan

December 2026 • Local prototype • Proposed design

PDF page references refer to the companion plan unless identified as book pages.

## 1. The first release

**Build a local PostgreSQL tool that can justify one useful rewrite, show where it fails, and measure what it saves. A correct refusal is a successful analysis.**

### Who uses it

A backend engineer reviewing a slow query runs VeriSQL against a disposable fixture. A reviewer sees the exact diff, the schema facts it needs, the scope of the Lean theorem and paired timing samples. The engineer decides whether to change source code. VeriSQL never edits a live database.

### What to build first

|Decision|Proposed default|Why it matters|
|---|---|---|
|Interface|Local CLI and JSON report|Reproduce every result before building a dashboard.|
|Workload|PostgreSQL 19.0, one ordinary table|Keep binding and result semantics inspectable.|
|First rule|Remove DISTINCT when a full primary key survives projection|A small theorem with a clear counterexample.|
|Proof strategy|Prove the rule once in Lean 4, then check each application|Avoid asking an AI to invent a new proof for each query.|
|Delivery|An advisory diff with replay evidence|No automatic merge or deployment.|

### How to judge the pilot

Run a curated positive fixture, a near miss and a realistic query where PostgreSQL may already do equally well. Success requires reliable classifications, repeatable evidence and zero known false approvals. Product expansion also requires a measured benefit on a representative workload.

> Decision point   If the first rule saves no time, retain it as a correctness demonstration. Interview users and inspect plans before investing in a second rule.

## 2. From query to recommendation

**Every report answers three separate questions. Is this SQL supported? What did the proof establish? Was the candidate faster on the measured workload?**

```mermaid
flowchart TD
    A["Bind query"]
    B{"Supported?"}
    C["Propose edit"]
    D{"Proof accepted?"}
    E["Measure pair"]
    F["Explain refusal"]
    G["Withhold edit"]
    H["Review evidence"]
    A --> B
    B -->|yes| C
    B -->|no| F
    C --> D
    D -->|yes| E
    D -->|no| G
    E --> H
```

### What the developer sees

|Case|Report headline|Next action|
|---|---|---|
|Unknown syntax or metadata|Unsupported, with a source location and reason|Simplify the query or provide a fresh catalog.|
|No applicable rule|No safe rewrite found|Keep the original. No proof failure is implied.|
|Proof unavailable|Inconclusive|Inspect the failed check or replay the certificate.|
|Proven, timing not measured|Proven the same, speed not measured|Decide, or save the evidence and replay it later.|
|Saved evidence no longer matches|Stale or Rejected|Run the analysis again.|
|Answers differ in a test table|The answers differ|Keep the original, report it and preserve a minimal fixture.|
|Verified, flat timing|No measured gain|Keep the original and retain the evidence.|
|Verified, faster in every test table|Saves time in the test tables|Compare with the number of rows the query returns, and decide.|

> Design rule   Show status in text as well as color. Keep the proof scope and timing scope visible beside the diff, including negative results.

## 3. Define the SQL boundary

**Version 0.1 accepts a small grammar. Reject any node the binder cannot explain, even when the parser accepts it.**

```sql
SELECT [DISTINCT] column [, column ...]
FROM schema_name.table_name
[WHERE column = integer_literal]
```

### Supported meaning

|Feature|Contract for the first implementation|
|---|---|
|Names|One schema-qualified relation. Lowercase unquoted identifiers, distinct named output columns in their written order. No aliases or star expansion.|
|Types|Built-in PostgreSQL int4 columns declared NOT NULL. Only nonnegative decimal literals in the int4 range. Resolve equality to the built-in operator.|
|Rows|A finite bag, meaning that two equal rows count twice. WHERE keeps matching rows. Projection preserves multiplicity. DISTINCT collapses each positive count to one.|
|Output|Same column names, order, types and row counts for every tuple. Row order is unspecified. The user must confirm that nothing depends on it, because VeriSQL cannot see the caller.|
|Catalog|One ordinary permanent table in a controlled schema. Require no inheritance, partitions, policies, views, generated columns or custom operators. Use a fixed role and search path.|
|State|One visible database snapshot. Require an enforced, valid, immediate primary key. Do not infer constraints from a sample.|

### Explicit exclusions

Reject multiple statements, DML, locking, SELECT INTO, functions, expressions, NULL, joins, subqueries, aggregation, set operations, ORDER BY, LIMIT, OFFSET, collation-sensitive types and parameters. Reject unsupported session behavior and unknown catalog flags.

> Why this matters   The server video relies on ordering guarantees. A primary key alone never establishes creation-time order. VeriSQL must decline that shortcut in v0.1.

## 4. Walk through the first rule

**R01 removes a duplicate-elimination step only when the output retains every column of a proven key.**

### Fixture and proposed edit

```sql
CREATE TABLE demo.holdings (
    account_id integer NOT NULL,
    asset_id   integer NOT NULL,
    units      integer NOT NULL,
    PRIMARY KEY (account_id, asset_id)
);

SELECT DISTINCT account_id, asset_id, units
FROM demo.holdings WHERE account_id = 7;

SELECT account_id, asset_id, units
FROM demo.holdings WHERE account_id = 7;
```

### The proof in plain English

Assume two distinct surviving rows produced the same output. Each key position appears unchanged, so the rows agree on account_id and asset_id. The table key permits at most one such row. The duplicate is impossible. Filtering never adds copies, so DISTINCT has nothing to remove.

### The near miss that must fail

Use two rows (7, 11, 5) and (7, 12, 5). Project only account_id and units. The original DISTINCT query returns (7, 5) once. Deleting DISTINCT returns it twice. A set comparison would miss the defect.

|Variation|Expected policy|
|---|---|
|Key columns reordered|Accept when both survive and positions map correctly.|
|Only asset_id retained with a fixed account|Decline in v0.1. A stronger rule could exploit the filter.|
|A sample happens to contain no duplicates|Decline without an enforced key.|
|Eligible query, same execution plan|Record equivalence and withhold a speed claim.|

## 5. Keep the core independent

**Use a modular Python application with a separately built Lean checker. Start with one process orchestrating isolated tools. Add services only after measuring a need.**

```mermaid
flowchart TD
    A["CLI composition root"]
    B["Parser and catalog"]
    C["Lean process"]
    D["Timing harness"]
    E["Analysis use case"]
    F["Caller-owned ports"]
    G["Pure domain"]
    A --> B
    A --> C
    A --> D
    A --> E
    B --> F
    C --> F
    D --> F
    E --> F
    E --> G
```

### Dependency rules

|Location|Responsibility and permitted dependencies|
|---|---|
|domain/|Immutable query terms, schema facts and rewrite policies. No file access, SQL driver, clock, parser library or framework imports.|
|application/|Analysis use cases, decisions and small interfaces owned by their callers. Imports the domain.|
|adapters/|PostgreSQL catalog, SQL parser, checker process, benchmark runner and report storage. Implements application interfaces.|
|cli/|Parse command options and construct concrete adapters in main. Keep business rules out of command handlers.|
|lean/|Definitions, lemmas, rule proofs, certificate validation and test vectors. No Python runtime dependency.|
|tests/ and fixtures/|Contract suites shared by real and fake adapters, deterministic schemas and counterexamples.|

> Enforcement   A CI import test rejects reverse dependencies. A core test must run without PostgreSQL, Lean, network access or environment secrets.

## 6. Objects and their contracts

**Give each policy one reason to change. Represent SQL terms as immutable data. Put decisions behind small behavioral interfaces.**

```mermaid
flowchart TD
    A["AnalyzeQuery"]
    B["RewriteRule"]
    C["ProofChecker"]
    D["BenchmarkRunner"]
    E["DropRedundantDistinct"]
    F["LeanChecker"]
    G["PostgresTimer"]
    A --> B
    A --> C
    A --> D
    E --> B
    F --> C
    G --> D
```

### Interface sketch • Python

```python
class RewriteRule(Protocol):
    def propose(self, query: BoundQuery) -> Proposal: ...

class ProofChecker(Protocol):
    def check(self, candidate: Candidate) -> ProofOutcome: ...

class BenchmarkRunner(Protocol):
    def measure(self, pair: CheckedPair) -> Measurement: ...
```

### Prevent misuse by construction

Proposal is Candidate or NoMatch. ProofOutcome is CheckedPair, Rejected or Inconclusive. Only the checker adapter constructs a CheckedPair after validating evidence. A benchmark accepts that type and checks its artifact identities at runtime. A Python type annotation alone cannot enforce authenticity.

### A practical substitution test

Run every ProofChecker against the same conformance cases. An adapter that reports success on timeout violates the contract. A fake may simulate success only in tests and must never be selectable by a release build.

> Keep it small   Start with concrete value types and one implementation per external boundary. Extract a variable rule interface when the second rule or a test actually needs it.

## 7. Follow one request through the code

**The application coordinates decisions. Parsing, theorem checking and timing stay in separate collaborators.**

### Illustrative orchestration

```python
def analyze(self, request: AnalysisRequest) -> Report:
    query = self.binder.bind(request)
    proposal = self.rule.propose(query)
    if isinstance(proposal, NoMatch):
        return Report.no_match(proposal)
    return self.assess(proposal)

def assess(self, candidate: Candidate) -> Report:
    outcome = self.checker.check(candidate)
    if isinstance(outcome, CheckedPair):
        return self.evaluate(outcome)
    return Report.unverified(outcome)
```

### Review the behavior

|Principle|Application to VeriSQL|
|---|---|
|Single responsibility|The binder changes with grammar. The rule changes with applicability. The evaluator changes with performance policy.|
|Open extension|Register a second rule in the composition root. Add its theorem and certificate case in Lean through explicit review.|
|Substitution|A checker returning Rejected must never produce a benchmark token. Run the same contract on each implementation.|
|Small interfaces|A report viewer can read evidence but cannot start a database or invoke a proof worker.|
|Dependency inversion|The use case asks for a checker. Only main selects the local Lean process.|

### Errors at the edge

Map expected unsupported input to a domain outcome at the request boundary. Wrap broken pipes, invalid manifests and database disconnects in contextual exceptions. Preserve the cause privately, expose a stable reason and release resources even on cancellation.

> Change test   Replacing the parser should affect its adapter and contract tests. A change to the proof meaning requires a model version bump and replay.

## 8. What Lean must establish

**The theorem concerns a formal query model. Its connection to PostgreSQL depends on parsing, binding, schema evidence and execution assumptions.**

### Model the smallest useful language

Represent a row as a vector of integer values indexed by a checked column position. Represent a table as a finite list of rows with pairwise distinct key projections. Use a list to implement evaluation and permutation equivalence to compare results as bags. Output metadata is checked separately.

### Proof obligations in dependency order

|ID|Lemma or check|Failure example|
|---|---|---|
|L1|Filtering preserves pairwise key uniqueness.|A later operator that multiplies rows cannot reuse this lemma.|
|L2|Equal projected rows imply equal keys when every key slot is recoverable.|Dropped asset_id breaks the witness.|
|L3|Mapping the projection over filtered rows produces a duplicate-free list.|Projection accidentally repeats one position in place of another.|
|L4|Deduplication preserves the bag of a duplicate-free list.|A set-only evaluator conceals multiplicity errors.|
|R01|Compose L1–L4 for every valid table and supported predicate. Verify matching output descriptors.|A modified WHERE clause changes the query.|

### The theorem contract • mathematical pseudocode

```text
For all schema S, query q and instance D,
  valid(S, D) and acceptsR01(S, q)
  imply bag(eval(q, D)) = bag(eval(dropDistinct(q), D)).
```

### Keep the statement narrow

Use mathematical integers with a representability condition. Equality on checked values requires no arithmetic overflow model. An arithmetic rewrite would require a new proof covering PostgreSQL types and error behavior. Do not extend this theorem by analogy.

> Exit test   Remove the key coverage premise and show the two-row counterexample. If the weakened claim still passes, investigate the model before adding any rules.

## 9. Bind a proof to the actual edit

**Never trust a Boolean named verified. Reconstruct the proposed change inside a pinned checker and compare the complete bound terms.**

```mermaid
flowchart TD
    A["Original SQL"]
    B["Candidate SQL"]
    C["Catalog snapshot"]
    D["Bind and encode both"]
    E["Lean replay"]
    F{"Exact match?"}
    G["Issue checked pair"]
    H["Reject"]
    A --> D
    B --> D
    C --> D
    D --> E
    E --> F
    F -->|yes| G
    F -->|no| H
```

### Certificate contents

Record the input and output SQL digests, full typed terms, resolved relation and column identities, key witness positions, catalog fingerprint, output descriptors, rule ID, model revision and checker build. Include exact source bytes in the private replay bundle.

### Validation sequence

1. Parse both SQL strings independently. Resolve identifiers against the same catalog. Fail on unknown fields, duplicate JSON keys, invalid positions, unconsumed syntax or unsupported operators.

2. Decode plain data in Lean. Check all indices and key witnesses. Recompute the output by deleting exactly the DISTINCT marker. Compare the complete result with the submitted candidate.

3. Prove once that checker acceptance implies the semantic theorem. Run the pinned checker on each certificate. Retain its verdict and the audited theorem dependency list. Never compile user-supplied proof scripts.

4. Rebind before replay. A changed catalog, SQL byte sequence, toolchain or rule revision invalidates prior approval and starts a new analysis.

> Trust boundary   The SQL parser, binder, catalog reader, executable checker build and PostgreSQL execution remain trusted components. A checked model does not certify a live deployment.

## 10. Control the evidence chain

**A reviewer should be able to replay a result offline and identify exactly which dependency could invalidate it.**

### Proof build policy

Pin the Lean toolchain and library revisions. Build from a clean checkout. Inspect the public soundness theorem with #print axioms. Fail on sorryAx, new axioms, unchecked shortcuts and unreviewed dependencies. Record any approved foundational axioms explicitly. A source-text scan alone is insufficient.

### Failure handling

|Event|Required action|User-visible result|
|---|---|---|
|Unsupported construct|Stop before generation. Return the source span.|Unsupported|
|Candidate differs from derived term|Reject the certificate. Save a minimal reproduction.|Rejected|
|Timeout, crash or malformed checker response|Stop. Never fall back to sampled equivalence.|Inconclusive|
|Schema changed during review|Discard approval and rebind both queries.|Stale|
|PostgreSQL comparison disagrees|Block that rule version. Check the binder, model and fixture.|The answers differ|
|Benchmark noisy or slower|Preserve the checked proof and promise no saving.|No measured gain, or Speed unclear|

### Replay inventory

One JSON file holds the evidence, so no part can go missing or come from another run.

```text
format              version of the file's layout
postgresql          version that the evidence covers
evidence.original   query, as VeriSQL writes it
evidence.candidate  exact proposed query
evidence.table      every table detail that VeriSQL read
evidence.certificate  exact text that the Lean checker accepted
evidence.checker    fingerprint of the checker's source, settings and toolchain
```

The file holds no verdict, because replay asks the checker again. Measured times are in a file of their own, which names this one by its fingerprint.

> Incident rule   A discrepant fixture becomes a permanent regression. Invalidate affected recommendations, notify pilot owners and require independent review before restoring the rule.

## 11. Benchmark the query PostgreSQL runs

**A proof of equivalence says nothing about speed. Compare the candidate against the original with the normal PostgreSQL planner enabled.**

> Built differently   `verisql measure` finds from how many returned rows a proven change saves time, on made-up tables of several kinds. It asks for 1.25 ms in every kind and session instead of 10%, because only the user knows how long the whole query takes. The contract has the exact rules, and `benchmarks/README.md` tests them on unseen tables. The protocol and policy below are the original proposal.

### Experiment protocol

1. Generate deterministic fixtures with recorded seeds. Use small, medium and large tables, uniform and skewed account sizes, empty matches and a high-cardinality result. Keep schema, indexes, statistics, settings and role fixed. Run ANALYZE after loading.

2. Use a disposable database without writers. Compare result descriptors and both directions of EXCEPT ALL within the same snapshot. Compare streamed tuple counts independently on bounded fixtures. Exclude correctness checks from timings.

3. Capture EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) separately. Inspect sort, aggregate, index, spill and buffer behavior. Time normal executions through the final fetched row using a monotonic clock.

4. Warm up each query five times. Randomize AB or BA for 30 paired runs per fixture. Record raw times, row counts and run order. Repeat the experiment in a fresh session. Mark warm-cache data explicitly.

### Proposed acceptance policy • tune before pilot

|Signal|Decision|
|---|---|
|Effect|For the declared target workload, median paired reduction of at least 10% and at least 1 ms absolute improvement in both sessions.|
|Uncertainty|Bootstrap paired reductions with a fixed seed. Require the 95% interval for the median to exclude zero. Increase samples for noisy or correlated runs.|
|Guardrails|Withhold if another representative fixture slows by more than 5% in median time. Collect at least 200 observations per query before making tail claims.|
|Reporting|Publish all fixtures, including regressions. Distinguish end-to-end latency from server execution and estimated planner cost.|

> Example only   A drop from 12 ms to 9 ms is a 25% reduction and 1.33× speedup. One observation cannot pass the release policy. No measured results are claimed here.

## 12. Test from the smallest counterexample

**Write a failing behavior test, implement the smallest change, then refactor with the suite green. Keep proof tests and PostgreSQL tests independent.**

### Required regression suite

|ID|Fixture or mutation|Expected behavior|
|---|---|---|
|Q01|Empty table and one matching row|Equal bags, matching descriptors.|
|Q02|Two rows share account and units, differ by asset|Reject a missing key component. Demonstrate two copies versus one.|
|Q03|Swap output columns only in the proposed SQL|Reject candidate even if values happen to match.|
|Q04|Change predicate literal or relation identity|Reject before timing.|
|Q05|Drop the key, defer uniqueness or introduce inheritance|No approval. Rebinding invalidates prior evidence.|
|Q06|Unknown AST node, extra statement or volatile function|Reject without executing any input.|
|Q07|Checker times out or writes a truncated artifact|Inconclusive, no CheckedPair and no partial report publication.|
|Q08|Valid proof with identical timing samples|Report equivalence only.|
|Q09|Repeat a completed request and cancel during replay|No duplicate publication or orphaned process.|

### Find mistakes the examples miss

Enumerate all subsets of a tiny valid two-column relation and every supported projection. Generate larger random cases with recorded seeds. Shrink divergences. Mutate the checker by dropping a premise, altering a token or swapping a key slot. Require each mutation to be caught.

### Protect test quality

Use a holdings fixture builder with explicit defaults. Give each test one reason to fail. Keep timing thresholds out of unit tests. Inject a fake clock and deterministic sample sets. Keep a real PostgreSQL suite for SQL semantics and driver behavior.

> Evidence standard   Differential tests can falsify a translation. They do not establish universal equivalence. Lean and PostgreSQL provide different kinds of evidence.

## 13. Isolate work and handle cancellation

**The local release runs serially. Keep parallelism outside the domain so the same analysis can later run in a bounded worker pool.**

```mermaid
flowchart TD
    A["Queued"]
    B["Running"]
    C{"Valid lease?"}
    D["Published"]
    E["Discard stale write"]
    F["Cancelled"]
    G["Expired"]
    A --> B
    B --> C
    C -->|yes| D
    C -->|no| E
    B --> F
    B --> G
    G --> A
```

### Local execution

Use a fresh private directory per run, a supervised child process and a deadline per stage. On cancellation stop the process group, close the database connection and remove scratch files. Write to a temporary bundle and publish by atomic rename after validation.

### When a queue becomes necessary

|Hazard|Control|
|---|---|
|Duplicate delivery|Claim work using a unique request identity and a renewable lease. Store the attempt number.|
|Worker dies or returns late|Fence final writes by current attempt and state. Reclaim expired work. A stale completion must fail.|
|Resource contention|Use a bounded queue, a concurrency cap and a single timing worker per reserved host. Never hold database locks while waiting for Lean.|
|Shutdown|Stop intake, drain within a deadline, cancel remaining jobs and reclaim leases. Make cleanup safe to repeat.|

### Concurrency acceptance test

Force a pause after claim, expire the lease, let a second worker finish, then resume the first. Assert one published bundle. Repeat under varying worker counts, forced delays, queue saturation and shutdown.

> Retry policy   Retry transient infrastructure errors once with a clean workspace. Never retry a semantic rejection as though it were a transient outage.

## 14. Data handling and release controls

**Start with synthetic data on a local machine. Real repositories and hosted workloads require a separate approval and isolation design.**

### Threats and controls

|Exposure|Engineering requirement|
|---|---|
|Untrusted SQL|Use a strict grammar and bound allowlist. Execute only regenerated, round-tripped terms in disposable fixtures. Never execute supplied setup scripts or unrestricted SQL.|
|Database authority|Separate fixture provisioning from analysis. Use read-only analysis credentials with access only to fixture relations. Restrict session settings and enforce statement and lock deadlines.|
|Untrusted tools|Run pinned binaries without shell interpolation. Bound CPU, memory, temporary storage, input size and result size. Deny unrelated network and host access.|
|Sensitive evidence|Treat query text, literals, plans and schema names as private. Log reason codes, durations and opaque run IDs. Keep replay bundles local and export redacted summaries by default.|
|Supply chain|Lock dependency versions, inventory licenses, check provenance and test upgrades against the fixed corpus. Record release artifacts and a rollback version.|

### Local operating defaults

Propose a 64 KiB SQL limit, a 30-second checker budget and a 60-second statement limit. Configure these once at startup. Measure resource consumption before raising them. Store temporary runs only for the session. Retain explicit exports until the owner deletes them.

### Before a hosted pilot

Require access review, tenant-scoped artifact authorization, retention and deletion tests, consent for any external model, quotas, cost alerts and a tested restore path. Use scoped repository access. Start read-only and request write permissions only for user-approved drafts.

> Stop condition   If an input cannot be isolated, it is ineligible for execution. Return a reason and keep offline modeling available where appropriate.

## 15. Book guidance as engineering policy

**Use the uploaded edition as the team reference. Page ranges below use the PDF viewer count, including front matter. These are project-specific applications of the guidance.**

### Chapters 1–9

|Chapter / PDF pages|VeriSQL convention|Evidence at review|
|---|---|---|
|1 / 32–47|Improve a touched area in a small, focused change. Preserve behavior during cleanup.|Show a green baseline and separate cleanup diff.|
|2 / 48–61|Use a stable vocabulary. A candidate is proposed, a checked pair is accepted by the model, a recommendation passes timing.|Reject ambiguous names such as QueryManager, data2 or isGood.|
|3 / 62–83|One task and one level of detail per function. Prefer zero to two inputs. Replace selector flags with distinct operations.|Split checkAndRun(query, fast) into check and measure.|
|4 / 84–105|Explain the reason for a surprising premise. Remove stale narratives, disabled code and change histories.|Link key coverage to Q02. Document public contracts and hazards.|
|5 / 106–123|One formatter per language. Place entry points before collaborators and keep related definitions together.|Run formatting in CI. Review proof readability manually.|
|6 / 124–133|Use value records for query syntax and evidence. Let objects own decisions. Avoid nested access to adapter internals.|Ask the catalog for resolved facts rather than traversing driver state.|
|7 / 134–143|Represent normal outcomes explicitly. Raise contextual exceptions for broken infrastructure. Never use null as a verdict.|Assert cleanup and redaction on interrupted writes.|
|8 / 144–151|Wrap external APIs. Keep their types within adapters. Write small learning tests before relying on a library.|Replay parser and database fixtures on dependency changes.|
|9 / 152–165|Write clear, fast, independent, repeatable tests with automatic verdicts. Test one concept at a time.|A failing test precedes each defect fix. No test order dependency.|

> Review priority   Correct behavior comes first. Use names, small units and low duplication to make that behavior understandable. Avoid arbitrary class counts or line limits.

## 16. From case studies to team habits

**Apply the reasoning behind the Java examples to Python and Lean. Use Lean definitions and lemmas where mathematical structure is clearer than a class hierarchy.**

|Chapter / PDF pages|How the team applies it|
|---|---|
|10 / 166–183|Keep a rule cohesive. If a class both reads PostgreSQL metadata and decides key coverage, separate those responsibilities. Unit-test coverage without a database.|
|11 / 184–201|Construct dependencies in main. Isolate logging, deadlines and persistence. Delay queue and web framework choices until a use case needs them.|
|12 / 202–207|Keep tests green, remove duplicated knowledge, make intent explicit and minimize unnecessary elements. Resist a speculative abstract factory for a single rule.|
|13 / 208–223|Separate scheduling from analysis. Prefer immutable inputs, bounded work and explicit shutdown. Investigate intermittent test failures.|
|14 / 224–281|Apply the Args refactoring approach to a growing rule dispatcher. Characterize behavior, move one case to a rule object, rerun tests, then remove the legacy branch.|
|15 / 282–297|Apply the JUnit comparison example to the report diff. Separate common-prefix calculation from rendering. Test empty, identical, overlapping and one-character differences.|
|16 / 298–315|Use the SerialDate approach before replacing a binder. Characterize current behavior, distinguish defects from contract, then introduce checked column positions and precise boundaries.|
|17 / 316–347|Use the review map on the next page. A justified exception records its rationale, reviewer, follow-up and regression coverage.|
|Appendix A / 348–379|Model compound operations explicitly. Test lease expiry between read and publication. Avoid circular resource waits and measure serial throughput first.|
|Appendix B / 380–439|Pair each legacy example with tests and a replacement. Review integer boundaries, invalid positions, reordered columns and exact endpoints as carefully as calendar transitions.|
|Appendix C / 440–441|Use stable heuristic identifiers in review comments. Cross-reference each recurring defect with a fixture or an automated check.|
|Epilogue / 442|End a change with the next maintainer in mind. Record the smallest reproducible failure and the reason for a non-obvious rule.|

## 17. Pull request review map

**Use these identifiers to locate the corresponding discussion in Chapter 17. Each row translates a group of heuristics into a concrete review question.**

|Book IDs|Question reviewers should answer|
|---|---|
|C1–C5|Do comments explain a current constraint or hazard? Have obsolete notes, commented code and redundant narration been removed?|
|E1–E2|Can a clean checkout build and test with one command each after documented prerequisites?|
|F1–F4|Does each function have a small meaningful input list, a clear return value, no mode switches and a live caller?|
|G1–G5|Are SQL fixtures separate from logic? Do all advertised cases work? Are boundary checks active and shared facts defined once?|
|G6–G12|Is the abstraction consistent? Are base policies independent of concrete implementations? Is the public surface small and free of dead or distant clutter?|
|G13–G18|Does the owner of a fact make the decision? Are unrelated responsibilities, hidden selectors and unnecessary global state absent?|
|G19–G24|Do names reveal behavior? Can a reviewer explain the algorithm, see dependencies and add a policy without editing unrelated branches?|
|G25–G30|Are thresholds named, units precise and states represented by types? Is the central condition a clear positive predicate with one job?|
|G31–G36|Is operation order explicit in the types? Are edge calculations centralized, settings supplied from above and deep navigation avoided?|
|J1–J3|Translate Java-specific advice deliberately. Keep imports legible, never inherit constants and use closed variants for outcomes. Follow Python and Lean conventions.|
|N1–N7|Can someone new to VeriSQL distinguish a proposal from a recommendation? Do names reveal side effects and avoid type prefixes and private shorthand?|
|T1–T9|Have coverage gaps, trivial cases, skipped tests, nearby defects and failure patterns been reviewed? Does the quick suite still provide fast feedback?|

### Definition of done

A reviewer can replay the feature, name its unsupported cases, point to its owning module and explain the evidence. Require one independent review for changes to the trusted translation or proof boundary before public release. If working solo, label the build experimental until reviewed.

## 18. Build in six increments

**Planning estimate for one developer working 15–20 hours per week. These are effort ranges for a local prototype. Re-estimate after the first theorem and binder spike.**

|Stage|Work package|Exit gate|
|---|---|---|
|01 • 1–2 weeks|Pin tools, write glossary, collect three fixtures and baseline the original plans. Draft the report before implementing it.|One command creates reproducible fixtures. Positive and negative examples are agreed.|
|02 • 3–5 weeks|Implement Lean row, key, filter, projection and deduplication definitions. Prove L1–L4 and R01.|A clean build checks the theorem. A reviewer can explain each premise.|
|03 • 2–4 weeks|Build the parser adapter, catalog snapshot, typed terms and deterministic renderer.|Every supported sample round-trips. Unsupported syntax is rejected before execution.|
|04 • 3–5 weeks|Connect the rule, certificate decoder, soundness lemma and CLI. Add offline replay.|Tampering, malformed data, timeouts and drift fail closed.|
|05 • 2–3 weeks|Build fixture generator, bag comparison, timing runner and Markdown report.|Raw evidence reproduces the final verdict, including a no-gain case.|
|06 • 2–3 weeks|Exercise failures, review the trust boundary, publish a demo and gather pilot feedback.|Reproduce a positive case, a refusal and a stale result from a fresh checkout.|

### Planning envelope

Total estimate is 13–22 weeks, roughly 195–440 hours. Learning Lean and proving the executable checker sound may dominate the schedule. Reserve the first two stages for feasibility. A hosted service, repository bot and arbitrary SQL support are outside this estimate.

### Cost and ownership

The solo developer owns implementation, fixtures and documentation. Seek a Lean reviewer for theorem scope and a PostgreSQL reviewer for binding and benchmark validity. Track developer hours, CI minutes, disk per fixture and review time. Use local compute initially with no required model API.

> Scope control   If proof work exceeds its timebox, reduce the grammar to projection only. Keep the counterexample, fail-closed behavior and replay requirements.

## 19. First sprint and repository contract

**A new contributor should be able to reproduce the problem before reading implementation details. The commands below exist.**

### First ten working sessions

|Session|Deliverable|Proof of completion|
|---|---|---|
|1–2|Write the product contract and decision records for bag semantics, trusted boundaries and no auto-merge.|Reviewer can tell when the product must decline.|
|3–4|Provision the holdings fixture. Write Q01–Q03 with both directions of bag comparison.|Deleting DISTINCT fails the near miss.|
|5–6|Define finite rows, checked key positions and the valid-table predicate in Lean.|Two-row example evaluates as expected.|
|7–8|Prove filtering preserves uniqueness. Test a reordered composite key.|A clean build checks L1 and the witness fixture.|
|9–10|Draft the CLI report and profile baseline plans. Re-estimate remaining proof work.|Demo shows a justified refusal without claiming verification.|

### Proposed developer workflow

```text
make bootstrap
make build
make test
make check
verisql analyze query.sql --save evidence.json
verisql replay evidence.json --check-table
verisql measure evidence.json --save speed.json
verisql replay evidence.json --speed speed.json
```

### Continuous integration

Pull requests run formatter, static typing, dependency checks, unit tests, clean Lean build, theorem audit and a small PostgreSQL suite. Nightly runs expand the generated corpus and replay previous reports. Dedicated performance runs use a controlled host. Shared CI timing never authorizes a recommendation.

### Release and rollback

Version the report contract, model and rule pack separately. Test install and replay from the packaged artifact. Tag a known-good build and retain its fixture seeds. Disable a suspect rule first, then restore the prior release and invalidate affected reports.

## 20. Decide what earns a second release

**A working proof is a technical milestone. A useful product must also find changes developers would accept and the database would benefit from.**

### Pilot design

Invite three backend teams to run the tool locally on approved, sanitized queries. Record total submitted, supported, matched, checked, faster and accepted counts separately. Ask why each rejected suggestion was declined. Review the funnel before adding features.

|Observation|Decision|
|---|---|
|Most inputs are unsupported|Rank excluded syntax by actual frequency. Add one construct with semantics, counterexamples and a migration plan.|
|Most checked queries have unchanged plans|Compare PostgreSQL's native plan with each rule. Prioritize expensive cases identified by users.|
|Users cannot evaluate the assumptions|Improve the evidence view and add a one-command replay before adding more automation.|
|A counterexample survives a green report|Suspend the affected rule immediately. Fix the model or translation and replay every affected case.|

### Expansion sequence

R02 could remove a redundant equality repeated in an AND expression. Extend boolean semantics and check whether the planner already simplifies it. For a later join rule, prove exactly one visible parent per child and preserve multiplicity. Address nullable keys, deferred constraints and visibility before enabling it.

### When AI earns a role

Use AI for ranking existing rules or suggesting candidate terms in a restricted grammar. Require the same deterministic checks. Never accept model-provided schema facts. Compare additional verified wins against inference cost, latency and disclosure risk.

### Distribution

Start with a free local evaluation. Explore a paid team edition for shared evidence, policy management and private deployment only after interviews establish demand. Track accepted improvements and ongoing support cost before setting prices.

> Defer deliberately   Repository comments, hosted storage, parallel workers and multi-dialect support each need an observed user problem and a named owner.

## 21. Review and replay checklist

**Use this page at the release meeting. A missing safety or correctness item blocks a recommendation. A missing performance item leaves the proof result intact.**

### Reviewer sign-off

|Owner|Evidence to inspect|
|---|---|
|SQL reviewer|Exact input and output, schema and role snapshot, supported grammar, column descriptors, key mapping and the nearest negative case.|
|Proof reviewer|Theorem statement and dependencies, acceptance implication, checker identity, mutation tests and a replay on the same bundle.|
|Performance reviewer|Baseline plan, normal planner settings, raw paired timings, cache conditions, seed, uncertainty, regressions and measurement scope.|
|Maintainer|Chapter 17 review, dependency boundaries, cleanup on failure, one-step commands, version changes, documentation and rollback.|
|Pilot engineer|Workload matches the target, order is irrelevant, schema is current, private data stays local and a human controls deployment.|

### Reference material

Robert C. Martin and contributors, Clean Code: A Handbook of Agile Software Craftsmanship, supplied clean-code.pdf. The chapter map uses physical PDF pages. The book informs engineering practice. The product scope, staffing estimates, thresholds and APIs are proposed design decisions.

[PostgreSQL 19 • SELECT and DISTINCT](https://www.postgresql.org/docs/19/sql-select.html)

[PostgreSQL 19 • Constraints and composite keys](https://www.postgresql.org/docs/19/ddl-constraints.html)

[PostgreSQL 19 • Reading execution plans](https://www.postgresql.org/docs/19/using-explain.html)

[Lean Language Reference • Validating a Lean proof](https://lean-lang.org/doc/reference/latest/ValidatingProofs/)

### What the deliverable establishes

This is an implementation plan. The diagrams describe intended behavior. The Python fragments and theorem contracts are design sketches. No VeriSQL implementation, accepted Lean theorem, measured speedup or external review is claimed.

> First decision   Approve the supported grammar and counterexample on pages 4–5 before any UI, agent or deployment work.
