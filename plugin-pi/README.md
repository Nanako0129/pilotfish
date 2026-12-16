# pilotfish for the pi coding agent (preview)

A port of pilotfish to [pi](https://github.com/earendil-works/pi) (`@earendil-works/pi-coding-agent`, written against 1.10.0). It gives the main session the pilotfish orchestration policy and one tool, `pilotfish_agent`, that runs one of seven roles as an isolated child `pi` process. A child's tool set is fixed by a `--tools` allowlist in code.

It is a preview: the argv builder is covered by `tests/test_pi_plugin.py`; one live run in pi 1.10.0 with one model is recorded in [`docs/live-check.md`](docs/live-check.md), with what it did not cover.

The policy is a hand rewrite of the Claude Code policy. [`docs/pi-parity.md`](docs/pi-parity.md) maps every rule of the original to the clause that carries it and lists what was not ported.

## What it installs

| Component | File | What it does |
|---|---|---|
| Extension | `extensions/pilotfish.ts` | Registers `pilotfish_agent {role, task, thinking?}` and adds the policy to the main session's system prompt as the section `pilotfish_policy` (`before_agent_start`), which pi records in the session transcript. |
| Child argv | `extensions/child-args.ts` | Pure function `buildChildArgs(role, opts)`. Holds the allowlist table and every validation. |
| Policy | `rules/POLICY.md` | The orchestration rules for the main session. |
| Seven roles | `agents/pilotfish-<role>.md` | The role prompt appended to the child. The frontmatter `tools` repeats the table and a test keeps them equal; the code never reads it. |

| Role | Tools | Use |
|---|---|---|
| `scout` | read, grep, find, ls | Bounded read-only lookup |
| `plan-verifier` | read, grep, find, ls | Plan review before approval |
| `security-reviewer` | read, grep, find, ls | Security analysis before approval |
| `verifier` | read, grep, find, ls, bash | Outcome review after implementation |
| `mech-executor` | read, grep, find, ls, bash, edit, write | Fully specified repetition |
| `executor` | read, grep, find, ls, bash, edit, write | Implementation that needs judgment |
| `security-executor` | read, grep, find, ls, bash, edit, write | Approved security implementation |

## Install

Requires pi 1.10.0 or later (the only version tested; earlier releases may lack `systemPromptOptions` or flags the child uses) and a checkout of this repository. No build step, no `npm install`: the package declares only `peerDependencies`, which pi provides.

```bash
git clone https://github.com/Nanako0129/pilotfish.git
pi install "$PWD/pilotfish/plugin-pi"        # every session
pi -e "$PWD/pilotfish/plugin-pi"             # one run only
```

Check and remove: `pi list`, `pi remove "$PWD/pilotfish/plugin-pi"`. Start a new session after installing.

## Models and the override file

A role runs on the parent session's model and thinking level unless `~/.pi/agent/pilotfish.json` (under `--agent-dir`/`PI_CODING_AGENT_DIR` if set) says otherwise. The file is read on every call.

```json
{
  "models": { "scout": "google-ai-ultra/gemini-3.5-flash-lite:low", "verifier": "anthropic/claude-opus-5-5:high" },
  "childExtensions": ["/Users/me/.pi/agent/extensions/hard-rules.ts"]
}
```

- `models.<role>` must be an exact `provider/id[:level]` that exists in pi's model catalogue (`pi --list-models`); the child gets `--provider` and `--model`. A pattern such as `sonnet` or `anthropic/opus` is rejected before any child starts, so an override cannot resolve to a different model. A trailing `:level` is a thinking level only if it is one of `off, minimal, low, medium, high, xhigh, max`; otherwise the colon belongs to the id. A level in the file beats the `thinking` argument of a call, because the policy has the main session pass `thinking` on every call; without a level in the file, the call's `thinking` applies; with neither, a pinned model gets pi's own level for that model (per-model settings, then the default), not the parent's (read from pi's `sdk.js`, not measured). A key in `models` that is not a role name fails the call; keys starting with `_` or `$` are ignored.
- Nothing is hard-coded about model ids. A missing file means no model overrides, and no `childExtensions` choice, so the bash-capable roles refuse to start until you make one (next section). A malformed file makes the call fail with an error naming the file.

## What the child process is

Every child is `pi --mode json -p --no-session --no-extensions --no-mcp --exclude-tools mcp__* --no-approve --tools <role list> --append-system-prompt <file> [--provider P --model M] [--thinking T] [-e <ext>...]`, spawned with `shell: false`, with the task written to its stdin.

- `--no-extensions` removes every discovered extension, MCP included, so pilotfish is not loaded in a child: a child has no `pilotfish_agent` tool. A read-only role therefore cannot nest or reach MCP. A role with `bash` could still start `pi` itself, with your full setup; only its prompt says not to.
- A child still loads pi's context files (`AGENTS.md`, `CLAUDE.md`) and skills, as the main session does, so your standing rules reach the roles. "Empty context" means no conversation history: the brief is all a role knows about the task.
- `--no-approve` stops a print-mode child from trusting the project's `.pi/` files by itself.
- The task goes to the child's stdin as `Task: <task>`, never into argv: it does not show in the process list and has no `ARG_MAX` limit. The prefix keeps a brief that starts with `/` from being run as a pi command, skill or template; `--approve` or `@/etc/passwd` stay text (measured). A blank task is refused.
- The role prompt goes through a temp file made with `mkdtemp`, mode 0600, removed in a `finally`.
- The allowlist is what keeps MCP out. pi has built-in tools `codemode` and `tool_search` that reach MCP tools even when a server is configured with codemode or deferred exposure; no role's list contains them, and `--no-mcp` plus `--exclude-tools mcp__*` back that up. The list is validated on every call: only the plain names `read, grep, find, ls, bash, edit, write`, no `*`, no `+name`/`-name`, no empty list; anything else throws instead of falling back to pi's defaults.
- `role` is an enum of the seven names, and role files are read only from `plugin-pi/agents/`. There is no discovery in `~/.pi` or `.pi/agents`, so a project cannot shadow a role.

## Enforced versus instruction-only

| Enforced by the child's argv | By instruction only |
|---|---|
| `scout`, `plan-verifier`, `security-reviewer` have no `bash`, `write` or `edit` (and no web tool exists in pi core) | `verifier` has `bash`: "no edits" is its prompt, not a boundary |
| No MCP tools, no `codemode`, no `tool_search`, no nesting for the read-only roles; none of them in the tool list of any role | A bash role not starting `pi`, MCP or a nested agent through its shell; executors writing only within the brief |
| Project `.pi/` is not auto-trusted | The reviewer thinking floors and "run on a frontier model" in the policy |

Any role with `bash` can change files that later children read, such as `pilotfish.json`, `models.json` or pi settings. Real isolation needs an OS sandbox; this port does not provide one.

## `childExtensions` are trusted code

`--no-extensions` also drops your own safety extensions (a hard-rules gate, for example) from the child. So the bash-capable roles (`verifier`, `mech-executor`, `executor`, `security-executor`) fail closed: until `childExtensions` is set in `pilotfish.json` they refuse to start, and the error says what to set. List the safety extensions to load back with `-e`, or set `[]` to run those roles without any. The read-only roles never get an extension and are not affected. Entries must be absolute paths; relative paths, `builtin:*` and anything inside a copy of the `pilotfish-pi` package (this one, another worktree or a clone, found by its `package.json`) throw. A listed extension is code that runs with the child's rights and can change its tool set (`setActiveTools`, tool overrides), so list only code you trust.

## Accepted and deferred

- **`read` has no path scope, and no main-session gate covers it.** pi has no permission system of its own. A read-only role can read anything the OS account can, such as `~/.ssh` or pi's `auth.json`, and it never loads an extension, so a file-read gate that runs only in the main session does not apply to delegated reads. If you rely on such a gate, do not enable this plugin; a real read boundary needs an OS sandbox. Accepted (read-only roles stay extension-free, because an extension can change a child's tool list).
- **`!command` keys run again per child.** An API key configured as a `!command` re-runs for every child. Accepted.
- **Long reports.** A role's answer over 50 KiB is cut in the tool result; the full text is saved to a 0600 file in the OS temp directory and the result ends with its path, so nothing is lost. If that file cannot be written, the call fails as an incomplete delivery instead of returning the prefix as a success; the error says that whatever the role changed or ran has already taken effect, so it is not rerun blindly. Those files stay until the temp directory is cleaned.
- **Orphaned child.** If the parent pi dies mid-call the child can keep running. The call aborts with SIGTERM then SIGKILL on the tool's abort signal only. Deferred.
- **Providers an extension registers or changes fail closed.** A child runs without extensions, so on such a provider it could fuzzy-match another model or fall back to the built-in endpoint and still report success. The call is refused before any child starts when the role's provider (pinned or the parent's) is one an extension registers or changes, for every role; `childExtensions` does not lift it, since pilotfish cannot see which provider they bring back. Pin those roles to a model of a provider no extension touches. Costs and limits: an extension that only re-points a built-in provider (a proxy, say) blocks it too, and a virtual model an extension adds to an untouched provider is not detected, because pi's extension API does not expose it.
- **Dropped features.** No parallel or chain mode (single dispatch; sibling calls in one message run in parallel by pi's default), no worktree isolation, no resume, no start-up model-floor warning, no background launch.

## Layout

Run the tests from the repository root: `python3 -m unittest tests.test_pi_plugin`. The extension code adapted from pi's `examples/extensions/subagent` (MIT) keeps an attribution header; `LICENSE` is the repository's.
