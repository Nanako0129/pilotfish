# Contributing to pilotfish

Thanks for improving pilotfish. This repository packages policy, role templates,
installation instructions, and behavioral evidence; a wording-only change can
alter runtime orchestration, while a one-line frontmatter change can invalidate
an exact-byte fixture. Contributions should keep those surfaces synchronized
without rewriting historical evidence.

## Set up a checkout

pilotfish has no project dependency installation step. Use a recent `python3`
and a clean branch based on the pull request's intended base.

```bash
git clone https://github.com/Nanako0129/pilotfish.git
cd pilotfish
git switch -c your-change
python3 -m unittest discover -s tests -v
```

The test suite uses the Python standard library. The `plugin-pi` argv tests in
`tests/test_pi_plugin.py` also run `node`, which must load the TypeScript
file directly (Node.js 22.18+ or 23.6+; tested on 24). Without such a `node`
on `PATH` they are skipped and the rest of the suite still runs. Fixture-local `npm test`
commands described under `benchmarks/` apply to those disposable benchmark
repositories, not to the pilotfish repository itself.

## Keep each source authoritative

| Surface | Authority and contribution rule |
|---|---|
| `templates/claude-md.orchestration.md` | Model-independent orchestration policy. Role names belong here; model bindings do not. |
| `templates/agents/*.md` | Current role prompts, tool boundaries, models, and effort settings. Change the role frontmatter here. |
| `install/AGENT-INSTALL.md` | Installer behavior and merge contract. Preserve idempotency and the user's existing configuration. |
| `README.md`, `README.zh-TW.md`, `docs/` | User-facing behavior and design rationale. Keep English and Traditional Chinese claims aligned when both surfaces cover the change. |
| `benchmarks/*/results.json` | Machine-readable evidence. Add new observations; do not relabel failed, superseded, or historical runs. |
| `benchmarks/*/*-snapshot/` | Exact historical runtime inputs. Never regenerate an old snapshot to match newer templates. |

Keep claims within the evidence collected. Static tests can establish template
shape and invariants; they cannot establish that Claude dispatched a role.
A live Gate can establish the behavior it actually exercised; it does not prove
lower cost, lower latency, or general efficiency without an appropriate
controlled comparison. Record unexercised controls and failed attempts instead
of silently extending a passing result.

## Preserve generated payload provenance

[`build-agents-json.py`](./benchmarks/baton-compatibility/build-agents-json.py)
is the only supported builder for the current eight-role `--agents` payload:

```bash
python3 benchmarks/baton-compatibility/build-agents-json.py templates/agents
```

When a role template changes, update current candidate evidence from the
builder output. Do not paste a hand-reordered JSON object and do not replace the
payload stored beside an already-recorded runtime Gate.

| Evidence | Required treatment |
|---|---|
| Historical Gate payload | Preserve the exact bytes and its `final_gate_*` hash. |
| Current generated candidate | Record its builder-derived `release_candidate_*` hash separately. |
| New live Gate | Add or version a new snapshot and runtime record; do not overwrite the previous run. |
| Post-Gate template change | State the exact delta, whether the changed role was exercised, and what has not been rerun. |

Hash conventions are part of the evidence contract:

| Input | SHA-256 bytes |
|---|---|
| Policy or ordinary file | File bytes exactly as committed. |
| `agents.json` passed through shell command substitution | File bytes with repository trailing newline stripped. |
| Prompt provenance | Record both file bytes and the shell-normalized runtime-input bytes. |

Use LF line endings. A CRLF conversion or an extra newline changes exact-byte
hashes even when rendered content looks identical. The policy contract tests
rebuild the current candidate and verify the recorded evidence contract.

## Independent semantic-equivalence reading

For changes to behavior-bearing prompt templates—`templates/claude-md.orchestration.md`
and `templates/agents/*.md`—complete an independent semantic-equivalence reading
before release readiness. This procedure applies only to those prompt-bearing
templates (the policy/agent templates above); it excludes the configuration file
`templates/settings.snippet.json`.

PR evidence must record the exact base revision, every changed template path, and
the identity of an independent semantic reader who did not author the template
change.

The independent record must also include the exact reviewed template candidate
revision identity (commit and tree) and a SHA-256 for every changed prompt-template
file:

```text
reviewed template candidate commit: <commit SHA>
reviewed template candidate tree: <Git tree SHA>
changed-template records:
  present or added:
    path: <changed prompt-template path>
    current SHA-256: <SHA-256>
  deleted:
    path: <deleted prompt-template path>
    prior SHA-256: <SHA-256>
    current: absent
```

Pair every modified rule or role section with its prior counterpart. Copy the
exact text on each side; never invent a counterpart. For an addition, record the
current text and the exact marker `prior: absent`. For a deletion, record the
prior text and the exact marker `current: absent`. A compact pair record is:

