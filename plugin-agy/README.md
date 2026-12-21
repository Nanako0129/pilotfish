# pilotfish for the Antigravity CLI (preview)

This directory is a port of pilotfish to `agy`, the Antigravity CLI. It gives the main agent the pilotfish orchestration policy and seven leaf subagents, with prompts written for Gemini 4.

It is a preview. It was first built and observed on agy 1.5.15 on macOS with a consumer plan on 2026-11-23, extended with `pilotfish-swarm` on agy 1.5.27 (2026-12-09), and updated for per-call `invoke_subagent` `Model` (model + effort) routing on agy 1.6.1 (2026-12-20). It is versioned separately from the Claude Code plugin (`plugin.json` says `0.3.0`) and is not on a marketplace.

The policy is a hand rewrite of the Claude Code policy. [`docs/agy-parity.md`](../docs/agy-parity.md) maps every rule of the original to the clause that carries it here and lists what was not ported.

## What it installs

| Component | File | What it does |
|---|---|---|
| Policy | `rules/AGENTS.md` | Always-on rules for the main agent: shape the work, ask for approval on risky work, delegate with brakes, verify. |
| Seven roles | `agents/pilotfish-*.md` | Default leaf subagents the main agent launches with `invoke_subagent`. |
| Swarm skill | `skills/pilotfish-swarm/SKILL.md` | Opt-in `/pilotfish-swarm` track for cross-family/partner models outside `invoke_subagent`'s `Model` options, live quota checks, mid-flight `swarm{action:"model"}` upgrades, or older agy versions with fixed tiers only. |
| Model-floor hook | `hooks.json`, `hooks/model-floor.sh` | Warns at session start when a session runs on a fast/weak (`hydrogen`, `helium`, `flash`, `lite`), composite (`orchestrator`), or low-effort (`-low` / `(Low)`) tier; tells cheap subagents to ignore it and review/security subagents to report it in their reply. |

| Role | Per-call `Model` routing (frontmatter omits `model:`) | Tools | Use |
|---|---|---|---|
| `pilotfish-scout` | Newest/strongest fast single model (preferring Helium over Hydrogen); effort `Low`–`High` by task | read, sandboxed shell | Bounded read-only lookup |
| `pilotfish-mech-executor` | Newest/strongest fast single model (preferring Helium over Hydrogen); effort `Low`–`High` by task | read, edit, write, shell | Fully specified repetition |
| `pilotfish-executor` | Newest/strongest fast single model (preferring Helium over Hydrogen); effort `Medium`–`High` by task | read, edit, write, shell | Implementation that needs judgment |
| `pilotfish-plan-verifier` | Single frontier model, floor ≥ `Medium` (never `Orchestrator` or `Low`) | read, sandboxed shell | Plan review before approval |
| `pilotfish-verifier` | Single frontier model, floor ≥ `Medium` (never `Orchestrator` or `Low`) | read, sandboxed shell | Outcome review after implementation |
| `pilotfish-security-reviewer` | Single frontier model, floor ≥ `High` (never `Orchestrator` or `Low`) | read, sandboxed shell, web search | Security analysis before approval |
| `pilotfish-security-executor` | Single frontier model, floor ≥ `Medium` (never `Orchestrator` or `Low`) | read, edit, write, shell | Approved security implementation |

On agy 1.6.1, `invoke_subagent`'s live `Model` enum exposes concrete single-model + effort options (for example, `Gemini Neon (High)` or `Gemini Helium (Low)`) alongside the legacy tiers (`inherit`, `flash_lite`, `flash`, `pro`), while agent frontmatter still accepts only those four legacy tiers — and any explicit frontmatter `model:` key (including `model: flash` and `model: inherit`) overrides the `Model` argument passed to `invoke_subagent`. All seven role files therefore omit `model:` in frontmatter so per-call `Model` selection works (and omitting `Model` falls back to inheriting the main agent's model). When a delegation needs a cross-family/partner model not listed in `invoke_subagent`'s `Model` enum (such as Claude Opus/Sonnet), live quota discovery (`swarm{action:"models", all:true}`), mid-flight model switching (`swarm{action:"model"}`), or runs on an older agy version without concrete `Model` options, use the `pilotfish-swarm` skill (`/pilotfish-swarm`).

