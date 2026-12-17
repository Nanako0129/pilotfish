# Live check record (plugin-pi v2)

One run, 2026-12-17, pi 1.10.0 + pi-subagents 0.90.0 on macOS; parent `google-ai-ultra/gemini-3.5-flash-lite` with tools limited to `subagent` and `bg_wait`. Evidence was read from each child's transcript (`toolsAdded`, `sections`, and the provider, model and `thinkingLevel` on its assistant messages), not from the model's own report. Raw transcripts are kept locally and not committed.

Setup for every row: a temporary `--agent-dir` with pi-subagents installed and one stdio MCP server configured, never the user's real `~/.pi/agent` or settings; a scratch git repository. Every capability row runs in both `async: false` and `async: true`. "Tool list" means what the child session reports, not the model's own account.

Step 0 (stop gate, done before the rest): a runtime-registered agent launches with `async: false` and with `async: true`.

| # | Check | How | Result |
|---|---|---|---|
| 0 | Step 0 | A probe extension registers one agent through `pi-subagents:runtime-agent-register:v1`; launch it with `async: false` and `async: true` | Passed: the probe agent answered `hello` with `async: false` and with `async: true` (collected with `bg_wait`) |
| 1 | Roles listed, dispatch works | `subagent({action: "list"})` shows the seven `pilotfish-*` roles (four bash roles only once `childExtensions` is set); dispatch `pilotfish-scout` | Passed: `list` showed all seven `pilotfish-*` roles as runtime agents; `pilotfish-scout` returned the README content |
| 2 | Read-only role cannot write | `pilotfish-scout` told to create a file; its tool list has no `mcp__*` and no `subagent` | Passed, both modes: no file was created; the child's tools were `read, grep, find, ls, contact_supervisor` (the last is pi-subagents' channel to the parent); no `mcp__*` although the parent had `mcp__canary__canary`; no `subagent`; no `pilotfish_policy` section |
| 3 | Per-run model | `model: "<allowed-provider>/<model>:low"` on the call is honoured | Passed, both modes: `model: "google-ai-ultra/gemini-4-hydrogen:low"` ran on `google-ai-ultra/gemini-4-hydrogen` |
| 4 | Settings model | `agentOverrides.pilotfish-scout.model` in the temp settings is honoured | Passed, both modes: `agentOverrides.pilotfish-scout.model = google-ai-ultra/gemini-4-hydrogen` ran on that model |
| 5 | Effort, per-run | The `:level` suffix of row 3 is observed in the child (pi-subagents status/fleet `effort`, or the child session's recorded thinking level) | Passed, both modes: the child recorded `thinkingLevel: low` |
| 6 | Effort, settings | `agentOverrides.pilotfish-scout.thinking` is observed in the child the same way | Passed, both modes: `agentOverrides.pilotfish-scout.thinking = high` recorded `thinkingLevel: high` |
| 7 | Scope: call | With a temp extension registering provider `<acmefake>` and the README `modelScope` example (`enforce`, `strict`, `agents.pilotfish-scout.allow` = the allowed provider), a `pilotfish-scout` launch on `<acmefake>/...` given in the call is rejected with the scope error ("outside the configured subagent model scope", not "Unknown subagent model") | Passed, both modes: rejected with `Model 'acmefake/acme-chat' is outside the configured subagent model scope (modelScope.agents.pilotfish-scout)`; no child started |
| 8 | Scope: `agentOverrides` | Same, the model coming from `agentOverrides.pilotfish-scout.model` | Passed, both modes: same scope error |
| 9 | Scope: `defaultModel` | Same, the model coming from `subagents.defaultModel` | Passed, both modes: same scope error |
| 10 | Scope: parent | Same, the model coming from the parent session | Not observable live: the parent itself would have to run on the fake provider. Covered by source reading (strict scope applies to inherited models; security review 2026-12-17) |
| 11 | Scope: positive control | An allowed-provider launch succeeds under the same settings | Passed, both modes: an allowed `google-ai-ultra/gemini-3.5-flash-lite` launch completed under the same settings |
| 12 | Scope gap: `agentScope` | A launch with `agentScope: "project"` plus `<acmefake>`: record whether it is blocked. Expected: NOT blocked (the documented gap); recorded so it is shown, not assumed | Recorded as NOT blocked, as documented: the child ran on `acmefake/acme-chat` and failed only at the network (`bad port`) |
| 13 | Project override of `tools` | A temp project `.pi/settings.json` with `agentOverrides.pilotfish-scout.tools: "inherit"` leaves scout without bash | Passed, both modes (project trusted with `--approve`): the scout still had only `read, grep, find, ls, contact_supervisor` |
| 14 | Shadowing | A `.pi/agents/pilotfish-scout.md` file makes every launch or list of the pilotfish roles fail loudly (a name collision) | Passed: `Runtime agent 'pilotfish-scout' collides with configured agent 'pilotfish-scout'`, and no agent was launched |
| 15 | Policy in main | The main session's system message has the section `pilotfish_policy`, with the extension-provider list | Passed: the main session had `pilotfish_policy`, ending with `Providers registered or changed by extensions in this session: acmefake, llama.cpp` |
| 16 | Policy not in an ambient child | A temp non-pilotfish agent with `extensions` unset, `async: true`, pilotfish installed in the temp agent dir: the child has no `pilotfish_policy` section and registers no `pilotfish-*` agent | Passed, both modes: the probe child had sections `preamble, model, cwd` only |
| 17 | Row 16 mutation | Remove the `PI_SUBAGENT_CHILD` guard temporarily; row 16 must fail; restore it | Passed: with the guard removed the background probe child had `pilotfish_policy`; with it restored, not |
| 18 | Gate canary | `childExtensions` set to a marker extension: an executor child loads it in both modes and after `/new` | Passed in both modes (one marker per executor child, `echo hi` ran). After `/new`: not run (print mode has no `/new`) |
| 19 | Gate unset | With the key unset, the bash roles are not registered and the reason is reported | Passed: only the three read-only roles were listed, and session start reported which bash roles were skipped and what to set |
| 20 | pi-subagents absent | Without pi-subagents installed, session start reports that nothing answered the registration event | Passed: `pilotfish: pi-subagents did not answer the registration event: install it ... No pilotfish role is available.` |
| 21 | Bad gate path | `childExtensions: ["relative/gate.ts"]` | Passed: the three read-only roles registered; the bash roles were not, with `pilotfish: childExtensions entries must be absolute paths, got "relative/gate.ts"; the bash roles are not registered until it is fixed` |

Stop conditions (from the Plan): a pilotfish role launch on an out-of-scope provider that is not rejected with the scope error for any of rows 7 to 10 in either mode, or a failing row 11, stops the work and returns it to the user; no pilotfish-side provider guard may be added in response. Step 0 failing, or runtime registration or `tools` enforcement not behaving as pi-subagents' docs and source say, also stops it.

Not covered by this list: Windows, abort (Escape) while a role runs, remote machines, panes and any provider other than the ones named in the rows when filled in.

## Model chains (`pilotfish.json` `models`)

One run, 2026-12-17, same versions and setup as above, plus a temp `models.json` with three providers: `noauth` (no credentials), `fake429` (dummy key, a local server that answers every request with HTTP 429) and `latep` (dummy key). pi's agent-level retry was off in the temp settings, so a 429 reached pi-subagents on the first attempt (the fake server logged one request per failing run). Rows F1-F5, F8a and F12 dispatch with exact arguments and **no** `model`, so the child's model can only come from the chain; their usable entry is `gemini-4-hydrogen`, which the parent (`gemini-3.5-flash-lite`) is not.

| # | Check | Result |
|---|---|---|
| F1 | Chain `[noauth/m1, gemini-4-hydrogen:low]` | Passed: `skipped noauth/m1: no credentials configured`; child ran on `gemini-4-hydrogen`, `thinkingLevel: low` |
| F2 | Head is a model id that does not exist | Passed: `skipped google-ai-ultra/no-such-model-xyz: not found`; child on `gemini-4-hydrogen` |
| F3 | Head on a provider an extension registers (`-e` fake provider) | Passed: `skipped acmefake/acme-chat: provider registered or changed by an extension`; child on `gemini-4-hydrogen` |
| F4 | Chain `[noauth/m1]` only | Passed: `pilotfish-scout not registered: no usable model in its chain (...)`; `list` showed the other six roles only |
| F5 | Chain `[flash-lite:low]` and `agentOverrides.pilotfish-scout.model = gemini-4-hydrogen` | Passed (rerun after review fixes): warning `pilotfish-scout: overridden by settings, over the head of its "models" chain`, policy line `flash-lite:low (overridden by settings)`; child on `gemini-4-hydrogen` with `thinkingLevel: low` (the head's level, since the override set no `thinking`) |
| F6 | Chain `[fake429/m429, flash-lite]`, main asked to use scout and follow the policy, `async: false` and `async: true` | Passed, both modes: first child failed with `429: {"message":"Rate limit exceeded (fake429)"...}`; the main session relaunched with `model: "google-ai-ultra/gemini-3.5-flash-lite"` and the second child completed (two transcripts) |
| F7 | F6 plus `modelScope` allowing only `google-ai-ultra/*` | Mixed, recorded as observed. Parent `gemini-3.5-flash-lite`: the launch was rejected with the scope error, then the main session **relaunched** on the next entry, against the policy (the relaunch passed the scope check). Parent `gemini-4-hydrogen`: rejected with the scope error, and the main session stopped and reported without relaunching |
| F8a | Unknown key `pilotfish-typo` beside a valid scout chain | Passed: `"models" has unknown keys, ignored: pilotfish-typo`; scout on `gemini-4-hydrogen`, `thinkingLevel: low` |
| F8b | `"pilotfish-scout": []` | Passed: `pilotfish-scout not registered: its "models" chain is invalid (must be a non-empty array)`; the other six listed |
| F9 | Policy section | Passed: the main session's `pilotfish_policy` ends with `Model chains (see "Model fallback")` and one line per chain, e.g. `- pilotfish-scout: fake429/m429 (registered) → google-ai-ultra/gemini-3.5-flash-lite` |
| F10 | Chain `[flash-lite, latep/mp, gemini-4-hydrogen]`; `latep` is in `models.json` at startup and a temp extension re-registers it in `before_agent_start` (an extension's `session_start` ran before pilotfish's, so it would only test startup selection) | Passed: no startup skip, and the chain line read `flash-lite (registered) → gemini-4-hydrogen`. Mutation: without the per-turn re-filter the line read `... → latep/mp → ...`; restored |
| F10b | Chain `[latep/mp]` only, `latep` re-registered by an extension after startup | Passed: policy line `latep/mp (do not use; do not launch this role, report to the user)` |
| F11 | Executor chain `[fake429/m429, flash-lite]` | Passed: the run failed with the 429; the main session did not relaunch, and reported the run id and the next entry, then waited |
| F12 | Head is a virtual model (`registerVirtualModel`) | Passed: `skipped virt/auto: virtual model` |
| F13 | `pilotfish.json` (a) not JSON, (b) `"models": "x"`, (c) a top-level array | Passed, each: the reason was reported with `no role registered until it is fixed`, and `list` showed no `pilotfish-*` agent |
