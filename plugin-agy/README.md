# pilotfish for the Antigravity CLI (preview)

This directory is a port of pilotfish to `agy`, the Antigravity CLI. It gives the main agent the pilotfish orchestration policy and seven leaf subagents, with prompts written for Gemini 4.

It is a preview. It was first built and observed on agy 1.5.15 on macOS with a consumer plan on 2026-11-23 (and the `pilotfish-swarm` skill was observed on agy 1.5.27 on 2026-12-09). It is versioned separately from the Claude Code plugin (`plugin.json` says `0.2.0`) and is not on a marketplace.

The policy is a hand rewrite of the Claude Code policy. [`docs/agy-parity.md`](../docs/agy-parity.md) maps every rule of the original to the clause that carries it here and lists what was not ported.

## What it installs

| Component | File | What it does |
|---|---|---|
| Policy | `rules/AGENTS.md` | Always-on rules for the main agent: shape the work, ask for approval on risky work, delegate with brakes, verify. |
| Seven roles | `agents/pilotfish-*.md` | Default leaf subagents the main agent launches with `invoke_subagent`. |
| Swarm skill | `skills/pilotfish-swarm/SKILL.md` | Opt-in `/pilotfish-swarm` track for pinning concrete models, escalating past fixed tiers, or running frontier reviews from a weak main model via `swarm`. |
| Model-floor hook | `hooks.json`, `hooks/model-floor.sh` | Warns at session start when the conversation runs on a Hydrogen or Flash tier, pointing to `pilotfish-swarm` or switching the main model. |

| Role | Model tier | Tools | Use |
|---|---|---|---|
| `pilotfish-scout` | `flash` | read, sandboxed shell | Bounded read-only lookup |
| `pilotfish-mech-executor` | `flash` | read, edit, write, shell | Fully specified repetition |
| `pilotfish-executor` | `flash` | read, edit, write, shell | Implementation that needs judgment |
| `pilotfish-plan-verifier` | `inherit` | read, sandboxed shell | Plan review before approval |
| `pilotfish-verifier` | `inherit` | read, sandboxed shell | Outcome review after implementation |
| `pilotfish-security-reviewer` | `inherit` | read, sandboxed shell, web search | Security analysis before approval |
| `pilotfish-security-executor` | `inherit` | read, edit, write, shell | Approved security implementation |

On agy 1.5.15, `flash` resolved to Gemini 4 Hydrogen (High) and `inherit` to the main agent's model. On the default `invoke_subagent` path, a subagent reaches a frontier model only through `inherit`, so run the main conversation on one (the 1.5.15 observations used `gemini-4-neon-high`). When a role needs a specific model ID, a higher model than `invoke_subagent`'s tiers allow, or cross-model review, use the `pilotfish-swarm` skill (`/pilotfish-swarm`): it calls `swarm{action:"models", all:true}` at runtime so new models and effort levels are discovered without hardcoding model IDs.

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

- All seven roles start, each on the tier in the table above.
- On agy 1.5.15 (`0.1.0`/`0.1.1`), `agy plugin install` reported 7 agents, 1 rule and 1 hook, and `agy plugin validate --strict` passed.
- The hook's warning reached a main agent on `gemini-4-hydrogen-medium` and was absent on `gemini-4-neon-high`.
- With the 0.1.1 policy, headless on `gemini-4-neon-high` (2026-11-24). Asked for a schema migration, in two runs the main agent edited nothing and drafted a Plan that opened with intent, outcome and non-goals; one of the two also sent the envelope to `pilotfish-plan-verifier`, and the other stopped to ask clarifying questions first. Asked for the same `var` to `const` change in eight files, in two runs it launched one `pilotfish-mech-executor` without asking for approval and all eight files changed. The first run of each task was on an earlier revision of the 0.1.1 text.
- Delegation behavior with and without the plugin on two tasks, measured on the 0.1.0 policy: [`benchmarks/agy-preview`](../benchmarks/agy-preview/README.md).
- On agy 1.5.27 (2026-12-09), `agy plugin validate plugin-agy --strict` passed with 7 agents, 1 rule, 1 hook and 1 skill (`pilotfish-swarm`). In three headless (`agy -p`) runs in fresh workspaces: (1) on `gemini-4-hydrogen-low`, the updated `model-floor.sh` warning fired and the main agent loaded `pilotfish-swarm`, called `swarm{action:"models", all:true}`, ran two fresh `pilotfish-plan-verifier` workers (`plan-verifier` and `plan-verifier-2`, each confirmed on `claude-opus-5-5-high` in its transcript), killed both workers, edited no files and reported the exact model ID; (2) on `gemini-4-hydrogen-low` asked to run `pilotfish-scout` on `gemini-4-carbon-low`, it called `swarm{action:"models", all:true}`, ran `scout-app` on `gemini-4-carbon-low` (confirmed in its transcript), killed the worker and returned exact `file:line` citations with the model ID; (3) on `gemini-4-neon-high` asked a one-file read question, it answered directly with zero `swarm` and zero `invoke_subagent` calls.

## Known limits

- **Read-only roles are read-only by instruction.** On `invoke_subagent`, agy gave a role with only `read_file` no way to list or search, so the discovery and review roles have a shell under `commandExecutionPolicy: sandbox` (blocked writes outside the workspace, allowed them inside it, did not block network access). On the `pilotfish-swarm` track, swarm workers inherit the coordinator's workspace tools (including `edit_file` and `write_file`) with no `sandbox` frontmatter override, and per agy's swarm worker contract they do not load plugins or MCP servers (no plugin `SessionStart` hook step appeared on observed swarm workers, though no worker was probed on a Hydrogen/Flash tier or against MCP tools directly); both read-only and leaf constraints rely on the brief text, and every brief is posted publicly on the swarm board.
- **MCP tools reach every `invoke_subagent` subagent.** agy grants `call_mcp_tool` to a subagent whatever its `tools` list says.
- **The policy and the hook reach every `invoke_subagent` subagent.** agy injects plugin rules into `invoke_subagent` subagents and fires `SessionStart` for each of them. The policy opens by telling a subagent to ignore it, and the hook's message does the same.
- **The model floor is a warning, not a gate.** The hook knows two weak tiers by name (`hydrogen`, `flash`). Any other model, and `auto`, passes without a check.
- **No enforcement hooks.** Nothing blocks a tool call; every rule except the tool lists and the sandbox is text.
- **Not observed:** Linux, Windows, the Antigravity desktop app and IDE, an interactive session, `flash_lite` in a role file, mid-flight `swarm{action:"model"}` upgrades on a waiting worker, parallel `workspace: "branch"` swarm writers, and agy versions other than 1.5.15 and 1.5.27.
