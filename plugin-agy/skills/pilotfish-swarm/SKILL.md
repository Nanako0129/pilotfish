---
name: pilotfish-swarm
description: >-
  Run one or more pilotfish roles through agy's native swarm tool when
  invoke_subagent's live Model options cannot satisfy the delegation. Use when
  the user invokes /pilotfish-swarm or asks for a cross-family / partner model
  not listed in invoke_subagent's Model options; when a role needs live quota
  inspection or mid-flight model switching on a waiting worker; or on older agy
  versions where invoke_subagent only accepts fixed tiers.
---

# pilotfish Swarm Track (Model-Flexible Role Delegation)

Reading this skill explicitly authorizes you to call the `swarm` tool to run
pilotfish roles. Use this track only when the user explicitly invokes
`/pilotfish-swarm` or when `invoke_subagent`'s live `Model` options cannot
satisfy the delegation:

- explicit `/pilotfish-swarm` invocation by the user,
- cross-family or partner models not listed in `invoke_subagent`'s `Model`
  options (for example, cross-model review or `pdd-kit` cross-family spec and
  proof adversaries),
- live quota inspection (`swarm{action:"models", all:true}`) or warm-worker
  mid-flight switching (`swarm{action:"model"}`), or
- older agy versions where `invoke_subagent` accepts only fixed tiers
  (`inherit`, `flash_lite`, `flash`, `pro`).

When `invoke_subagent` exposes concrete `Model` options, routine delegation,
per-call effort selection, same-family escalation, and launching a single
frontier review role from a weak main model stay on `invoke_subagent`, which
preserves harness-enforced `tools:` allowlists, `commandExecutionPolicy:
sandbox`, leaf boundaries, and private briefs (on older fixed-tier agy
versions, route effort selection and frontier upgrades from a weak main model
through this skill).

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
   ask the user rather than silently downgrading. For review and security roles
   (`pilotfish-plan-verifier`, `pilotfish-verifier`,
   `pilotfish-security-executor`, `pilotfish-security-reviewer`), the `AGENTS.md`
   single-frontier model and effort floors still apply (never fast tiers,
   composite `orchestrator`, or `(Low)` effort; `Medium`+ for
   `plan-verifier`/`verifier`/`security-executor`, `High`+ for
   `security-reviewer`): if the user names a below-floor model or effort, raise
   it or ask before dispatching rather than silently running below floor, and
   note any explicit user override alongside the verdict (a below-floor run
   never satisfies a mandatory review gate).
2. **Escalation (after two failures on a role, or a harder task)**: Pick a
   higher-capability model tier or higher effort level than the previous
   attempt (and higher than the current main model when escalating past it)
   from the live list with remaining quota.
3. **Frontier review or security (weak main model or cross-model request)**:
   Pick a top-tier frontier single model from the live list with remaining
   quota (or a different model family when cross-model review is requested) at
   or above the role's effort floor (`Medium`+ for `pilotfish-plan-verifier`,
   `pilotfish-verifier`, and `pilotfish-security-executor`; `High`+ for
   `pilotfish-security-reviewer`). Never pick fast tiers, `(Low)` effort, or
   composite `orchestrator` entries for review and security roles, so the
   reviewing model stays unambiguous (explicit user overrides are handled by
   rule 1 and still never satisfy a mandatory gate).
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
- **Workspaces**: Use `workspace: "inherit"` for read-only pilotfish roles and
  for a single writer. Use `workspace: "branch"` when parallel writers edit
  files concurrently (matching `AGENTS.md`), and merge or land verified changes
  before calling `kill` (which permanently deletes isolated workspaces). For
  cross-family `pdd-kit` spec and proof adversaries (which inherit write tools
  without a sandbox override on Swarm), always use `workspace: "branch"` so a
  pre-approval or read-only adversary cannot mutate Main's checkout, and `kill`
  it without merging once its verdict is collected; if `workspace: "branch"` is
  unavailable (for example, outside a Git repo), stop and ask the user rather
  than running an uncontained adversary in `workspace: "inherit"`.

## 3. Write the worker brief

