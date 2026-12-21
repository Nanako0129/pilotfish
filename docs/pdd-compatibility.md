# PDD (`pdd-kit`) compatibility and review-convergence discipline

## Table of contents

- [Purpose](#purpose)
- [When to compose `pdd-kit`](#when-to-compose-pdd-kit)
- [Composition lifecycle](#composition-lifecycle)
- [Conflict resolution between pilotfish and `pdd-kit`](#conflict-resolution-between-pilotfish-and-pdd-kit)
- [Anti-whack-a-mole convergence rules](#anti-whack-a-mole-convergence-rules)
- [Platform mapping](#platform-mapping)
- [End-to-end installation requirements](#end-to-end-installation-requirements)
- [Verification and claim boundary](#verification-and-claim-boundary)

---

## Purpose

This document specifies how pilotfish composes optionally with [githubnext/pdd-kit](https://github.com/githubnext/pdd-kit) (Proof-Driven Development) when formal verification is warranted, and defines the standalone review-convergence rules that prevent iterative code review from devolving into whack-a-mole churn even when `pdd-kit` is not installed.

> **Core rule:** pilotfish never bundles, searches for, or installs `pdd-kit`. When `pdd-kit` skills are listed in the session, pilotfish composes with them under the boundaries below; when absent, pilotfish applies its standalone Plan and convergence rules unchanged.

---

## When to compose `pdd-kit`

| Scenario | Compose `pdd-kit`? | Rationale |
|---|---|---|
| User explicitly requests formal verification or invokes `pdd-kit` (`pdd-plan`, `pdd-prove`, `pdd-ship`) | Yes (if listed) | User requested proof-backed assurance directly |
| Critical state machine, protocol, lock/recovery flow, parser/serializer, migration, or security invariant where prose/test review struggles to converge | Yes (if listed) | Formal spec + checker closes whole classes of invariant drift before implementation |
| Routine docs, UI layout, copy edits, or simple CRUD/glue code | No | Proof overhead outweighs benefit; keep direct or normal pilotfish lifecycle |
| `pdd-kit` skills are not listed in the session | No | Never search for, download, or install `pdd-kit`; apply pilotfish's standalone spec-completeness and convergence rules |

---

## Composition lifecycle

```mermaid
flowchart TD
    SHAPE["Interaction shape: explore_then_plan"]
    RO["First turn: discovery_read_only
(no writes before authorization)"]
    AUTH{"pdd-kit listed AND user
authorizes PDD spec authoring?"}
    PLAN["pdd-plan: write specs, stubs,
SPOTs, plans/ & research/
(plan-only writes docs only)"]
    ADV1["Cross-family spec adversaries
(pdd-plan Step 5) + pilotfish plan-verifier"]
    APPROVE{"Explicit user approval
(plan.ready -> approved)"}
    PROVE["pdd-prove: production bodies,
proofs, checker + mutation +
2 cross-family adversaries + trust receipt"]
    VERIFY["pilotfish verifier:
TRUSTED assumptions, host build,
integration wiring, out-of-spec paths"]
    SPECFIX["Spec defect found ->
return to pdd-plan / new epoch
(never weaken approved spec)"]
    STD_PLAN["Standalone pilotfish Plan
(remains read-only until approval) +
pilotfish plan-verifier when triggered"]
    STD_APPROVE{"Explicit user approval"}
    STD_IMPL["Implementation +
pilotfish verifier when risk-triggered"]

    SHAPE --> RO --> AUTH
    AUTH -->|Yes| PLAN --> ADV1 --> APPROVE
    AUTH -->|No / pdd-kit absent| STD_PLAN --> STD_APPROVE
    AUTH -->|Pending authorization| RO
    APPROVE -->|Approved| PROVE --> VERIFY
    STD_APPROVE -->|Approved| STD_IMPL
    PROVE -.->|Spec defect| SPECFIX -.-> PLAN
    VERIFY -.->|Spec defect| SPECFIX
```

The diagram separates planning-time contract authoring from post-approval implementation and keeps formal proof checks complementary to runtime integration verification.

---

## Conflict resolution between pilotfish and `pdd-kit`

| Clash area | Naive conflict | Resolution in pilotfish |
|---|---|---|
| Planning-phase writes vs approval gate | `pdd-plan` Step 3 writes contracts, signatures, stubs, SPOTs, `plans/<key>.md`, and `research/<key>.md` before `approved`, while pilotfish forbids source edits before approval | Keep the first `explore_then_plan` turn strictly `discovery_read_only`. Once the user explicitly authorizes PDD spec authoring (or directly invokes PDD), `pdd-plan` spec/stub/SPOT/plan/research writes count as planning work (`plan only` writes docs only). Production bodies and proofs still wait for `plan.ready` and explicit user approval |
| Cross-family adversaries vs named-role routing | `pdd-plan` Step 5 and `pdd-prove` Step 3 require two independent adversaries on two different model families other than Main's, while pilotfish forbids ad-hoc model overrides on named roles | Permit cross-family adversary dispatches strictly for PDD spec review and proof attack, without relaxing leaf isolation, approval gates, or non-PDD role routing |
| `pdd-prove` vs `verifier` deduplication | Re-auditing proven invariants in `verifier` duplicates effort, while trusting a raw prover exit 0 bypasses spec/adversary review | A complete `pdd-prove` pass (checker receipt + mutation check + both cross-family adversaries passing in the same round + `pdd-kit tool <backend> trust` receipt where applicable) covers formal-scope invariants for proven units. pilotfish `verifier` focuses on the unproven boundary: `// TRUSTED:` assumptions, host build/integration wiring, and out-of-spec behavior. A raw prover exit 0 alone never substitutes for `verifier` |
| Spec Freeze vs iterative patching | Fixing a failing proof or review comment by weakening a contract masks real bugs and triggers review churn | Spec defects return to Plan (`pdd-plan` / a new readiness epoch); never weaken an approved spec or contract merely to make a check or proof pass |

> **Important:** A raw proof checker exiting `0` without `pdd-prove`'s mutation check, same-round cross-family adversary sign-off, and current `trust` receipt (`pdd-kit tool <backend> trust`, when trusted code exists) is treated as intermediate build/test evidence only—never as a substitute for `verifier`.

---

## Anti-whack-a-mole convergence rules

These three disciplines apply in pilotfish whether or not `pdd-kit` is installed, targeting the main causes of multi-round review whack-a-mole (underspecified contracts, duplicated rules drifting across files, and narrow point-fixes creating new findings).

| Discipline | Where enforced | Concrete requirement |
|---|---|---|
| Front-loaded spec completeness | Plan gate & `plan-verifier` | For stateful, protocol, script, or migration units, Plans state invariants and frame conditions (what must remain unchanged), failure and interruption recovery, a single source of truth (no duplicated rules across files), and explicit trusted assumptions / out-of-scope boundaries |
| Positive + refuted regression tests | Post-verdict recovery | Every fixed blocking finding adds a regression test covering both the valid behavior and the rejected/broken path so later rounds cannot silently reintroduce it |
| Self-inflicted divergence circuit breaker | Recovery & external PR review | When a review or verification round is majority self-inflicted (findings introduced or left inconsistent by the prior round's fix) or repeats on the same duplicated rule/file pair, stop point-fixing immediately: run one whole-surface structural reconciliation pass to restore the single source of truth and add the missing regression test before the next push or reverify. Spec defects return to Plan rather than weakening approved specs |

---

## Platform mapping

| Platform | How PDD skills are discovered | How cross-family PDD adversaries run | Policy & parity files |
|---|---|---|---|
| Claude Code (template + Plugin) | Listed skills in session (`pdd-kit-manual`, `pdd-plan`, `pdd-prove`, `pdd-ship`, `specreview`) | Cross-model adversary sessions / tools per `pdd-kit` in a disposable worktree/copy of the complete current candidate (discarded unmerged after collecting the verdict; pause if unavailable), without overriding pilotfish named-role routing outside PDD | [claude-md.orchestration.md](../templates/claude-md.orchestration.md), [ambient.md](../plugin/policy/ambient.md), [enforcement.md](./enforcement.md) |
| Antigravity (`plugin-agy`) | Listed skills in session | Isolate every cross-family PDD adversary in a `branch` workspace carrying the complete current candidate including uncommitted/untracked PDD artifacts (`Workspace: branch` on `invoke_subagent` when a qualifying single-frontier model at `Medium`+ effort of the required family is listed, or `workspace: "branch"` via `pilotfish-swarm` otherwise), discarding the branch without merging after collecting the verdict (or pausing if complete isolated containment is unavailable), while keeping star topology, leaf boundaries, and frontier/effort floors | [AGENTS.md](../plugin-agy/rules/AGENTS.md), [SKILL.md](../plugin-agy/skills/pilotfish-swarm/SKILL.md), [agy-parity.md](./agy-parity.md) |
| pi (`plugin-pi`) | Listed skills in session | Per-call `model` selection within `modelScope` in a disposable copy of the complete current candidate (discarded unmerged after collecting the verdict; pause if unavailable), while keeping leaf and approval gates | [POLICY.md](../plugin-pi/rules/POLICY.md), [pi-parity.md](../plugin-pi/docs/pi-parity.md) |

---

## End-to-end installation requirements

The standalone convergence rules (stateful/protocol/script/migration Plan completeness, `plan-verifier` spec checks, valid + refuted regression tests, and the self-inflicted divergence reconciliation reset) work with **pilotfish alone** and need no external tools. Running the full `pilotfish` + `pdd-kit` proof pipeline requires four layers:

| Layer | What to install | Required? | Notes |
|---|---|---|---|
| 1. pilotfish | Claude Code Plugin or legacy global, `plugin-agy`, or `plugin-pi` (with `pi-subagents`) | Required | See [PLUGIN-INSTALL.md](../install/PLUGIN-INSTALL.md), [AGENT-INSTALL.md](../install/AGENT-INSTALL.md), [plugin-agy/README.md](../plugin-agy/README.md), [plugin-pi/README.md](../plugin-pi/README.md) |
| 2. `pdd-kit` CLI + skills | Node.js LTS (with built-in TypeScript support) + `npm`, plus [githubnext/pdd-kit](https://github.com/githubnext/pdd-kit) release (`pdd-kit` CLI and skills) | Optional (required for PDD) | Upstream installer downloads a prebuilt release for macOS, Linux, or Windows (`x64`/`arm64`) |
| 3. Language proof backend | By target language: **Lean** (`lean` + `lake`, default for new projects), **Rust** (Verus), **TypeScript** (LemmaScript), **C / C#** (Pulse), **Go** (Gobra), or **TLA+** (`tla2tools.jar` + Java) for cross-language protocols/state machines | Optional (required for machine-checked proofs) | Without a matching backend, `pdd-plan` can draft specs/plans (`plan only`), but `pdd-prove` cannot produce checker receipts |
| 4. Dual cross-family model access | Two model families other than Main's | Required for full `pdd-plan` Step 5 / `pdd-prove` Step 3 | Used for independent spec review and proof attack in the same round |

### Per-platform `pdd-kit` setup

Follow the upstream [Install PDD Kit](https://github.com/githubnext/pdd-kit/blob/main/docs/getting-started/installation.md) guide to inspect and verify the release before running it with your platform's flags:

| Platform | Upstream installer flags / skill placement | Cross-family adversary setup |
|---|---|---|
| Claude Code | Preview with `--dry-run --agents claude` and install with `--agents claude` per upstream docs | Configure cross-model review per `pdd-kit` docs in a disposable worktree/copy of the current candidate |
| pi (`plugin-pi`) | Preview with `--dry-run --agents pi` and install with `--agents pi` per upstream docs | Allow two non-Main model families in `subagents.modelScope`, running adversaries against a disposable copy of the current candidate |
| Antigravity (`plugin-agy`) | `agy` is not yet in `pdd-kit`'s `--agents` list: preview with `--dry-run --minimal` and install the CLI with `--minimal`, then place `pdd-kit`'s skills (`pdd-kit-manual`, `pdd-plan`, `pdd-prove`, `pdd-ship`, `specreview`, and needed backend skills) in `.agents/skills/` (per-repo) or `~/.gemini/config/skills/` (global) | Use `invoke_subagent` (`Workspace: branch`) when a qualifying single-frontier model (`Medium`+ effort) of the required family is listed, or `pilotfish-swarm` (`workspace: "branch"`) otherwise, confirming uncommitted/untracked artifacts are included and discarding the branch unmerged |

> **Trust boundary:** `pdd-kit` is an external research prototype from Microsoft Research and GitHub Next. Follow upstream's verification instructions and inspect any downloaded release or script before executing it; pilotfish agents never download or install `pdd-kit` or proof backends on their own.

---

## Verification and claim boundary

| Claim | Status | Evidence |
|---|---|---|
| Policy contract, density budget, enforcement keys, Plugin 9,000-char SessionStart cap, and rule-key / quoted-phrase parity tables across the three platforms (shape and string checks only, not behavioral equivalence) | Verified offline | `python3 -m unittest discover -s tests -v`, `python3 tools/render_plugin_spike.py --check`, `agy plugin validate plugin-agy --strict` |
| Focused live observations (disposable repos, 2026-12-21) | Observed (not a full Gate) | Claude Code `2.1.335` Plugin (`claude-opus-5-5`, USD 2.08 across 5 runs incl. one weekly-limit stop): (1) no-`pdd-kit` migration stayed read-only on Turn 1, did not search/install `pdd-kit`, drafted invariants/frame, atomic-write crash recovery, single source of truth, and assumptions, and dispatched `pilotfish:plan-verifier` (`effort: medium`); (2) with verbatim `githubnext/pdd-kit` skills in `.claude/skills/`, Turn 1 stayed read-only, called `Skill("pdd-plan")`, refused to install missing `pdd-kit` CLI, and stopped before writes, while Turn 2 (`plan only`) wrote only `plans/` and `research/` with zero edits to `lease.mjs`/`lease.test.mjs`; (3) `pilotfish:plan-verifier` (`effort: medium`) returned `REVISE` with 6 blockers catching duplicated rules, missing atomic-write/data rollback, missing invariants/frame, and validation contradictions. Antigravity `agy 1.6.1` (`.agents/plugins/pilotfish`, `gemini-4-neon-high`): (4a) `pilotfish-plan-verifier` (`Gemini Neon (High)`) returned `REVISE` with 7 blockers catching all four implanted migration spec gaps; (4b/4c) with verbatim `pdd-kit` skills in `.agents/skills/`, Turn 1 stayed read-only and refused to install missing tools or fake receipts (with the follow-up turn of that `4b` session explicitly naming `pilotfish-swarm` for cross-family PDD spec review), and an authorized `plan only` run in `/tmp` wrote only `plans/` and `research/` with zero production edits |
| Full paid behavioral Gate, `plugin-pi` live run, and end-to-end `pdd-prove` with live dual cross-family adversaries | Not run | Recorded as `delta-ungated` in [results.json](../benchmarks/baton-compatibility/results.json); live `plugin-pi` runs, live `pdd-kit` CLI/prover execution, and live cross-family adversary sign-off have not been measured |
