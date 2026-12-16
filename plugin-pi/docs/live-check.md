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

Stop conditions (from the Plan): a pilotfish role launch on an out-of-scope provider that is not rejected with the scope error for any of rows 7 to 10 in either mode, or a failing row 11, stops the work and returns it to the user; no pilotfish-side provider guard may be added in response. Step 0 failing, or runtime registration or `tools` enforcement not behaving as pi-subagents' docs and source say, also stops it.

Not covered by this list: Windows, abort (Escape) while a role runs, remote machines, panes and any provider other than the ones named in the rows when filled in.