Because swarm workers do not load `plugin-agy/agents/pilotfish-*.md`, **read
the matching role file under `../../agents/` (relative to this `SKILL.md`)
before calling `swarm{action:"add"}`** for any pilotfish role and embed its
`# Role`, `# Constraints`, and `# Output` sections verbatim into `brief` rather
than paraphrasing them (for `pdd-kit` cross-family adversaries, use the
`pdd-kit` adversary contract under **PDD cross-family adversaries** below
instead of borrowing an unrelated role file).
This keeps `agents/pilotfish-*.md` as the single source of truth for every
role's review criteria, redaction, evidence inspection, foreground/no-detach
rules, and output format.

Name the worker after its role plus an optional short suffix (lowercase, up to
24 characters, e.g. `verifier`, `plan-verifier`, `executor-auth`, `scout-api`;
never reuse a killed name).

Write every brief in this order, with the task last:

1. **Context**: Exact paths to read, established facts, and rationale.
2. **Role & Constraints**: Verbatim `# Role` and `# Constraints` from the
   matching role file below, plus the swarm-specific rules:
   - *"You are a leaf worker: do not call `swarm` to add helpers or delegate."*
   - *"Run commands in the foreground and wait for them; never detach a process
     of any duration (hand back any command exceeding 10 minutes with its cwd,
     env, and inputs)."*
   - *"Report only to `@coordinator` using `@coordinator [done] ...` or
     `@coordinator [blocked] ...`."*
   - For review and security roles (`pilotfish-plan-verifier`,
     `pilotfish-verifier`, `pilotfish-security-executor`,
     `pilotfish-security-reviewer`), also state the role's model/effort floor
     (`Medium`+ for `plan-verifier`/`verifier`/`security-executor`, `High`+ for
     `security-reviewer`) and add: *"Swarm workers do not load `model-floor.sh`;
     if you notice your run is below this floor, state so at the top of your
     reply."*
3. **Done criteria**: Observable checks plus the verbatim `# Output` section
   from the role file.
4. **Task**: One or two direct sentences.

### Role files (single source of truth)

| Role | Source file to embed verbatim | Swarm-track handling |
|---|---|---|
| `pilotfish-scout` | [`pilotfish-scout.md`](../../agents/pilotfish-scout.md) | Read-only by instruction only; `workspace: "inherit"`. |
| `pilotfish-mech-executor` | [`pilotfish-mech-executor.md`](../../agents/pilotfish-mech-executor.md) | `workspace: "inherit"` (single writer) or `"branch"` (parallel writers); eligible for in-place `swarm{action:"model"}`. |
| `pilotfish-executor` | [`pilotfish-executor.md`](../../agents/pilotfish-executor.md) | `workspace: "inherit"` (single writer) or `"branch"` (parallel writers); eligible for in-place `swarm{action:"model"}`. |
| `pilotfish-plan-verifier` | [`pilotfish-plan-verifier.md`](../../agents/pilotfish-plan-verifier.md) | Read-only by instruction only; `workspace: "inherit"`; fresh `kill` + `add` per pass (never reuse warm worker). |
| `pilotfish-verifier` | [`pilotfish-verifier.md`](../../agents/pilotfish-verifier.md) | Read-only by instruction only; `workspace: "inherit"`; fresh `kill` + `add` per pass (never reuse warm worker). |
| `pilotfish-security-reviewer` | [`pilotfish-security-reviewer.md`](../../agents/pilotfish-security-reviewer.md) | Read-only by instruction only; `workspace: "inherit"`; fresh `kill` + `add` per pass; keep secrets out of public briefs and network commands. |
| `pilotfish-security-executor` | [`pilotfish-security-executor.md`](../../agents/pilotfish-security-executor.md) | Approved contract required; `workspace: "inherit"` (single writer) or `"branch"` (parallel writers); eligible for in-place `swarm{action:"model"}`. |

### PDD cross-family adversaries (`pdd-plan` / `pdd-prove`)