```text
base revision: <exact commit SHA>
changed template paths: <every changed prompt-template path>
independent semantic reader: <identity>; did not author the template change
pair: <rule or role section>
prior: <exact prior text | absent>
current: <exact current text | absent>
semantic result: behaviorally unchanged | changes what an agent would do
disposition: FIX | DEFER | REJECT
rationale: <why the disposition is correct>
```

For a present or added changed prompt-template, record its current SHA-256 and
verify that final current bytes match it. For a deleted prompt-template, record
its prior SHA-256 plus exact `current: absent`; no current hash is required, and
the final pre-tag gate verifies the path remains absent.

A rename is exactly two records: deletion of the old path with its prior
SHA-256 and `current: absent`, plus addition of the new path with `prior: absent`
and its current SHA-256; there is no magical rename equivalence.

The reader reports only differences that change what an agent would do. Mark
each pair `behaviorally unchanged`, or record the semantic difference with a
main-owned `FIX`, `DEFER`, or `REJECT` disposition and rationale. Additions and
deletions require an explicit semantic disposition. All dispositions must be
complete before release readiness.

Any prompt-template edit after the reading invalidates the record. The independent
reader must repeat or update affected pair readings and record the new reviewed
template candidate identity and hashes; completed dispositions alone are
insufficient. Any reappearance of a deleted old path or missing/changed added
path stops before the tag and requires a reread/update.

Generated non-template artifact changes from the renderer do not invalidate the
independent reading when recorded changed-template SHA-256 values remain
identical. Do not require the final release tree to equal the reviewed template
candidate tree when only those generated artifacts changed.

After renderer/tests and the final release commit, record the final release
candidate commit and tree separately. For every present or added changed
prompt-template, prove its current SHA-256 equals the independent record and its
final current bytes match it; for every deleted path, prove it remains absent. If
any added path is missing or changed, or any deleted path reappears, stop before
the tag and repeat or update the reading. A tree-identical squash merge may map
the reviewed PR head to a new commit SHA only when recorded tree equality and
every changed-template byte hash are identical; record both commit identities.

Phrase assertions, byte/hash checks, renderer checks, and live behavioral Gates
are supporting evidence; none substitutes for independent semantic reading.
Issue #40 is evidence that phrase checks missed behavior changes.

## Verify the change

Run the narrowest relevant test while editing, then the complete suite before
opening or updating a pull request:

```bash
python3 -m unittest \
  tests.test_policy.PolicyContractTests.test_baton_gate_snapshot_matches_recorded_hashes \
  -v

python3 -m unittest discover -s tests -v
```

### Behavioral orchestration changes

Changes to dispatch eligibility, planning-skill activation, ownership,
background scheduling, result collection, or verifier boundaries need a
behavioral Gate when the pull request makes a runtime claim. A spontaneous or
cue-free claim requires a neutral user prompt: scan the prompt and fixture for
agent, role, skill, policy, delegation, orchestration, parallelism, fan-out, and
the named planning skill. An explicitly plan-first or user-directed delegation
Gate may name those mechanisms, but must not be presented as spontaneous.

Record each observable layer separately:

| Layer | Minimum evidence |
|---|---|
| Availability | Whether the skill or named role appeared in runtime initialization. |
| Activation | The observable skill invocation, distinct from mere availability. |
| Dispatch | Named role, background or foreground mode, and absence of an invocation-level model override. |
| Completion | Every dispatched result collected before dependent synthesis, with ownership overlap checked. |
| Acceptance | Repository-owned checks run against the final artifact bytes, after the last write. |

Pin the policy bytes, generated agents payload, client version, model route, and
skill source used by each run. Retain failed attempts and version differences.
A single passing Gate can establish reachability for that exact input; it does
not establish activation frequency, causality, latency, cost, or efficiency.

If the change claims runtime behavior, also run the documented isolated
reproduction for that behavior and publish the actual disposition. Never run
`--dangerously-skip-permissions` in a valuable checkout; benchmark instructions
that use it are limited to disposable fixtures.

## Prepare the pull request

| Check | Expected evidence in the pull request |
|---|---|
| Scope | Explain the user-visible or policy outcome and what is intentionally unchanged. |
| Synchronization | List every affected policy, role, installer, English, Traditional Chinese, and benchmark surface. |
| Provenance | Distinguish historical runtime input from the current generated candidate. |
| Verification | Include exact commands and results; state explicitly when a live Gate was not run. |
| Claims | Avoid causal, quality, cost, latency, or efficiency claims beyond the published controls. |
| Automation | If AI or another automated tool materially authored the change, disclose it and state what was independently verified. |

Use a concise Conventional Commit subject for non-trivial work, followed by a
body that records the concrete behavior, control flow or evidence boundary,
important trade-offs, and verification actually included in the commit.
