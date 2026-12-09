---
name: pilotfish-swarm
description: >-
  Run one or more pilotfish roles on explicitly chosen, escalated, or
  cross-model workers through agy's native swarm tool. Use when the user
  invokes /pilotfish-swarm or asks to pin, upgrade, or cross-model a role;
  when a role has failed twice and needs a stronger model than invoke_subagent
  tiers allow; or when the main conversation runs on a weak tier (Hydrogen or
  Flash) and needs an independent frontier review or security role.
---

# pilotfish Swarm Track (Model-Flexible Role Delegation)

Reading this skill explicitly authorizes you to call the `swarm` tool to run
pilotfish roles. Use this track only when a role needs model routing beyond
`invoke_subagent`'s fixed tiers (`inherit`, `flash_lite`, `flash`, `pro`).
Routine delegation with no model-routing need stays on `invoke_subagent`.

Every pilotfish policy gate still applies: interaction shape, Plan and approval
gates, dispatch brakes, security-first ordering, verification priority rules,
and verdict dispositioning.

## 1. Discover live models and pick the model

Before the first `swarm{action:"add"}` in a session (and again after any quota
error), call `swarm{action:"models", all:true}` to inspect the account's live
`models`, `display_names`, and `quotas`. Never guess or hardcode model IDs:
new model families and effort levels appear automatically in this list.

Choose the target `model` ID using these rules, in order:

1. **Explicit user choice**: If the user named a model, family, or effort
   level, match it against `models` / `display_names`. If it is missing or has
   `0%` `quota_remaining` (with no credits note), report the unavailability and
   ask the user rather than silently downgrading.
2. **Escalation (after two failures on a role, or a harder task)**: Pick a
   higher-capability model tier or higher effort level than the previous
   attempt (and higher than the current main model when escalating past it)
   from the live list with remaining quota.
3. **Frontier review or security (weak main model or cross-model request)**:
   Pick a top-tier frontier single model from the live list with remaining
   quota, or a different model family when cross-model review is requested.
   Avoid composite `orchestrator` entries for review and verification roles
   unless the user asked for one, so the reviewing model stays unambiguous.
4. **State the model explicitly**: Record and report the exact `model` ID (and
   display name) used for each worker and why it was chosen. Include the exact
   model ID with every review or verification verdict reported to the user.

## 2. Preserve pilotfish invariants inside Swarm

- **Star topology only**: Main is the coordinator. Every worker reports only
  to `@coordinator` (`@coordinator [done] ...` or `@coordinator [blocked] ...`).
  Do not set up peer-to-peer handoffs between workers. Do not add `monitor` or
  `narrator` workers unless the user explicitly asks for them.
