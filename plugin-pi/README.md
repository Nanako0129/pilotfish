# pilotfish for the pi coding agent (preview)

A port of pilotfish to [pi](https://github.com/earendil-works/pi) (`@earendil-works/pi-coding-agent`, written against 1.10.0). It gives the main session the pilotfish orchestration policy, and it registers the seven pilotfish roles as agents `pilotfish-<role>` into your installed [`pi-subagents`](https://www.npmjs.com/package/pi-subagents) (written against 0.90.0). The main session delegates with pi-subagents' own `subagent` tool. pilotfish ships no dispatcher, pins no model and imports nothing from pi-subagents: it talks to it through pi-subagents' process-local registration event `pi-subagents:runtime-agent-register:v1`.

It is a preview. The repository's [`tests/test_pi_plugin.py`](../tests/test_pi_plugin.py) (one level above this folder) covers the role table, the definitions and the docs; [`docs/live-check.md`](docs/live-check.md) (in this folder) lists the live checks and what has been run.

The policy is a hand rewrite of the Claude Code policy. [`docs/pi-parity.md`](docs/pi-parity.md) maps every rule of the original to the clause that carries it and lists what was not ported.

## Quick start

Five steps; the sections after this one are the reference for each.

1. **Install pi-subagents and this package**, then start a new session:

   ```bash
   pi install npm:pi-subagents
   git clone https://github.com/Nanako0129/pilotfish.git
   pi install "$PWD/pilotfish/plugin-pi"
   ```

   pi loads a local package from that path without copying it: clone into a folder you keep (not `/tmp`), and `git pull` there to update.

2. **Let the four `bash` roles register.** Create `~/.pi/agent/pilotfish.json` with the absolute paths of the safety extensions those roles should load, or `[]` for none. Until this key exists, `verifier`, `mech-executor`, `executor` and `security-executor` are held by placeholders and are not available (unless a placeholder itself cannot register; pilotfish then says the name is not held, see [What is enforced](#what-is-enforced-and-what-is-not)) (see [`childExtensions`](#childextensions-are-trusted-code)):

   ```json
   { "childExtensions": ["/Users/me/.pi/agent/extensions/hard-rules.ts"] }
   ```

3. **Pick models** (optional; without this every role runs on `subagents.defaultModel` if you set one, else on your main session's model). Either one model per role in `settings.json` ([Models and effort](#models-and-effort-your-settings)) or a fallback chain per role in `pilotfish.json` ([Model chains](#model-chains-fallback-arrays)). Use one or the other for a given role.

4. **Restrict providers** with `subagents.modelScope` in `~/.pi/agent/settings.json` ([Provider scope](#provider-scope-you-must-configure-modelscope)). pilotfish has no provider guard of its own; without this block nothing stops a role from running on a provider an extension changed. `pi --list-models` does not mark which providers an extension registers: see [Which providers are safe](#which-providers-are-safe).

5. **Check it works.** Start a new session (or `/reload`) and read the `pilotfish:` lines at start-up: no line means every role registered. Then ask the main session to run `subagent({action: "list"})`: you should see seven `pilotfish-*` runtime agents with their normal descriptions. A description that starts `pilotfish-<role> is not available this session` is a placeholder; the table below says why.

### When a role is missing

| Start-up message (`pilotfish: ...`) | Cause | Fix |
|---|---|---|
| `pi-subagents did not answer the registration event` | pi-subagents not installed or not loaded | `pi install npm:pi-subagents`, new session |
| `pilotfish-mech-executor, ... not registered: they run bash` | `childExtensions` unset | Step 2 |
| `childExtensions entries must be absolute paths ...` or `childExtensions must not point inside a pilotfish-pi package`, then `the bash roles are not registered until it is fixed` | A relative path, `builtin:*`, or a path inside a pilotfish-pi package | Use absolute paths to your own extensions |
| `"childExtensions" must be an array ...; treating childExtensions as unset` | `childExtensions` is not an array of strings | Fix the value |
| `cannot parse .../pilotfish.json`, `must be a JSON object`, a read error such as `EACCES` or `EISDIR`, or `"models" must be an object ...; no role registered` | The file is unreadable, or it or its `models` key is malformed | Fix the JSON; every role is a placeholder until then, unless a placeholder cannot register |
| `pilotfish-<role> not registered: its "models" chain is invalid (...)` | Empty array, an entry without `provider/`, a model listed twice | Fix that chain |
| `pilotfish-<role> not registered: no usable model in its chain (...)` | Every entry is unknown, not logged in, virtual, or on an extension-changed provider (reasons listed) | `pi --list-models`, log in, or change the chain |
| `pilotfish-<role>: skipped ...; using ...` | Some entries were skipped and the role is registered with the named model, unless a later line says otherwise for it (`the bash roles are not registered`, `no roles registered`, `registering ... failed`), in which case it is a placeholder | Nothing, or tidy the chain |
| `... overridden by settings` / `model removed by settings ...` / `effort set by settings`, each `..., over the head of its "models" chain` | `agentOverrides`, or `agentOverridesByProvider` for the main session's current provider, sets a model (`false` removes it) or a thinking level for a chained role | Keep one of the two |
| `no roles registered: pilotfish: agents/pilotfish-<role>.md needs frontmatter ...` or a read error on a role file | The package's role prompts are missing or broken (every role is a placeholder) | Reinstall or `git pull` the package |
| `pilotfish.json "models" has unknown keys, ignored: ...` | A key under `models` that is not one of the seven role names | Fix the name (`pilotfish-<role>`) |
| `registering pilotfish-<role> failed: ...` | pi-subagents refused the definition (another runtime agent holds the name, or its cap) | Read the reason; the policy says if the name is left free |
| `a provider named like pilotfish-withheld/none exists` | A provider or model id matches the placeholder model | Rename that provider or model |

`subagent` launches and `list` (step 5) all failing with `Runtime agent 'pilotfish-<role>' collides with configured agent ...` means an agent file with that name is in your or the project's agent folder: remove or rename it.

## What it installs

| Component | File | What it does |
|---|---|---|
| Extension | `extensions/pilotfish.ts` | Adds the policy to the main session's system prompt as the section `pilotfish_policy` (`before_agent_start`), with the providers extensions registered in this session as "never use for pilotfish roles". At `session_start` it registers the roles; at `session_shutdown` it removes them. It does nothing in a pi-subagents child (`PI_SUBAGENT_CHILD` set). |
| Roles | `extensions/roles.ts` | Pure module: the role/tool table, `checkExtension`, and the builder of the seven registration definitions. |
| Policy | `rules/POLICY.md` | The orchestration rules for the main session. |
| Role prompts | `agents/pilotfish-<role>.md` | The prompt body of each role; frontmatter is only `name` and `description`. These files are not discovered by pi-subagents: the extension reads them and registers the definition. |

| Role | Tools | Use |
|---|---|---|
| `scout` | read, grep, find, ls | Bounded read-only lookup |
| `plan-verifier` | read, grep, find, ls | Plan review before approval |
| `security-reviewer` | read, grep, find, ls | Security analysis before approval |
| `verifier` | read, grep, find, ls, bash | Outcome review after implementation |
| `mech-executor` | read, grep, find, ls, bash, edit, write | Fully specified repetition |
| `executor` | read, grep, find, ls, bash, edit, write | Implementation that needs judgment |
| `security-executor` | read, grep, find, ls, bash, edit, write | Approved security implementation |

Every definition has `tools` from this table (never `subagent`, `codemode` or `tool_search`, which reach MCP tools or nest), `extensions: []`, no nesting, `defaultContext: "fresh"`, and no `model` or `thinking` unless you give the role a model chain (below).

> [!NOTE]
> pi-subagents prints `extensions: [] override for agent 'pilotfish-…' disables ALL ambient extensions` on stderr for every pilotfish launch. That is intended: roles load no ambient extension, only the gates you list in `childExtensions`.

## Install

Requires pi 1.10.0 or later and **pi-subagents** installed (`pi install npm:pi-subagents`); without it no role is registered, and the extension says so at session start. No build step, no `npm install`: the package declares only a `peerDependencies` entry, which pi provides.

```bash
git clone https://github.com/Nanako0129/pilotfish.git
pi install "$PWD/pilotfish/plugin-pi"        # every session
pi -e "$PWD/pilotfish/plugin-pi"             # one run only
```

Check and remove: `pi list`, `pi remove "$PWD/pilotfish/plugin-pi"`. Then follow [Quick start](#quick-start) steps 2 to 5 before relying on the roles.

## Models and effort: your settings

pilotfish names no model. There are two ways to give a role its model; **use one per role**, because an `agentOverrides` (or `agentOverridesByProvider`) model replaces the head of a `pilotfish.json` chain (see Settings win below):

| Way | Where | Gives you |
|---|---|---|
| One model per role | `subagents.agentOverrides` in `settings.json` (this section) | A fixed model and effort |
| A fallback chain per role | `models` in `pilotfish.json` ([Model chains](#model-chains-fallback-arrays)) | A model picked at start-up from a list, and a next entry after a provider failure |

The policy means the four review and security roles (`plan-verifier`, `verifier`, `security-reviewer`, `security-executor`) for a strong model, has the main session say so whenever a review ran on a model not stronger than the executor's, and sets effort floors: `verifier` and `plan-verifier` at least `medium`, `security-reviewer` at least `high`. A common split, a suggestion only: a cheap model for `scout` and `mech-executor`, a capable one for `executor`, the strongest for the four review and security roles. Nothing enforces any of this.

Each role gets its model and thinking level from these sources, strongest first:

1. `model: "provider/id[:level]"` on one `subagent` call (the `:level` suffix is the effort: `off`, `minimal`, `low`, `medium`, `high`, `xhigh`, `max`). The main session may pick any model and effort for a call.
2. `subagents.agentOverridesByProvider`, the provider-scoped form of the next entry.
3. `subagents.agentOverrides.pilotfish-<role>.model` and `.thinking`.
4. The head of the role's model chain in `pilotfish.json` (next section).
5. `subagents.defaultModel` and `defaultThinking`.
6. The parent session's model.

For a role registered by an extension, `settings.json` can change only `model`, `defaultProvider`, `fast` and `thinking`; `tools`, `extensions` and nesting stay as pilotfish defines them. Put this in `~/.pi/agent/settings.json` (user) or `.pi/settings.json` (project; a trusted project's value wins). Every `<...>` is a placeholder for you to fill in (`pi --list-models`):

```json
{
  "subagents": {
    "defaultModel": "<provider>/<model>",
    "agentOverrides": {
      "pilotfish-scout": { "model": "<provider>/<cheap-model>", "thinking": "low" },
      "pilotfish-plan-verifier": { "model": "<provider>/<strong-model>", "thinking": "high" },
      "pilotfish-security-reviewer": { "model": "<provider>/<strong-model>", "thinking": "high" },
      "pilotfish-verifier": { "model": "<provider>/<strong-model>", "thinking": "medium" },
      "pilotfish-executor": { "model": "<provider>/<model>", "thinking": "medium" }
    }
  }
}
```

A role with no entry and no chain runs on `defaultModel`, else on the main session's model. The four review and security roles are meant for a strong model; nothing enforces that.

## Model chains: fallback arrays

pi-subagents removed its own `fallbackModels` in 0.69.0: one launch never switches model. pilotfish adds chains on top, in `<agent-dir>/pilotfish.json` (`~/.pi/agent/pilotfish.json`). Keys are the exact role names; each value is a non-empty array of `provider/id[:level]`, each model at most once, tried in order:

```json
{
  "childExtensions": ["/absolute/path/to/your-gate.ts"],
  "models": {
    "pilotfish-scout": ["<provider>/<cheap-model>:low", "<provider2>/<cheap-model>:low"],
    "pilotfish-security-reviewer": ["<provider>/<strong-model>:high", "<provider2>/<strong-model>:high"]
  }
}
```

Two layers, catching different failures:

| When | What happens | Catches | Misses |
|---|---|---|---|
| Session start | The role is registered with the first entry that exists in pi's model list, has credentials configured, is not a virtual model, and whose provider no extension registers or changes. Skipped entries are reported. | Not logged in, a typo in the id, a provider not installed | Quota, rate limits, outages |
| A run fails on its provider | The main session is told the rest of each chain. For `scout`, `plan-verifier` and `security-reviewer` it relaunches the brief on the next entry. For the four `bash` roles it reports to you instead, since a failed run may already have changed files. | 429, quota, 5xx, a model that went away | A main model that does not follow the policy: this layer is an instruction, not code. In the live check a small main model also relaunched after a model-scope error, which the policy forbids (the relaunch was still scope-checked); a stronger one stopped as told (`docs/live-check.md`, F7) |

- **Fail closed.** A role whose chain is invalid, or has no usable entry, is **not registered**, so it never falls back to your default or the main session's model. (A role that *is* registered from its chain can still be moved off it by your settings: `model: false` there runs it on your default or the main session's model, and pilotfish reports that.) A withheld role's name is held by a **placeholder**: a runtime agent with no tools of its own, `outputMode: "file-only"` with no output path, and the model `pilotfish-withheld/none`, which no provider has. A `pilotfish-<role>` agent file in your or a trusted project's agent folder then collides loudly (which stops every `subagent` launch, not only that role, until you remove the file), and a launch of the placeholder is rejected before a child starts, whether a settings or per-call `model` is given or a per-call `output` / `outputMode` is. Not covered: a call that passes its own `model` **together with** `output` or `outputMode` (the placeholder then runs on that model with only pi-subagents' `contact_supervisor` tool; it is told to answer `NOT CONFIGURED`, but in the live check it usually worked through the brief anyway and returned a plausible-looking result, so the brief reaches that model and any output is not a role result), `action: "resume"` of an earlier run of the role (pi-subagents restores the recorded definition), and launches from a nested child (runtime agents are invisible there). The policy also lists each session's withheld roles and tells the main session not to launch them. Never name a provider `pilotfish-withheld`; pilotfish reports one while any placeholder is registered. If `pilotfish.json` does not parse, is not an object, or `models` is not an object, **no role** is registered (all seven get placeholders). Unknown keys under `models` are reported and ignored.
- **Settings win.** An `agentOverrides` model, or an `agentOverridesByProvider` model for the main session's current provider, takes the chain head's place (pi-subagents' precedence); a `thinking` there replaces the head's `:level`, and `false` deletes either. pilotfish warns at session start and labels the head in the policy each turn. Use one or the other per role.
- **Not a fence.** A chain does not limit the main session's per-call `model`, and its head is an *inherited* model to pi-subagents: without `strict: true` in `modelScope`, an out-of-scope head only warns. `modelScope` below is still the only enforcement.
- A gate in `childExtensions` can still change where a bash role's requests go (`before_provider_request`); those files are trusted code (see below).

## Provider scope: you must configure `modelScope`

pilotfish adds no provider guard of its own. pi-subagents' public preflight cannot see a runtime-registered agent or its settings, so a check on pilotfish's side could not be exact. The enforcement is pi-subagents' `subagents.modelScope` (its `docs/models.md`, "Model scope enforcement"): an allow-list matched against the resolved `provider/id` after the full precedence above. With `strict: true` it also rejects inherited and default models.

Why it matters: a pilotfish role runs with `extensions: []`. If a model's provider is registered or changed by one of your extensions, the role may not get that provider and could fall back to a built-in provider of the same id, still succeed, and send the brief somewhere you did not intend. Allow only providers that no extension registers or changes. Put this beside the settings above, and replace `<safe-provider>` (a literal that matches nothing until you do, so it fails closed):

```json
{
  "subagents": {
    "modelScope": {
      "enforce": true,
      "strict": true,
      "agents": {
        "pilotfish-scout": { "allow": ["<safe-provider>/*"] },
        "pilotfish-plan-verifier": { "allow": ["<safe-provider>/*"] },
        "pilotfish-security-reviewer": { "allow": ["<safe-provider>/*"] },
        "pilotfish-verifier": { "allow": ["<safe-provider>/*"] },
        "pilotfish-mech-executor": { "allow": ["<safe-provider>/*"] },
        "pilotfish-executor": { "allow": ["<safe-provider>/*"] },
        "pilotfish-security-executor": { "allow": ["<safe-provider>/*"] }
      }
    }
  }
}
```

- Agent keys are exact names, not globs: all seven are listed, and a test keeps this list equal to the role table.
- With only these per-agent lists (no top-level `allow`), only the seven `pilotfish-*` agents are restricted; your other pi-subagents agents are not affected (pi-subagents `docs/models.md`).
- With `strict: true`, a role with no model of its own (no chain, no `agentOverrides` or `agentOverridesByProvider`) runs on `subagents.defaultModel`, else on the main session's model, and is rejected whenever that model's provider is outside the list. Give every role a model, or keep `defaultModel` and the main session on allowed providers.
- Do not use `inherit` or `scoped` in these lists: they expand to the parent's model, which may be the very provider you are excluding. `strict: true` is required: without it, models from `defaultModel`, overrides and the parent only warn.
- **A trusted project's `subagents.modelScope` replaces yours completely.** Copy the seven `pilotfish-*` entries into every project that defines one. Treat a change to `.pi/settings.json` made by a child (a role with `bash` can write it) as a stop-and-review event.
- The list is a fixed set of names. An extension you add later, or one that re-points a provider you allowed, goes undetected: re-check the lists whenever you add an extension.
- A call with `agentScope: "project"` drops your user scope for that call; the policy forbids the main session to pass it, but nothing enforces that.
- At each turn the main session is also told which providers extensions registered ("never use these providers for pilotfish roles"). That is a signal, not enforcement.

### Which providers are safe

`pi --list-models` lists every provider together and does not say which ones an extension registers or changes. To find them:

- The `pilotfish_policy` section is built when a turn starts, so send one message first. The simplest way to see it is a one-shot run in JSON mode, which prints the system prompt sections; the line is absent when no extension registers a provider:

  ```bash
  pi --mode json -p "hi" | grep -o 'Providers registered or changed by extensions in this session: [^"\\]*\. Never' | sort -u
  ```

  This is the reliable source: it is the list pi itself reports.
- As a partial hint only, search extension code for `registerProvider`, following symlinks and including installed packages, e.g. `grep -Rl registerProvider ~/.pi/agent/extensions ~/.pi/agent/npm/node_modules ~/.pi/agent/git .pi/extensions 2>/dev/null`. It can miss providers changed in other ways.

Leave those providers out of `modelScope` and out of every chain; pilotfish skips chain entries on them anyway, but `agentOverrides` and per-call models are not filtered.

## `childExtensions` are trusted code

A pilotfish role runs with `extensions: []`: your own safety extensions (a hard-rules gate, for example) are not loaded into it, in foreground or background. The four roles with `bash` (`verifier`, `mech-executor`, `executor`, `security-executor`) therefore fail closed: until you set `childExtensions` in `<agent-dir>/pilotfish.json` (`~/.pi/agent/pilotfish.json`, or under `--agent-dir` / `PI_CODING_AGENT_DIR`) they are **not registered**, and pilotfish says why at session start. The read-only roles are registered either way (unless `pilotfish.json` itself is invalid, see model chains above) and never get an extension.

```json
{ "childExtensions": ["/Users/me/.pi/agent/extensions/hard-rules.ts"] }
```

- List the absolute paths of the safety extensions to load into those four roles (they become the definition's `subagentOnlyExtensions`), or `[]` to run them without any. The file is read at each session start: start a new session or `/reload` after editing it.
- Entries must be absolute paths; relative paths, `builtin:*` and anything inside a copy of the `pilotfish-pi` package (this one, another worktree or a clone, found by its `package.json`) are refused: the bash roles are then held by placeholders (unless a placeholder cannot register), and the read-only roles still register. A `childExtensions` value that is not an array of strings is reported and treated as unset. A `pilotfish.json` that does not parse, or is not an object, registers no role at all.
- A listed extension is code that runs with the role's rights and can change its tool set (`setActiveTools`, tool overrides), so list only code you trust.

## What is enforced, and what is not

| Enforced by the registered definition | By instruction only |
|---|---|
| `scout`, `plan-verifier`, `security-reviewer` have no `bash`, `write` or `edit` (no web tool exists in pi core) | `verifier` has `bash`: "no edits" is its prompt, not a boundary |
| No MCP tools, no `codemode`, no `tool_search`, no `subagent` in any role; no ambient extension in any role | A bash role not starting `pi`, MCP or a nested agent through its shell; executors writing only within the brief |
| Your settings can change a role's `model` and `thinking` but not its `tools` or `extensions` | The reviewer thinking floors and "run on a strong model" in the policy |
| A user or project agent file named `pilotfish-*` makes every `subagent` launch or list fail loudly (a name collision) instead of shadowing the role; this covers withheld roles too, through their placeholders (bash roles while `childExtensions` is unset, a role whose model chain is invalid or has no usable entry, every role when `pilotfish.json` is invalid or the role prompts are missing; a failed registration gets a placeholder attempt, which fails too when the cause is the name itself or the runtime-agent cap). A placeholder that cannot register leaves its name free; pilotfish reports it at start and in the policy. Not covered: a role resumed from an earlier run, or launched from a nested child | The rules in the policy for calling `subagent` (fresh context, no `machine`, `share`, `agentScope`) |

A role with `bash` can change files that later roles read, such as `pilotfish.json` or pi settings. Real isolation needs an OS sandbox; this port does not provide one.

## Recommended pi-subagents configuration

In `~/.pi/agent/extensions/subagent/config.json` (pi-subagents' own config, not `settings.json`):

```json
{ "disabledFeatures": ["session-sharing", "agent-management"], "autoResume": false }
```

- `session-sharing` removes `share` (an upload of a session to a Gist); `agent-management` removes `eject`, `disable`, `update` and the rest, so a `pilotfish-*` role cannot be reconfigured through the tool.
- `autoResume: false` is worth considering: a reopened or reloaded session otherwise resumes its own interrupted async workflows. The policy keeps pilotfish roles out of workflows.
- Roles run in the background by default; the policy has the main session collect each result before dependent work. A background role that writes keeps running after the turn.

## Accepted and deferred

- **`read` has no path scope, and no main-session gate covers it.** pi has no permission system of its own. A role can read anything the OS account can, such as `~/.ssh` or pi's `auth.json`, and no role loads your main-session extensions, so a file-read gate that runs only there does not apply to delegated reads. If you rely on such a gate, do not enable this plugin; a real read boundary needs an OS sandbox.
- **Role transcripts persist.** pi-subagents stores each role's session on disk; for how long, see its docs. Do not put in a brief what you would not leave in a file.
- **Children follow the parent session's project trust.** pilotfish cannot pass `--no-approve` any more.
- **`!command` keys run again per child.** An API key configured as a `!command` re-runs for every role run. Accepted.
- **Context.** The policy has the main session pass `options: {context: "fresh"}`, and each definition defaults to it. A fork would send the whole transcript to the role's model provider; nothing blocks the main session from passing `fork`.

## Lost from v1

v1 of this package ran its own `pilotfish_agent` tool and a child `pi` process per call. Moving to pi-subagents costs these, accepted:

- The automatic provider fail-closed check. It is replaced by the `modelScope` you configure above. Without it, a role on a provider an extension registers or changes can fall back to a built-in provider of the same id and still succeed. It is a fixed name list, so a later extension that re-points an allowed provider goes undetected; a trusted project's `modelScope` replaces yours; and `agentScope: "project"` drops your scope for that call.
- `--no-session`: role sessions are stored by pi-subagents.
- `--no-approve`: children follow the parent session's project trust.
- The `models` key of `pilotfish.json` as a single pinned model per role. It returns as a fallback chain (above), with no default shipped.
- The `pilotfish_agent` tool, its report cap file and its abort handling: pi-subagents has its own.
- Role files are still read only from `plugin-pi/agents/`; there is no discovery in `~/.pi` or `.pi/agents`.

## Layout

Run the tests from the repository root: `python3 -m unittest tests.test_pi_plugin`. `LICENSE` is the repository's.