When `pdd-kit` requires a cross-family spec or proof adversary whose model
family is not listed in `invoke_subagent`'s live `Model` options, dispatch it
through this skill using `pdd-kit`'s own adversary contract rather than
borrowing an unrelated `pilotfish-*` role file (never borrow
`pilotfish-verifier`'s `CONFIRMED`/`REFUTED`/`INCONCLUSIVE` output format):

- **Source of truth**: Embed the adversary's task, review criteria, and output
  contract from the active `pdd-kit` skill (`pdd-plan` Step 5 / `specreview`,
  or `pdd-prove` Step 3) in the brief.
- **Mandatory Swarm invariants**: Keep every brief rule above — leaf worker
  (never call `swarm`), star topology (`@coordinator` reporting only),
  foreground/no-detach commands, no secrets in public briefs, single-frontier
  model at `Medium`+ effort, and fresh `kill` + `add` per round.
- **Read-only containment**: Forbid file writes and state-mutating commands in
  the brief and run the adversary in `workspace: "branch"`, then discard the
  branch with `swarm{action:"kill"}` without merging. If `workspace: "branch"`
  is unavailable, pause and ask the user instead of falling back to
  `workspace: "inherit"`.

## 4. Run, escalate, and close out

1. **Creation turn**: Remember that `post_message`, `read_board`, and
   `swarm_wait` appear on the turn *after* the first `swarm{action:"add"}`. On
   the turn that creates the swarm, optionally set `swarm{action:"title", ...}`,
   call `swarm{action:"add", name, model, workspace, brief}` for the ready
   worker(s), and end your turn. The worker's `@coordinator` post wakes you
   automatically.
2. **Collect and judge**: Call `read_board{since:<last_seen>}` when woken.
   Before counting a review or security worker's output toward a policy gate,
   confirm the model it actually ran on — including after any
   `swarm{action:"model"}` switch — met the role's single-frontier and effort
   floor (swarm workers do not load `model-floor.sh`). A below-floor run never
   satisfies a mandatory gate (even when disclosed; always report the
   below-floor model with the output):
   - For read-only review/verification roles (`pilotfish-plan-verifier`,
     `pilotfish-verifier`, `pilotfish-security-reviewer`): `kill` the worker
     and run a fresh pass at or above the floor.
   - For a writing `pilotfish-security-executor`: if it ran in a `branch`
     workspace, save any unmerged changes to a durable location (for example as
     a patch or copy outside the worker workspace) before calling `kill` (which
     permanently deletes isolated workspaces); inspection alone does not
     preserve them. In either workspace (`branch` or `inherit`), do not treat
     below-floor changes as verified until re-run or verified at or above the
     floor.
   Treat every finding or verdict as evidence, not authority, and disposition
   it under `AGENTS.md`.
3. **Mid-flight model upgrade or quota fallback**:
   - For an execution or discovery worker whose warm context is worth keeping
     (quota exhaustion or mid-task escalation): confirm `swarm{action:"status"}`
     shows `waiting`, switch its model with
     `swarm{action:"model", name:"<worker>", model:"<new-model>"}`, and send a
     directed `@<worker>` post if it needs follow-up instructions. For
     `pilotfish-security-executor`, `<new-model>` must still meet its
     single-frontier `Medium`+ floor (never switch it to a fast tier,
     `orchestrator`, or `(Low)`).
   - For fresh-context review or verification (`pilotfish-plan-verifier`,
     `pilotfish-verifier`, `pilotfish-security-reviewer`): never reuse a warm
     worker for a new independent pass. `kill` the finished worker and `add` a
     fresh one with a new name (such as `verifier-2`) on the chosen model.
4. **Clean closeout**: For approved writer workers in `branch` workspaces, land
   or merge verified changes before calling
   `swarm{action:"kill", name:"<worker>"}`. For read-only PDD cross-family
   adversaries in `branch` workspaces, **never** merge or import any workspace
   changes — discard the branch directly via
   `swarm{action:"kill", name:"<worker>"}` once the verdict is collected. Call
   `kill` for every finished worker so no idle workers are left behind, then
   summarize the result and the exact model ID(s) used for the user.