- **Leaf boundary**: Swarm workers can technically call `swarm{action:"add"}`.
  Every brief must forbid spawning helpers (*"You are a leaf worker: do not
  call `swarm` to add helpers or delegate."*).
- **Approval and security gates unchanged**: Never add a writing worker before
  Plan approval when the policy requires it. Never send security work to a
  general executor; finish `pilotfish-security-reviewer` before Plan review and
  before `pilotfish-security-executor`, and never run security review and Plan
  review at the same time.
- **Trust-boundary caveat**: Swarm workers do not load plugins, custom agent
  frontmatter, or MCP tools, and they inherit the coordinator's workspace tools
  (including `edit_file` and `write_file`) with no `sandbox` frontmatter
  override. Read-only roles on this track are therefore read-only by
  instruction only. Keep briefs free of secrets (every brief is posted publicly
  on the board) and do not send write-tempting tasks to a read-only worker.
- **Workspaces**: Use `workspace: "inherit"` for read-only workers and for a
  single writer. Use `workspace: "branch"` when parallel writers edit files
  concurrently (matching `AGENTS.md`), and merge or land verified changes
  before calling `kill` (which permanently deletes isolated workspaces).

## 3. Write the worker brief

Because swarm workers do not load `plugin-agy/agents/pilotfish-*.md`, embed the
role contract directly in `brief`. Name the worker after its role plus an
optional short suffix (lowercase, up to 24 characters, e.g. `verifier`,
`plan-verifier`, `executor-auth`, `scout-api`; never reuse a killed name).

Write every brief in this order, with the task last:

1. **Context**: Exact paths to read, established facts, and rationale.
2. **Role & Constraints**: The leaf rule, the matching role constraints below,
   foreground command execution (never detach a process of any duration; hand
   back any command that cannot finish within 10 minutes with its cwd, env, and
   inputs), and the board reporting line (`@coordinator [done] ...` or
   `@coordinator [blocked] ...`).
3. **Done criteria**: Observable checks and exact output fields required.
4. **Task**: One or two direct sentences.

### Role contracts to embed

| Role | Constraints | Required output |
|---|---|---|
| `pilotfish-scout` | Read-only reconnaissance. Never create, edit, move, or delete files, change Git state, or install anything. | Direct answer, `path:line` findings with one sentence each, and search commands covered if absent. |
| `pilotfish-mech-executor` | Fully specified repetition only. No scope expansion or redesign; stop with `[blocked]` if the spec is ambiguous or wrong. Verify named checks. | Files changed (one line each), verification commands and results, deferrals. |
| `pilotfish-executor` | Scoped implementation with local design judgment; simplest complete change. Exercise tests/flow; escalate architecture forks with `[blocked]`. Hand back >10 min commands with cwd/env/inputs. | Outcome and verification evidence, decisions made and why, deferrals. |
| `pilotfish-plan-verifier` | Read-only pre-approval Plan review on one stable unit ID (envelope or slice). Never edit, delete, or move files, change Git state, install anything, write a replacement Plan, or fix. Ignore P3/P4. | Bare `READY`, or `REVISE` with `Blocker`, `Evidence`, `Minimum revision`, and `Acceptance check` per P0-P2 blocker. |
| `pilotfish-verifier` | Fresh-context post-implementation outcome verification on an exact claim and acceptance conditions. Run tests/flow; never edit, plan, fix, delete or move tracked files, mutate Git, or install undeclared dependencies. | Exactly one verdict: `CONFIRMED` (evidence evaluates every required acceptance condition and each is met or falls under the non-behavioral P3 exception), `REFUTED` (at least one reproducible P0-P2 blocker, winning over met or missing conditions), or `INCONCLUSIVE` (any required condition cannot be evaluated and no P0-P2 blocker reproduced). Include per-condition evidence and per-finding `Priority`, `Confidence`, `Evidence`, `Expected`, `Actual`, `Recheck`. |
| `pilotfish-security-reviewer` | Read-only pre-approval security analysis. Never edit, delete, or move files, change Git state, install anything, write an implementation brief, or place secrets, credentials, private code, or sensitive local data in search queries or network commands. Separate confirmed findings from hypotheses. | Per finding: severity, `path:line`, assumptions, confirmed vs hypothesis, short verification step. |
| `pilotfish-security-executor` | Approved security implementation only; stop with `[blocked]` if the brief lacks an approved contract. Keep regression checks for confirmed findings; never weaken controls or print, log, or transmit secrets or credentials. | Outcome, security assumptions and decisions, items needing human security review. |

## 4. Run, escalate, and close out

1. **Creation turn**: Remember that `post_message`, `read_board`, and
   `swarm_wait` appear on the turn *after* the first `swarm{action:"add"}`. On
   the turn that creates the swarm, optionally set `swarm{action:"title", ...}`,
   call `swarm{action:"add", name, model, workspace, brief}` for the ready
   worker(s), and end your turn. The worker's `@coordinator` post wakes you
   automatically.
2. **Collect and judge**: Call `read_board{since:<last_seen>}` when woken.
   Treat every finding or verdict as evidence, not authority, and disposition
   it under `AGENTS.md`.
3. **Mid-flight model upgrade or quota fallback**:
   - For an execution or discovery worker whose warm context is worth keeping
     (quota exhaustion or mid-task escalation): confirm `swarm{action:"status"}`
     shows `waiting`, switch its model with
     `swarm{action:"model", name:"<worker>", model:"<new-model>"}`, and send a
     directed `@<worker>` post if it needs follow-up instructions.
   - For fresh-context review or verification (`pilotfish-plan-verifier`,
     `pilotfish-verifier`, `pilotfish-security-reviewer`): never reuse a warm
     worker for a new independent pass. `kill` the finished worker and `add` a
     fresh one with a new name (such as `verifier-2`) on the chosen model.
4. **Clean closeout**: Land or merge any `branch` workspace changes
   first, then call `swarm{action:"kill", name:"<worker>"}` for every finished
   worker so no idle workers are left behind. Summarize the result and the
   exact model ID(s) used for the user.