## Install

Requires `agy` and a checkout of this repository. No build step.

For every workspace:

```bash
git clone https://github.com/Nanako0129/pilotfish.git
agy plugin install "$PWD/pilotfish/plugin-agy"
```

For one repository only, copy the directory into that repository:

```bash
mkdir -p .agents/plugins
cp -R /path/to/pilotfish/plugin-agy .agents/plugins/pilotfish
```

Check and remove:

```bash
agy plugin list
agy plugin uninstall pilotfish
```

Start a new session after installing. The hook is a POSIX `sh` script and needs no runtime.

## What was observed

- On agy 1.5.15 (`0.1.0`/`0.1.1`), all seven roles started on their frontmatter tiers, `agy plugin install` reported 7 agents, 1 rule and 1 hook, and `agy plugin validate --strict` passed.
- The hook's warning reached a main agent on `gemini-4-hydrogen-medium` and was absent on `gemini-4-neon-high`.
- With the 0.1.1 policy, headless on `gemini-4-neon-high` (2026-11-24). Asked for a schema migration, in two runs the main agent edited nothing and drafted a Plan that opened with intent, outcome and non-goals; one of the two also sent the envelope to `pilotfish-plan-verifier`, and the other stopped to ask clarifying questions first. Asked for the same `var` to `const` change in eight files, in two runs it launched one `pilotfish-mech-executor` without asking for approval and all eight files changed. The first run of each task was on an earlier revision of the 0.1.1 text.
- Delegation behavior with and without the plugin on two tasks, measured on the 0.1.0 policy: [`benchmarks/agy-preview`](../benchmarks/agy-preview/README.md).
- On agy 1.5.27 (2026-12-09), `agy plugin validate plugin-agy --strict` passed with 7 agents, 1 rule, 1 hook and 1 skill (`pilotfish-swarm`). In three headless (`agy -p`) runs in fresh workspaces: (1) on `gemini-4-hydrogen-low`, the updated `model-floor.sh` warning fired and the main agent loaded `pilotfish-swarm`, called `swarm{action:"models", all:true}`, ran two fresh `pilotfish-plan-verifier` workers (`plan-verifier` and `plan-verifier-2`, each confirmed on `claude-opus-5-5-high` in its transcript), killed both workers, edited no files and reported the exact model ID; (2) on `gemini-4-hydrogen-low` asked to run `pilotfish-scout` on `gemini-4-carbon-low`, it called `swarm{action:"models", all:true}`, ran `scout-app` on `gemini-4-carbon-low` (confirmed in its transcript), killed the worker and returned exact `file:line` citations with the model ID; (3) on `gemini-4-neon-high` asked a one-file read question, it answered directly with zero `swarm` and zero `invoke_subagent` calls.
- On agy 1.6.1 (2026-12-20, `0.3.0`), `agy plugin validate plugin-agy --strict` passed with 7 agents, 1 rule, 1 hook and 1 skill (`pilotfish-swarm`). Frontmatter probes confirmed that omitting `model:` lets `invoke_subagent`'s `Model` argument take effect (and falls back to inheriting Main when omitted), whereas setting `model: flash` or `model: inherit` silently overrode `Model`, `effort:` was ignored, and concrete model strings/IDs failed `agy plugin validate --strict`. In three headless (`agy -p`) runs in a fresh workspace with the `0.3.0` plugin (run before the Helium-over-Hydrogen tie-breaker was added to the cheap-role clause): (1) on `gemini-4-neon-high` asked to delegate a 3-file lookup to `pilotfish-scout`, Main passed `Model: "Gemini Helium (Low)"` and the child transcript confirmed `gemini-helium-low` (`model-floor.sh` fired in the child and was ignored); (2) on `gemini-4-hydrogen-low` asked to review a schema migration plan with `pilotfish-plan-verifier`, the updated `model-floor.sh` fired on Main, Main used `invoke_subagent` (not `swarm`) with `Model: "Gemini Neon (Medium)"`, and the child transcript confirmed `gemini-4-neon-medium` with no floor warning; (3) on `gemini-4-neon-high` asked for a quick `pilotfish-security-reviewer` check on a 7-line auth file, Main held the `High` floor (`Model: "Gemini Neon (High)"`) and the child transcript confirmed `gemini-4-neon-high`.
- On agy 1.6.1 (2026-12-21, repo-level `.agents/plugins/pilotfish` on `gemini-4-neon-high`), focused headless observations exercised the PDD compatibility and spec-completeness additions: (1) reviewing an intentionally underspecified schema-migration `PLAN.md`, Main stayed read-only and dispatched `pilotfish-plan-verifier` (`Gemini Neon (High)`), which returned `REVISE` with 7 blockers catching all four implanted gaps (missing crash/interruption recovery, missing invariants/frame conditions, duplicated `ALLOWED_STATES` rule lacking a single source of truth, and missing trusted assumptions); (2) in a workspace carrying verbatim `pdd-kit` skills under `.agents/skills/`, an imperative "formally verify and implement" prompt stayed strictly read-only on Turn 1 and refused to install missing `pdd-kit` CLI/prover tools or fake receipts, and a follow-up turn in that session explicitly named `pilotfish-swarm` for cross-family PDD spec review; (3) a separate `plan only` run in a `/tmp` copy wrote only `plans/` and `research/` (`Status: draft`) with zero edits to production code or tests and stopped at the remaining pre-implementation gates.

## Known limits

- **Read-only roles are read-only by instruction.** On `invoke_subagent`, agy gave a role with only `read_file` no way to list or search, so the discovery and review roles have a shell under `commandExecutionPolicy: sandbox` (blocked writes outside the workspace, allowed them inside it, did not block network access). On the `pilotfish-swarm` track, swarm workers inherit the coordinator's workspace tools (including `edit_file` and `write_file`) with no `sandbox` frontmatter override, and per agy's swarm worker contract they do not load plugins or MCP servers (no plugin `SessionStart` hook step appeared on observed swarm workers, though no worker was probed on a Hydrogen/Flash tier or against MCP tools directly); both read-only and leaf constraints rely on the brief text, and every brief is posted publicly on the swarm board.
- **MCP tools reach every `invoke_subagent` subagent.** agy grants `call_mcp_tool` to a subagent whatever its `tools` list says.
- **The policy and the hook reach every `invoke_subagent` subagent.** agy injects plugin rules into `invoke_subagent` subagents and fires `SessionStart` for each of them. The policy opens by telling a subagent to ignore it; `model-floor.sh` tells the three cheap roles to ignore its warning and tells the four review/security roles to report the below-floor model at the top of their reply.
- **The model floor is a warning, not a gate.** The hook matches a denylist (`hydrogen`, `helium`, `flash`, `lite`, `orchestrator`, `-low`, `(Low)`). Any other name, and `auto`, passes without a check; on agy 1.6.1, `--model gemini-pro-orchestrator-neon` reported its planner `gemini-4-neon-high` in `SessionStart`'s `modelName`, so composite orchestrator sessions whose `modelName` resolves to their planner bypass the hook.
- **No enforcement hooks.** Nothing blocks a tool call; per-call `Model` routing, tier separation for cheap roles, and review/security floors are enforced by policy text rather than frontmatter or tool hooks. If Main omits `Model` on a cheap role, it inherits Main's model.
- **Frontmatter `model:` vs `invoke_subagent` `Model`:** On agy 1.6.1, custom agent frontmatter rejects concrete model strings/IDs, ignores `effort:`, and overrides `invoke_subagent`'s `Model` argument whenever `model:` is set (`flash` or `inherit`). Omitting `model:` is therefore required for per-call `Model` selection. On older agy versions (1.5.x) that lack concrete `Model` options, cheap roles rely on the policy passing `Model: "flash"` (or using `pilotfish-swarm`).
- **Not observed:** Linux, Windows, the Antigravity desktop app and IDE, an interactive session, mid-flight `swarm{action:"model"}` upgrades on a waiting worker, parallel `workspace: "branch"` swarm writers, `invoke_subagent` fallback behavior when a concrete `Model` has 0% quota, live `pdd-prove` runs with dual cross-family adversaries, and agy versions other than 1.5.15, 1.5.27, and 1.6.1.
