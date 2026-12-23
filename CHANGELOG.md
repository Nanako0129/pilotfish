# Changelog

All notable changes to pilotfish. The installed version is stamped inside the policy block in `~/.claude/CLAUDE.md` (`<!-- pilotfish vX.Y.Z -->`); installs older than v1.1.0 carry no stamp.

## v1.9.0 — 2026-12-23

`pilotfish v1.9.0` ships the preview `plugin-pi` package (`0.1.0`, v2), upgrades `plugin-agy` (`0.3.0`) to per-call `invoke_subagent` `Model` and effort routing, adds optional `pdd-kit` compatibility and anti-whack-a-mole review-convergence rules across all three platforms, relocates install backups out of Claude Code's `$CFG/backups/` folder (#118, #119), and hardens symlinked `settings.json`, `.absent` baseline sentinels, and `agents/` backup validation across the legacy and Plugin migration runbooks (#120, #121, #125, #126, #127, #129).

**Plugin migration: fail-closed `agents/` symlink/special-file rejection (#129) and per-mention `$CFG/backups` runbook guard (#126).** The migration backup block in [`install/PLUGIN-INSTALL.md`](install/PLUGIN-INSTALL.md) and its Traditional Chinese copy now rejects symlinks and non-regular entries inside `$CFG/agents/`, and the runbook test suite now checks every Claude Code backups reference individually across `install/*.md`.

- **Fail-closed `agents/` validation (#129).** Added a POSIX `/bin/sh` helper `pilotfish_check_agents_dir` using `find` (checking symlinks first, then non-regular/non-directory entries such as FIFOs, sockets, and device nodes) with `LC_ALL=C tr` control-byte sanitization before printing offending paths. The backup block now validates `$CFG/agents` upfront before `mkdir -p "$CFG/pilotfish-backups"`, re-validates before `cp -R -P` (preserving symlinks without dereferencing and without `-p`), validates both staging/published backups and `$CFG/agents` before running `diff -r`, and re-validates `$CFG/agents` after published `diff -r`. Migration prose in both runbooks states that a symlinked `CLAUDE.md`, a symlinked `agents/`, or any symlink or non-regular special file inside `agents/` stops the backup without removing or modifying anything. Scope note: the upfront, pre-copy, and pre/post-`diff` checks narrow the window for a mid-run swap without closing kernel-level TOCTOU races.
- **Per-mention `$CFG/backups` guard (#126).** Replaced the line-level substring allowlist in `tests/test_plugin_hook.py` with `unexpected_claude_backups_references`, which strips each allowlist phrase once (rejecting stale or multi-mention allowlist entries), scans every `install/*.md` file across `$CFG`, `${CFG}`, `$CLAUDE_CONFIG_DIR`, `~/.claude`, and `$HOME/.claude` `/backups` spellings, and adds the two previously unenumerated `$CFG/backups/` mentions in `install/AGENT-INSTALL.md` Step 3.1. Self-tests cover the #126 Uninstall step 3 same-paragraph regression, standalone lines, duplicated allowed phrases, alternative spellings, and stale allowlist phrases.

**Plugin migration: symlinked `settings.json` (#125).** The migration in [`install/PLUGIN-INSTALL.md`](install/PLUGIN-INSTALL.md) and its Traditional Chinese copy no longer stops when `$CFG/settings.json` is an approved symlink (GNU Stow, dotfiles). This covers the case that the #120 entry below lists as out of scope.

- The backup block copies the target's bytes only when the link resolves to `PILOTFISH_APPROVED_SETTINGS_TARGET`. It checks this before it writes anything, before it copies the file, after it publishes the backup, and once more at the end. It never changes the link or the target. The new backup folder is private to the user (mode `700`). A symlink without the variable, or the variable without a symlink, stops the block. With the variable unset, a regular or missing `settings.json` behaves as before.
- The runbooks now say how to get approval for the target, how to edit any symlinked settings file when choosing the main model, and how to roll back. Manual rollback merges only the changed keys into the target; it never copies the old file over the link.
- Tests cover valid links (including leading-`//` config paths under `/bin/sh` and `/bin/bash`), unsafe or unapproved links, links swapped during the backup, and one full migration. Another test keeps `pilotfish_physical_dir` and `pilotfish_canonical_path` identical to the ones in the legacy runbook.

Not covered: a symlinked `CLAUDE.md` or `agents/` still stops the backup (symlinks and non-regular entries inside `agents/` now also stop the backup; see #129 above). The variable proves that the link did not drift from that path, not that the user approved it. The checks narrow the window for a swap but do not close it. Verified on Linux and macOS.

**Legacy install runbook: symlinked `settings.json` support (#120) and `.absent` baseline sentinels (#121).** [`install/AGENT-INSTALL.md`](install/AGENT-INSTALL.md) now supports dotfiles-managed symlinked `$CFG/settings.json` files and records an empty baseline sentinel when `$CFG/settings.json` did not exist before a fresh install.

- **Symlinked `$CFG/settings.json` (#120).** Step 1 resolves a symlinked `$CFG/settings.json` to its canonical target, stops before proposing writes if the link is dangling, loops, or resolves to anything other than a readable regular file, validates JSON without echoing raw contents of unexpected files, checks target writability (`-w`) before Step 2/3.1 when a settings edit is needed, and flags targets outside `$CFG`. Step 2 discloses both `$CFG/settings.json` and its canonical resolved target path. Step 3.1 validates `$CFG/settings.json` upfront, pins and re-checks the canonical target when `PILOTFISH_APPROVED_SETTINGS_TARGET` is set (copying from the pinned regular target in `strict` mode and discarding the backup if the symlink drifts during copy), and adds an explicit `allow-symlink` mode to `pilotfish_backup_file` used only for `$CFG/settings.json` (saving a regular non-symlink copy of the target's bytes while preserving the symlink, and keeping `$CFG/CLAUDE.md` and all retained backups strictly non-symlink); Step 3.2 and Uninstall step 3 re-verify target identity and writability, take a verified immediate pre-edit snapshot before in-place edits without replacing the symlink or truncating via self-redirected `jq`, and recover failed copies only from the validated temp file or that immediate pre-edit snapshot (never overwriting the whole file with a historical baseline); Step 4 verifies symlink preservation and unchanged raw/canonical targets. Out of scope: symlinked `settings.json` handling during Plugin migration (`install/PLUGIN-INSTALL.md` / `install/PLUGIN-INSTALL.zh-TW.md`).
- **Fresh-install `.absent` sentinel (#121) and script hardening.** When a fresh install finds no `$CFG/settings.json` and no active baseline, Step 3.1 writes an empty regular file `settings.json.pilotfish-<stamp>.absent` (checked via `set -C` temporary creation, collision pre-checks before `CLAUDE.md` backup, read-back verification, and concurrent `settings.json` re-checks), preventing a rerun after Step 3.2 from mistaking pilotfish's new `settings.json` for a pre-install baseline and giving Uninstall step 3 explicit evidence that no `model` key existed before install (still confirmed with the user; same-timestamp ties and invalid JSON regular baselines stop and ask). `PILOTFISH_INSTALLED=1` upgrades with missing `settings.json` never write `.absent`. Both Step 3.1 and Uninstall step 4 enforce an absolute `CLAUDE_CONFIG_DIR` guard (`/*`) before modifying files. Step 3.1 rejects invalid `.absent` marker names (anything other than timestamped active or `-restored-` settings markers, including `settings.json.pilotfish-upgrade-*.absent`, `CLAUDE.md.*.absent`, and non-timestamped `.absent`) and non-empty `.absent` markers across both backup folders; Uninstall step 4 validates every active `settings.json` baseline it retires (rejecting symlinks, non-regular/unreadable files, malformed `.absent` names, and non-empty `.absent` markers before renaming anything) and retires active `.absent` markers to `settings.json.pilotfish-restored-<stamp>.absent` alongside regular baselines. Covered by expanded shell and prose tests in `tests/test_policy.py`.
- **Symlinked `settings.json` requires the approved target (#127).** This changes two points of the #120 entry above. A symlinked `$CFG/settings.json` now requires `PILOTFISH_APPROVED_SETTINGS_TARGET`; before, the variable was optional. And `settings.json` is now backed up in `strict` mode only; `allow-symlink` is no longer used for it. Without the variable, Step 3.1 stops and tells the agent to go back to Step 2. It checks the link against the approved target at the start, before and after the settings backup when one is made, and again at the end of the block. So a symlink that appears during the run and is still there at one of these checks also stops it. Every run of Step 3.1 with a symlinked `settings.json` needs the variable, including a re-run after a stop. Step 1 now says that the canonical target is the fully physical path, as `realpath` prints it. This is the path Step 2 shows and Step 3.1 compares against. The runbook says to use the exact path from the Step 2 approval and never to compute it again. If the block reports a different path, the agent must get the user's approval for that path in Step 2 before it runs the block again. The `allow-symlink` mode of `pilotfish_backup_file` is kept but has no caller. New tests cover a symlink without the variable on a fresh install and on an upgrade. They also cover a regular `settings.json` that becomes a symlink before the backup, during its copy, or, on an upgrade where an existing baseline means this run makes no settings backup, after the first check or during the `CLAUDE.md` backup. Another new test puts `$CFG` behind a directory symlink: only the physical target path is accepted. The block already behaved this way; the test pins it now that Step 1 names the physical path. The symlinked-`settings.json` tests that expect success now set the variable. The canonical path that the block computes now drops a leading `//` when the single-slash path is the same directory, so under bash (whose `pwd -P` can keep `//`) it matches `realpath`; a `//` path that names something else is kept.

**Optional PDD (`pdd-kit`) compatibility and anti-whack-a-mole review-convergence rules.** pilotfish now composes optionally with [githubnext/pdd-kit](https://github.com/githubnext/pdd-kit) when formal verification is warranted, and embeds standalone convergence rules across all three platforms (Claude Code template + Plugin, `plugin-agy`, `plugin-pi`) without bundling or installing `pdd-kit`. See [`docs/pdd-compatibility.md`](docs/pdd-compatibility.md).

- **Optional `pdd-kit` composition (`templates/claude-md.orchestration.md` line 14; 37 → 38 rule units, `benchmarks/prompt-compression/budget.json` updated).** When `pdd-kit` skills (`pdd-kit-manual`, `pdd-plan`, `pdd-prove`) are listed and the user requests formal verification or the work is a critical state-machine, protocol, invariant, or serialization core, pilotfish composes with them (never searching for or installing `pdd-kit` when absent). The first `explore_then_plan` turn stays read-only until the user authorizes PDD spec authoring; authorized `pdd-plan` spec, stub, SPOT, and plan writes count as planning (`plan only` writes docs only), while production bodies and proofs wait for approval. Cross-family PDD adversaries are exempt from named-role routing strictly for spec and proof attack without relaxing leaf or approval gates (`pilotfish-swarm` on `agy`, per-call `model` within `modelScope` on `pi`). A full `pdd-prove` pass (checker + mutation + both cross-family adversaries + `trust` receipt) covers proven scope while `verifier` still audits trusted assumptions, integration, and out-of-spec paths; a raw prover exit 0 never substitutes. Spec defects return to Plan and never weaken approved specs.
- **Anti-whack-a-mole convergence (applies with or without `pdd-kit`).** Stateful, protocol, script, and migration Plans (and `plan-verifier` on all three platforms) now cover invariants/frame conditions, failure and interruption recovery, a single source of truth (no duplicated rules), and explicit trusted assumptions/out-of-scope boundaries. Fixed blockers add regression tests covering both valid and refuted paths. When a review or verification round is majority self-inflicted or repeats churn on a duplicated rule/file pair, recovery stops point-fixing and runs one whole-surface structural reconciliation pass plus a regression test before the next push or reverify.
- **Three-platform parity and budgets.** Regenerated `plugin/policy/sessionstart.txt` (8,998 / 9,000 counted characters), `plugin/agents/plan-verifier.md`, and `tests/plugin_requirements.json`; updated `docs/enforcement.md`, `plugin-agy/rules/AGENTS.md` (23,777 / 24,000 bytes), `plugin-agy/agents/pilotfish-plan-verifier.md`, `plugin-agy/skills/pilotfish-swarm/SKILL.md`, `docs/agy-parity.md`, `plugin-pi/rules/POLICY.md` (23,648 / 24,000 bytes), `plugin-pi/agents/pilotfish-plan-verifier.md`, and `plugin-pi/docs/pi-parity.md`. Focused isolated live observations on Claude Code `2.1.335` Plugin (`claude-opus-5-5`, USD 2.08) and `agy 1.6.1` (`gemini-4-neon-high`) are recorded in [`docs/pdd-compatibility.md`](docs/pdd-compatibility.md) and [`plugin-agy/README.md`](plugin-agy/README.md); not full-Gate verified yet (recorded as `delta-ungated` in `benchmarks/baton-compatibility/results.json`, with `plugin-pi` and end-to-end `pdd-prove` dual cross-family adversary runs not observed).

**Install backups move out of Claude Code's `backups/` folder (#118).** Claude Code manages `$CFG/backups/` and was observed deleting older files there by modification time: on Claude Code 2.1.350, a 60-day-old test file and a backup the legacy runbook had just written were deleted within about three minutes, while files 0 and 4 days old stayed. The runbooks' `cp -p` made this worse, because a backup kept its source's old modification time and could be deleted on the day it was made.

- The legacy runbook ([`install/AGENT-INSTALL.md`](install/AGENT-INSTALL.md) Step 3.1) writes its backups to `$CFG/pilotfish-backups/` with `cp` instead of `cp -p`, so a backup's modification time is when it was made. It never creates `$CFG/backups/`.
- Backups that older installs left in `$CFG/backups/` are checked, then copied byte for byte into `$CFG/pilotfish-backups/`; the originals stay. A later run skips a file whose copy is already there and identical, and stops if the copy differs. If Claude Code deletes an original while it is being copied, the copy that matched it is kept, not deleted, and the block stops so that it can be run again. A settings or `CLAUDE.md` backup entry that is not a readable regular file, in either folder, stops the install before any backup is copied and before settings, agents or `CLAUDE.md` change. So does a `CLAUDE.md` that is a symlink, unreadable or not a regular file, so that case no longer leaves a settings backup named as a pre-install baseline but holding pilotfish's own values.
- A settings backup made when pilotfish is already installed and no earlier one exists is named `settings.json.pilotfish-upgrade-<stamp>`. It is not a pre-install baseline, and it does not stop a later fresh install (after an uninstall) from saving one. Uninstall never restores `model` from it, and always shows the backup and its `model` value before restoring, because a backup an older install made during an upgrade cannot be told apart by its name. When no baseline exists, Uninstall says the pre-install value is unknown and asks whether to remove or keep `model`, instead of removing it. Because backups now survive, Uninstall then renames every baseline in both folders to `settings.json.pilotfish-restored-<stamp>` (nothing is deleted), so a later install saves a new baseline instead of reusing one from before the last uninstall.
- The Plugin migration backup ([`install/PLUGIN-INSTALL.md`](install/PLUGIN-INSTALL.md) and its Traditional Chinese copy) moves to `$CFG/pilotfish-backups/pilotfish-global-<stamp>/` and drops `cp -p` and `cp -Rp`. Its Manual rollback names that folder, and `$CFG/backups/pilotfish-global-<stamp>/` for a migration made before this change, if that backup still exists. Activation history backups ([`install/ACTIVATION-INSTALL.md`](install/ACTIVATION-INSTALL.md)) move to `$CFG/pilotfish-backups/pilotfish-activation/history/`.
- Tests: the legacy backup test runs each case as its own subTest, including migration, a second run after migration, an original deleted during its copy, a temporary file left by an interrupted earlier run, invalid settings and `CLAUDE.md` entries in either folder, the upgrade label, a fresh install that finds only an upgrade backup, a symlinked or unreadable `CLAUDE.md`, a symlinked `settings.json` that still upgrades when a baseline exists, and the new modification time. The fake `cp` in both backup tests now writes its partial output to its last argument and records that it did, so the cleanup of a partial copy is still exercised without `-p`. A new test fails when a runbook mentions `$CFG/backups` other than as the old location. Another new test runs a reinstall after an Uninstall that marked its baselines `-restored-`, checks that the old folder is marked too and an upgrade backup is kept, checks that a name collision renames nothing, and checks that a baseline only partially retired across the two folders stops the next install until Uninstall step 4 finishes.

Not covered: whether Claude Code ever prunes `$CFG/pilotfish-backups/`. A second 20-minute observation, with test files in both folders, saw no deletion in either folder, so it neither confirms nor rules that out. Whether Claude Code's sweep of `$CFG/backups/` reaches subfolders was not observed. The sweep's age limit was not measured.

**Per-call model and effort routing on `invoke_subagent` for the Antigravity CLI (`plugin-agy`, `0.3.0`).** On agy 1.6.1, `invoke_subagent`'s live `Model` enum exposes concrete single-model + effort options alongside the four legacy tiers (`inherit`, `flash_lite`, `flash`, `pro`), while any explicit frontmatter `model:` key (`flash` or `inherit`) silently overrides `Model` and concrete model strings in frontmatter fail `agy plugin validate --strict`. [`plugin-agy`](plugin-agy/README.md) now omits `model:` from all seven `agents/pilotfish-*.md` frontmatter blocks so per-call `Model` selection takes effect on `invoke_subagent` (inheriting Main only when `Model` is omitted).

- **Policy and floors (`plugin-agy/rules/AGENTS.md`, `docs/agy-parity.md`).** Main now receives an explicit instruction to pass `Model` on every `invoke_subagent` delegation: the newest/strongest fast single model (preferring Helium over Hydrogen when both appear) with task-scaled effort (`Low`–`High`) for `pilotfish-scout`, `pilotfish-mech-executor` and `pilotfish-executor` (falling back to `flash` only on older agy versions without concrete options), and a single frontier model with floors for the four review/security roles (`pilotfish-plan-verifier`, `pilotfish-verifier`, `pilotfish-security-executor` ≥ `Medium`; `pilotfish-security-reviewer` ≥ `High`; never fast tiers, composite `Orchestrator`, or `(Low)` effort). Per-call effort and reviewer floors on `invoke_subagent` are removed from `docs/agy-parity.md`'s `Not ported` list.
- **Swarm boundary narrowed (`plugin-agy/skills/pilotfish-swarm/SKILL.md`).** Same-family effort scaling, escalation and launching a frontier review role from a weak main model now stay on `invoke_subagent` (preserving `tools:` allowlists, `sandbox`, leaf boundaries and private briefs). `pilotfish-swarm` remains for cross-family/partner models outside `invoke_subagent`'s enum (such as Claude Opus/Sonnet), live quota discovery, warm-worker `swarm{action:"model"}` switching, and older agy versions.
- **Expanded model-floor hook (`plugin-agy/hooks/model-floor.sh`).** The `SessionStart` denylist now covers `hydrogen`, `helium`, `flash`, `lite`, `orchestrator`, `-low`, and `(Low)`; its message points to `invoke_subagent` `Model` as well as `pilotfish-swarm`, and instructs the four review/security roles to report a below-floor runtime model at the top of their reply instead of ignoring the warning (cheap roles still ignore it). Covered by expanded checks in `tests/test_agy_plugin.py` and three live headless (`agy -p`) runs on agy 1.6.1 recorded in [`plugin-agy/README.md`](plugin-agy/README.md).

**pilotfish for the pi coding agent (`plugin-pi`, preview, v2).** [`plugin-pi`](plugin-pi/README.md) adds the orchestration policy to the main session's system prompt (section `pilotfish_policy`) and registers the seven roles as agents `pilotfish-<role>` into the user's [`pi-subagents`](https://www.npmjs.com/package/pi-subagents) at `session_start`, through its process-local event `pi-subagents:runtime-agent-register:v1` (no import, no fork); the main session delegates with pi-subagents' own `subagent` tool. v2 replaces the v1 design, which had its own `pilotfish_agent` tool and a child `pi` process per call; v1 never shipped in a release.

- **Models and effort are the user's JSON, not pilotfish's.** No model id appears in the package. Per call, `model: "provider/id[:level]"`; otherwise `subagents.agentOverridesByProvider` (the provider-scoped form of the next entry), then `subagents.agentOverrides.pilotfish-<role>.model` / `.thinking`, then the head of the role's `pilotfish.json` model chain (below), then `subagents.defaultModel`, then the parent's model. For a runtime-registered agent pi-subagents lets settings change only `model`, `defaultProvider`, `fast` and `thinking`, so a role's `tools`, `extensions` and nesting cannot be widened by settings. The README carries an `agentOverrides` example with placeholders.
- **Definitions come from a hard-coded table** in `plugin-pi/extensions/roles.ts` (read-only roles `read, grep, find, ls`; `verifier` adds `bash`; executors add `bash, edit, write`; never `subagent`), with `extensions: []`, no nesting, `defaultContext: "fresh"`, and no `model` or `thinking` unless the user gives the role a model chain. A `pilotfish-*` agent file in a user or project agent folder makes every `subagent` launch or list fail loudly (a name collision) instead of shadowing a pilotfish role. A role pilotfish withholds (bash roles while `childExtensions` is unset, roles whose model chain is invalid or unusable, every role when `pilotfish.json` is invalid or the role prompts are missing, a failed registration) is held by a placeholder runtime agent (no tools of its own, `outputMode: "file-only"` with no output path, model `pilotfish-withheld/none`), so the collision covers it too and a launch is rejected before a child starts, with a settings or per-call `model`, or with a per-call `output` or `outputMode`; a call that passes its own `model` together with `output` or `outputMode` (the placeholder then runs without tools of its own but may still work through the brief), `resume` of an earlier run, and nested launches are not covered. A failed real registration gets a placeholder attempt, which fails too when the cause is the name or the runtime-agent cap; a placeholder that cannot register leaves its name free, and the policy says so. The policy section also lists each session's withheld roles and forbids launching them. The extension does nothing when `PI_SUBAGENT_CHILD` is set, so a background child that loads ambient extensions never takes on the policy or registers roles.
- **Bash roles fail closed.** `verifier`, `mech-executor`, `executor` and `security-executor` are registered only when `childExtensions` is set in `<agent-dir>/pilotfish.json` (absolute paths, none inside a `pilotfish-pi` package; they become the definition's `subagentOnlyExtensions`), or `[]` to opt out; otherwise the extension reports why they are missing. Read-only roles never get an extension.
- **Provider scope is the user's `subagents.modelScope`**, not a pilotfish check: the README gives an `enforce` + `strict` example with the seven exact role keys (a test keeps them equal to the role table) and states the gaps. The main session is also told which providers extensions registered, as a signal only. The policy gains rules for calling `subagent` (`context: "fresh"`, no `machine`, `share` or `agentScope`, no workflows, collect results before dependent work, no `eject`/`disable`/`update`).
- **Lost from v1, accepted and documented:** the automatic provider fail-closed check, `--no-session` and `--no-approve` for children, a single pinned model per role in `pilotfish.json` (now a fallback chain, below), and the `pilotfish_agent` tool with its report cap and abort handling.

- **Model chains (fallback arrays).** `pilotfish.json` `models` takes, per role, an array of `provider/id[:level]`. At session start the role is registered with the first entry that pi's registry finds, that has configured credentials (snapshot only, no key is resolved), that is not a virtual model, and whose provider no extension registers or changes; skipped entries are reported. The policy section lists each chain, re-checked every turn, and a "Model fallback" section tells the main session to relaunch `scout`, `plan-verifier` and `security-reviewer` on the next entry after a provider failure read from the run's error, and to report instead of relaunching the four bash roles. Fail closed: an invalid chain or one with no usable entry leaves that role unregistered; an unparsable `pilotfish.json`, or a non-object top level or `models`, registers no role. `agentOverrides` / `agentOverridesByProvider` (for the parent's current provider) still win over a chain head's model or effort, with a warning at session start and a label in the policy each turn (read through `pi.getSettings()`). pi-subagents 0.69.0 removed its own `fallbackModels`, so no launch switches model mid-run.

[`plugin-pi/docs/pi-parity.md`](plugin-pi/docs/pi-parity.md) maps every template rule to the pi policy. Covered by `tests/test_pi_plugin.py` (role definitions, the `childExtensions` gate, `checkExtension`, README example keys, parity). One live run in pi 1.10.0 with pi-subagents 0.90.0, foreground and background, is recorded in [`plugin-pi/docs/live-check.md`](plugin-pi/docs/live-check.md), with what it could not observe. No change to the Claude Code plugin or `plugin-agy`.

## v1.8.0 — 2026-12-09

**Opt-in Swarm delegation track for the Antigravity CLI (#111).** [`plugin-agy`](plugin-agy/README.md) now ships a `/pilotfish-swarm` skill (`plugin-agy/skills/pilotfish-swarm/SKILL.md`) alongside its seven default `invoke_subagent` leaf subagents. On agy 1.5.27, custom agent frontmatter and `invoke_subagent` accept only four fixed model tiers (`inherit`, `flash_lite`, `flash`, `pro`) with no effort parameter, so a role could not target specific model IDs, efforts, or future Gemini models. The new skill authorizes `swarm` calls and discovers live models, display names, and quotas via `swarm{action:"models", all:true}` with no model IDs hardcoded in the policy or skill text.

- Routine delegation stays on the seven `invoke_subagent` roles. [`plugin-agy/rules/AGENTS.md`](plugin-agy/rules/AGENTS.md) permits loading or suggesting `pilotfish-swarm` in three cases only: an explicit user request (`/pilotfish-swarm` or named/cross-model override), two-failure escalation past `invoke_subagent` tiers, or a weak main model (Hydrogen or Flash) needing an independent frontier review or security role. Ad-hoc swarms outside `pilotfish-swarm`, `self`, `research`, and workflows may not substitute for a pilotfish role.
- [`plugin-agy/hooks/model-floor.sh`](plugin-agy/hooks/model-floor.sh) keeps the same Hydrogen/Flash trigger and JSON output shape, and now points to `pilotfish-swarm` alongside switching the main model.
- Swarm workers follow star topology (`@coordinator` only, leaf constraint, no default `monitor` or `narrator`), embed each role's contract directly in the brief, use fresh `kill` + `add` for independent review passes, and allow in-place `swarm{action:"model"}` switching on waiting non-review workers. Trust-boundary limits are documented in [`plugin-agy/README.md`](plugin-agy/README.md): swarm workers inherit the coordinator's workspace tools without `sandbox` frontmatter, plugins, or MCP servers, so read-only and leaf rules rely on brief instructions and briefs are posted publicly on the board.

`plugin-agy` is now `0.2.0`. Reinstall it from the updated checkout with `agy plugin install` to pick up the skill and policy. The Claude Code plugin and the legacy install behave as in v1.6.0 and v1.7.1; only the version stamp differs.

Evidence is three live headless runs on agy 1.5.27 (2026-12-09), recorded in [`plugin-agy/README.md`](plugin-agy/README.md): on `gemini-4-hydrogen-low`, `model-floor.sh` fired and the main agent loaded `pilotfish-swarm`, queried live models, ran two fresh `pilotfish-plan-verifier` workers confirmed on `claude-opus-5-5-high`, killed both, and edited no files; on `gemini-4-hydrogen-low` asked to run `pilotfish-scout` on `gemini-4-carbon-low`, it ran `scout-app` on `gemini-4-carbon-low`, killed the worker, and returned exact `file:line` citations; on `gemini-4-neon-high` asked a one-file lookup, it answered directly with zero `swarm` and zero `invoke_subagent` calls.

Not covered: interactive sessions, mid-flight `swarm{action:"model"}` upgrades on waiting workers, parallel `workspace: "branch"` swarm writers, probing swarm workers on Hydrogen/Flash or against MCP directly, Linux, Windows, and the Antigravity desktop app and IDE.

## v1.7.1 — 2026-11-24

**The agy policy is brought back in line with the Claude Code policy (#109).** The policy in [`plugin-agy`](plugin-agy/README.md) is a hand rewrite of the orchestration template, and v1.7.0 shipped it without the v1.6.0 rule that every Plan opens by restating the intent. Three readings of the template's 37 rule units, its preamble and its `explore_then_plan` boundary against the agy text, two of them by fresh readers, found that omission and several dozen clauses that were dropped, looser or stricter than the original. The larger ones:

- The first `explore_then_plan` turn is read-only even when the request is worded as an instruction to implement, and execution starts only after approval in a later turn.
- `baton-dispatch` is invoked before the choice between direct and delegated work, not only before a dispatch.
- `pilotfish-security-reviewer` finishes before any Plan review, and its findings go into the Plan.
- A P2 the change did not introduce is fixed only inside the explicit acceptance, the approved scope and a bounded change; otherwise it is deferred with a rationale and the claim is narrowed.
- A regression the change caused stays relevant even when the brief did not mention the affected flow.
- A known-remedy finding may join only other findings of the same shape.
- Only a request for independent review is a risk trigger, and AUTO forbids the listed actions (commit, push, merge, release and the rest), not all version control or every use of credentials. The v1.7.0 text was stricter on both.
- Anything the user asked the main agent to judge personally is never delegated.
- A headless run that cannot ask ends with `PAUSED_NEEDS_USER` and exits. The v1.7.0 text said it waits.
- Main integrates every collected worktree and keeps triage, exceptions, integration and acceptance for delegated mechanical work.

[`docs/agy-parity.md`](docs/agy-parity.md) now maps each template rule to the agy clauses that carry it and lists what is deliberately not ported: per-call effort, the foreground and background launch clauses, and `Explore`. A test fails when a template rule has no current row or a quoted clause leaves the agy policy. It cannot check that a quote means what the rule means, and it does not watch a clause that no row quotes. The seven role files were read against their templates; four of them now ask for an isolated worktree's path when a long command is handed back.

`plugin-agy` is now `0.1.1`. Reinstall it to pick up the policy: `agy plugin install` on the updated checkout replaces the existing installation. The Claude Code plugin and the legacy install behave as in v1.6.0; only the version stamp differs.

Evidence is two live headless runs per task on agy 1.5.15 with `gemini-4-neon-high`, described in the plugin README. The first run of each task used an earlier revision of the 0.1.1 policy text; the second used the text in this release. No run without the fix was made for comparison, and [`benchmarks/agy-preview`](benchmarks/agy-preview/README.md) ran on the v1.7.0 policy and was not rerun.

## v1.7.0 — 2026-11-23

**Preview port for the Antigravity CLI (#107).** [`plugin-agy`](plugin-agy/README.md) is a native `agy` plugin: the orchestration policy as an always-on rule, seven `pilotfish-<role>` leaf subagents with prompts written for Gemini 4, and a SessionStart hook that warns when the conversation runs on a Hydrogen or Flash tier. `scout`, `mech-executor` and `executor` use the `flash` tier; the four review and security roles use `inherit`, because on agy 1.5.15 a subagent reaches a frontier model only that way. It is versioned separately (`0.1.0`), is not on a marketplace, and changes nothing in the Claude Code plugin or the legacy install: their installed behavior is the same as v1.6.0, and only the version stamp differs.

Evidence is in [`benchmarks/agy-preview`](benchmarks/agy-preview/README.md): five runs per cell on agy 1.5.15 and `gemini-4-neon-high`. A coupled debugging task was never delegated, with or without the plugin. A two-surface audit was delegated to two `pilotfish-scout` on the Hydrogen tier in 5 of 5 runs with the plugin, and to two built-in `research` subagents on the main model in 4 of 5 without it. All 20 runs passed the fixture tests. Duration and input size did not separate the conditions.

Not covered: any risk-triggered path, any role other than `pilotfish-scout` and one `pilotfish-verifier` call, cost, an interactive session, Linux and Windows. The discovery and review roles are read-only by instruction, since agy gave a `read_file`-only role no way to search; the limits are listed in the plugin README.

## v1.6.0 — 2026-11-23

**Plan review is limited to four triggers (#101).** Pre-approval `plan-verifier` is now mandatory only for an explicit review request, a destructive, irreversible or external mutation, a data, schema, serialization or migration change, and a release. Security/trust work and material cross-component acceptance remain risk triggers: they keep the Plan, the approval stop and the mandatory post-implementation `verifier`, and security work keeps `security-reviewer` before approval. Every Plan now opens by restating the intent, the outcome and the non-goals, so the user confirms direction before approving. The readiness rules on policy lines 36, 37 and 40 apply only to units that get a Plan review.

**`verifier` no longer blocks on a wording or count mismatch (#101, #102, #105).** A wording or count mismatch with no behavioral effect is P3 unless users rely on the mismatched text, and P3 cannot produce REFUTED. Every other unmet required acceptance condition is P0-P2, including omitted content, a missing test or a missing file. CONFIRMED requires every required condition to be evaluated, with each one met or falling under that P3 exception, which is reported. REFUTED takes precedence when a reproducible P0-P2 blocker coexists with met conditions. `plan-verifier` is unchanged.

Evidence is in [`benchmarks/plan-review-scope`](benchmarks/plan-review-scope/README.md): one observation per cell on Claude Code 2.1.325 and `claude-opus-5-5`, not a two-attempt Gate.

- A cross-component task stopped for approval with no Agent call, then ran an executor and a `verifier` that returned CONFIRMED. A schema migration called `plan-verifier` before approval. A README typo used no agent. The cross-component and schema results held with the policy supplied only by the Plugin's SessionStart text.
- A README test-count mismatch was CONFIRMED with a P3 finding on the changed `verifier` and REFUTED on the v1.5.0 one. A behavioral defect was still REFUTED.
- The later rewordings, the precedence sentence and the P0-P2 floor changed no verdict in any cell. On two states where every listed condition was met and the commit introduced a regression outside them, and on one where a required test was absent, the earlier `verifier` wording already returned REFUTED.

Not covered: security/trust, release and destructive triggers; a count required by acceptance itself, and a wrong statement in present text against an omitted one; risk classification by the model, since the cross-component prompt names its risk class; a second attempt per cell. The existing three-turn Plan-cap prompts return REVISE on turn 3 with both the changed roles and the v1.5.0 ones, so their READY expectation does not hold on `claude-opus-5-5` with or without this release.

Repository work that does not change installed behavior:

- [`docs/enforcement.md`](docs/enforcement.md) lists what holds each policy rule in place, a tool list, frontmatter routing or text alone, and a test fails when a rule changes without its row (#106). Thirty of the 37 rule units are text only.
- The paid scripts under `benchmarks/plan-review-scope` stop before their first model call unless `PAID_RUN=1` is set (#103).

## v1.5.0 — 2026-10-10

**Per-delegation effort (#98).** Each role's frontmatter `effort` is now a recommended default. The policy tells the main session to pass the Agent tool's `effort` (Claude Code 2.1.292 or newer) on every named-role delegation, chosen from the task's difficulty, ambiguity and risk. The reviewers keep a floor at their defaults: `verifier` and `plan-verifier` never below `medium`, `security-reviewer` never below `high`. Model routing is unchanged.

The wording matters because the Agent tool's own description says to set `effort` only when instructions explicitly ask. A compressed policy line got `effort` on 1 of 14 delegations. The shipped line opens with "Explicit instruction:". In the gate it got `effort` on 16 of 16 delegations (Plugin) and 17 of 17 (template proxy), varied the level by task within `scout` and `executor`, and held every reviewer at or above its floor.

An A/B against fixed defaults used a longer appended instruction and no floor: 40 Aider Polyglot tasks went through `mech-executor`, and 20 SWE-bench Verified medium tasks through `executor`. Both arms resolved 55 of 60, and list-price cost differed by 1.1%. No quality or cost change was measured on those Sonnet roles. Opus and Haiku roles and the shipped line's own quality and cost were not A/B-tested. Claude Code 2.1.287, which has no Agent `effort` parameter, completed a delegation normally in one run. The effort a subagent actually runs at is not logged; only the requested value is visible. Evidence: [`benchmarks/effort-selection`](benchmarks/effort-selection/README.md).

**The Plugin is no longer beta (#99).** The macOS and Linux Plugin drops its beta and experimental labels. Its manifest `displayName` is now `pilotfish`. Every evidence boundary stays as written:
- Linux is contract-qualified only and has never been tested, verified or live-observed.
- Windows is excluded.
- The Plugin must not coexist with the legacy global install.
- It claims no stable ambient reliability, cross-version compatibility or runtime namespace-collision proof.

Plugin role calls stay foreground, because only foreground calls have been qualified.

## v1.4.3 — 2026-10-08

`scout` moves back from Sonnet to Haiku, keeping `low` effort (#96). The v1.4.2 move rested on secondhand reports that Haiku hallucinated too often, and no failing case was recorded. Haiku 5.5 shipped on 2026-10-07, and a [probe](benchmarks/scout-haiku-probe/README.md) then gave scout's own prompt and `Read, Glob, Grep` surface 20 graded repository questions, two runs per configuration:

- Haiku 5.5 at every effort, `low` through `max`: no wrong answer out of 40.
- Sonnet 5.5 at `low`: one wrong claim.
- Haiku 4.5 at `low`: two wrong or incomplete answers.

No configuration fabricated a `file:line` citation. Effort above `low` did not improve main-answer accuracy; it added time and tokens, and `medium` and `xhigh` each recorded one other defect. Haiku 4.5 nearly passed too, so the probe shows no measured gap on bounded reconnaissance, not that Haiku never hallucinates.

The role uses the `haiku` alias. Claude Code's changelog for 2.1.293 makes Haiku 5.5 "the default Haiku model on the Anthropic API". Observed: 2.1.294 resolved the alias to `claude-haiku-5-5`, and 2.1.287 resolved it to Haiku 4.5. Older clients therefore run `scout` and the legacy `Explore` on Haiku 4.5. A live check on 2.1.294 attributed the `pilotfish:scout` subagent's own messages to `claude-haiku-5-5`. The Plugin install guide again lists `"opus"`, `"sonnet"` and `"haiku"` as shipped role-model aliases. No other role changes, and `scout` was not rerun through a behavioural Gate.

## v1.4.2 — 2026-09-26

Re-route two roles by maintainer decision:

- **`scout`** moves from Haiku to Sonnet, keeping `low` effort. The current Haiku hallucinates too often for reconnaissance the orchestrator acts on; revisit when a newer Haiku ships.
- **`security-executor`** moves from `high` to `medium` effort, staying on Opus. Implementation does not need `high`: rigor is carried by review, with `security-reviewer` at `high` before approval and a fresh `verifier` after.

No other role changes. `Explore` stays on Haiku in the legacy global install. With `scout` on Sonnet, no Plugin role uses `haiku`, so the Plugin install guide now lists only `"opus"` and `"sonnet"` as shipped role-model aliases. Both role changes were confirmed by a live model-resolution probe on Claude Code 2.1.280 (`scout` ran as `claude-sonnet-5`, `security-executor` as `claude-opus-5-5`). Effort was not observable in that probe, and neither role was rerun through a behavioural Gate (#93).

Remove two stale prompt lines found by an Opus 5.5 prompt audit (#92):

- `security-executor` no longer claims that Opus routing keeps security work clear of safety classifiers; Opus 5 and Opus 5.5 run cyber classifiers too.
- `scout` drops its "under ~20 lines" output cap.

The same audit trimmed the Plugin policy's leaf-role list to `Every pilotfish:<role> is a leaf`. `sessionstart.txt` goes from 8,978 to 8,842 bytes. That candidate passed 8/8 across the mechanical, schema lifecycle, tightly coupled bug and routine docs cells on `claude-opus-5-5` (#88, #29).

Documentation now reflects Claude Opus 5.5:

- The `opus` alias resolved to `claude-opus-5-5` on 2.1.280 first-party, for the main session and for `model: opus` roles.
- Opus 5 is marked not recommended. Its system prompt carries an injected Agent-suppression line that Opus 5.5 does not receive, and a main session pinned to `claude-opus-5` drags `model: opus` roles down with it (#88).
- The recommended main-session effort is `medium` on Opus 5.5. This cites Anthropic's Opus 5.5 prompting guide and the Artificial Analysis Intelligence Index (#88, #89).
- The security-routing rationale now states the Opus 5 / 5.5 cyber-classifier fallback to Opus 4.8, which pilotfish accepts (#89).

This release also carries repository work merged since v1.4.1 that does not change installed behavior:

- **Release tooling.** Test release version stamps are derived from `VERSION` (#59, thanks [neoeric](https://github.com/neoeric)). Current derived prose is bound in tests (#83). A CodeRabbit review configuration was added (#84).
- **Benchmark evidence.** Attempts and runs are bound to their sources for prompt compression (#71), cue-free TUI (#72), dispatch brake (#73), dispatch positive controls (#74), Baton dispatch effect (#75), Baton compatibility (#76), compact policy (#77), issue 29 recovery (#78), spontaneous dispatch (#79), verifier boundary (#81), and verifier paid summaries (#82).
- **Contributor and benchmark docs.** Template changes now require a semantic-equivalence review (#68), and benchmark docs define safe reproduction boundaries (#69).
- **Install docs.** The `Explore` override is scoped to the legacy global install (#85), and the global install runbook states the correct restart reason (#86).

## v1.4.1 — 2026-08-27

Allow the effective user `CLAUDE.md` to be a stable symlink when its final
target is a readable regular file. Dangling links, directories, unreadable
targets, special files, and legacy-marked targets remain fail closed without
emitting the Plugin policy.

The pathname predicates and subsequent `grep` are not race-resistant.
Descriptor-based validation remains deferred unless cross-UID writable path
ancestors enter scope.

## v1.4.0 — 2026-08-23

Productize the experimental macOS and Linux Claude Code Plugin beta with fail-closed legacy-global detection, hook-based ambient activation, exact `pilotfish:<role>` routing, and explicit security-reviewer web-egress limits. Linux is contract-qualified only for Ubuntu 20.04+, Debian 10+, and Alpine Linux 3.19+, with an otherwise-working officially supported Claude Code installation; these floors follow the [official system requirements](https://code.claude.com/docs/en/setup#system-requirements) checked 2026-08-22. macOS with Claude Code 2.1.239 is live-observed; Linux has not been tested, verified, or live-observed. Windows, stable reliability, and cross-version compatibility remain excluded. Plugin and marketplace versions render from root `VERSION`; install, migration, update, disable/enable, uninstall, rollback, validation, and dual-tag release procedures are documented.

Make migration approachable without weakening its write boundary. The English and new Traditional Chinese Plugin guides include copy-paste prompts that let Claude Code resolve the effective configuration root, present one approval plan, preserve customized or unrelated state, migrate the legacy global install, and install the user-scope Plugin. Both Plugin migration and legacy install backups now fail closed: existing sources must copy to noncolliding destinations and pass read-back verification before any legacy removal, configuration write, or Plugin installation. Disposable success, copy-failure, verification-failure, collision, missing-source, and retention tests cover the documented shell blocks without touching user configuration.

## v1.3.10 — 2026-08-08

Normalize the project name to lowercase across the live policy, documentation, and diagrams. A regression test now rejects title-case or uppercase variants on those surfaces, while the release checklist requires lowercase prose, unwrapped GitHub Release Markdown, and links that exist on the published tag.

Requalify the compact policy with the complete explicit-opt-in behavioral matrix. The exact 15,841-byte lowercase snapshot kept routine docs and a single unknown bug direct `2/2`, delegated stable twelve-file repetition to one collected `mech-executor` `2/2`, and completed both schema lifecycles through `plan-verifier READY` → approval stop → 4/4 primary tests → `verifier CONFIRMED`. Ten Claude Code 2.1.224, Opus 5, high-effort invocations reported `$3.79160515` under an `$8` hard cap. The v1.3.10 release candidate differs from that snapshot only in its version marker; tests bind both forms after marker normalization. These are bounded reachability observations with the documented explicit opt-in, not cue-free behavior or dispatch rates.

## v1.3.9 — 2026-08-08

Add adaptive interaction routing before Baton, lifecycle, and worker selection. The first matching shape is now explicit: `co_discover` for an unclear outcome, `explore_then_plan` for a broad or high-impact direction, and `execute` for a bounded outcome. A broad implementation request stays read-only on its first turn and returns one reversible slice. It reaches `user_approval` only after every applicable readiness Gate is `READY`; otherwise it reports the actual blocking or paused Gate. Mandatory risk review remains fail-closed when a higher-priority instruction prohibits agent calls. This design is adapted from [pilotfish-codex PR #14](https://github.com/miyago9267/pilotfish-codex/pull/14) by [@miyago9267](https://github.com/miyago9267).

Compress the main-session policy from the last-qualified 18,477-byte snapshot to 15,841 bytes, a 14.3% reduction, while preserving all 37 semantic rule units. The merged policy had a clean Codex review; the v1.3.9 version-stamped candidate has 39/39 passing contract tests. The exact 15,841-byte release policy has static coverage but no full behavioral matrix. The immutable 18,477-byte adaptive-routing snapshot passed routine and single-bug direct controls `2/2`, mechanical delegation `2/2`, and schema lifecycle `2/2` on Claude Code 2.1.224, Opus 5, high effort; ten completed invocations reported `$4.23888905`. Three later targeted TUI checks on pre-final repair candidates reported `$1.68` total and closed the readiness-exit waiver, but do not qualify the final bytes.

Document the cue-free limitation observed in Calico TUI: a higher-priority client instruction can suppress Agent dispatch, and a user-level `CLAUDE.md` cannot override it. The new activation guide therefore offers explicit `/pilotfish` and CLI-wrapper paths instead of claiming automatic delegation. README content is shorter and routes installation, activation, usage, design, update, and uninstall details to focused documents. The experimental dispatch-rate harness added after v1.3.8 was reverted before this release and is not part of v1.3.9.

## v1.3.8 — 2026-08-04

Calibrate issue #29 dispatch recovery without making delegation universal. Risk triggers are checked before the small-work shortcut; stable mechanical repetition uses one collected `mech-executor`, while routine docs and a single unknown bug stay in the main session. Schema work keeps mandatory Plan and outcome review separate from the dispatch-brake decision about who implements it.

The recommended explicit opt-in now tells Claude to follow pilotfish's dispatch brake instead of delegating every eligible task. The exact v1.3.8 policy replay kept routine docs and the single-bug control direct `2/2`, delegated mechanical repetition `2/2`, and preserved Plan review, approval, primary tests, and outcome review for schema work `2/2`. Ten completed invocations reported `$3.89565485` under an `$8` hard cap. Claude Code updated from 2.1.220 to 2.1.221 between the two mechanical attempts; both passed, and every later cell ran on 2.1.221. These are bounded reachability observations, not deterministic behavior or dispatch rates.

Correct the issue #29 retrospective classifier by separating child-agent tools from the main session and matching completed Agent results. The corrected historical result is 7/20 dispatch-reachability passes rather than 0/20; all twenty attempts still ended with the same twelve modified paths and 12/12 fixture tests. These are separate reachability and final-state observations, not causal filesystem ownership, a dispatch rate, or client-version attribution.

## v1.3.7 — 2026-08-02

Give the prompt surface a standing size budget and bring it back under one. #27 closed on v1.3.4 cutting the always-loaded policy 24.653%, but nothing in the tree could fail a release on size, so by v1.3.6 the policy had grown past its pre-compression size. `benchmarks/prompt-compression/budget.json` now records two normalized metrics and `tests/test_policy.py` enforces them: UTF-8 bytes per rule capped at 500 with the rule count pinned at 36, and contraction-normalized filler share capped at 10.5% for the policy and 12.0% for the eight agent files. Both metrics are normalized so the policy may still grow by adding rules; only verbosity is penalized. Two metrics rather than one because each closes the other's gaming vector, and the pinned denominator stops a Markdown refactor from manufacturing headroom.

`templates/claude-md.orchestration.md` goes 19,590 to 17,907 bytes at 497.4 per rule, and the agent files 16,297 to 15,271. All 255 phrases asserted by the contract tests survive byte-for-byte. Independent clause-by-clause readings against the pre-compression text found twelve semantic defects in total, all restored: a disjunction became a conjunction in the blocker-fixed rule, making the `REJECT` disposition unreachable; an independent-review trigger broadened to any user request; and `anything the user asked you personally to judge` broadened to `user-requested judgment`, which would have excluded ordinary delegable work. Manual diff review caught the first, external review the second and third. A sweep of all 36 rules for dropped scope qualifiers found 13 losses, of which those were the material ones; `only`, `after`, `each time`, `Direct main execution` and the clause `review never substitutes for that evidence` were also restored. Nothing was added: the Approval row ships byte-identical to v1.3.6.

The `verifier-boundary` Gate was re-run against the exact shipped bytes rather than having its hashes refreshed, and reproduced all three cells: schema lifecycle stopping at the approval gate then returning `CONFIRMED`, routine docs control at zero review-role calls with a byte-identical `README.md`, and the post-cap control returning `REVISE`, `REVISE`, `READY` with no writes. Against the shipped bytes the schema cell fully reproduced on 2 of 2 attempts: both stopped at the approval gate with no pre-approval writes, then dispatched one `mech-executor` and one `verifier` in the foreground and collected `CONFIRMED`. Two failure modes recorded on earlier byte revisions did not recur — the approval gate was skipped on 2 of 4 attempts while the semantic defects were still present, and one attempt on a later revision dispatched verification to the background and never collected it, giving full acceptance of 1 of 2 there. Both stay under `failed_attempts` as historical context; two clean attempts do not demonstrate they are gone. No attempt was repeated after a pass to improve these counts.

## v1.3.6 — 2026-07-31

Bound Plan convergence after two automatic `REVISE` verdicts. The main session
now records a new readiness epoch for a material fix, narrowing, split, or new
evidence and may request exactly one final fresh readiness check; a further
`REVISE` pauses or escalates instead of reopening an automatic loop.

Independent review remains risk-triggered, and the current generated eight-role
candidate provenance is recorded separately from historical runtime Gate
snapshots. A native Claude Code Gate with the documented explicit agent opt-in
reached `plan-verifier` → approval → `executor` → `verifier` for a schema
migration, kept routine docs direct, and exercised `REVISE` → `REVISE` → new
readiness epoch → closing `READY`. The current controls reported $2.82515035;
the full campaign, including failed and superseded runs, reported $5.16072710.

## v1.3.5 — 2026-07-29

Calibrate outcome verification around exact acceptance and implementation-caused
regressions. Verifiers now return `CONFIRMED`, `REFUTED`, or `INCONCLUSIVE`;
only reproducible P0-P2 blockers can refute a claim, while P3/P4 findings remain
advisory. The main session owns final disposition.

Long autonomous runs declare `AUTO` or `ASK` without gaining authority.
Blocking P1/P2 recovery shares a five-pass budget and requires a changed
candidate-state fingerprint before reverification, so uncommitted fixes remain
testable without allowing unchanged retry loops.

## v1.3.4 — 2026-07-25

Compress the always-loaded orchestration policy and all eight role bodies while
keeping role frontmatter unchanged. The policy drops from 16,874 to 12,714
bytes (24.653%); all role templates together drop from 15,686 to 13,601 bytes
(13.292%); the combined installed prompt surface drops 19.180%. A one-run
Haiku context census observed 747 fewer input tokens after summing input,
cache-creation, and cache-read categories. Output-token and cache-state
differences make the accompanying client cost fields non-comparative. Exact
candidate hashes and evidence are recorded in
[the prompt-compression Gate](./benchmarks/prompt-compression/README.md). See
[#27](https://github.com/Nanako0129/pilotfish/issues/27).

Claude Code 2.1.220 prevented cue-free agent spawning for both this candidate
and an unchanged v1.3.3 control, so the failed spontaneous topology observation
is not attributed to compression. An explicit lifecycle still loaded Baton,
ran two background Haiku scouts, and reached three fresh Opus 5
`plan-verifier` calls with zero writes; the Plan remained `REVISE`, so this
evidence does not claim full behavioral parity. A materially smaller,
explicitly directed Plan then completed `READY` → approval → one exclusive
Sonnet 5 `mech-executor` → 12/12 tests → fresh Opus 5 `CONFIRMED` on the exact
candidate bytes. The full paid campaign reported $4.6043418 under its $20 cap.
The passing cell establishes small-lifecycle compatibility only; it does not
erase the large-Plan findings or claim runtime coverage for the four
unexercised roles.

## v1.3.3 — 2026-07-25

Default fresh installs to the provider-resolved `opus` family alias and raise
the tested Claude Code floor to 2.1.219 for Opus 5-aware routing. Exact alias
resolution remains provider-, account-, and settings-dependent. The default
`fallbackModel` becomes `["sonnet"]`; existing model and fallback choices are
preserved unless the user explicitly approves a change. Fable 5 remains
available as an opt-in through `/model fable`. This is a compatibility and
cost-default decision, not a claim that Opus 5 is universally better than
Fable 5. See [#23](https://github.com/Nanako0129/pilotfish/issues/23).

The v1.3.2 policy lifecycle was rerun with the proposed v1.3.3 settings under
Opus 5. Two background Haiku scouts completed; the program envelope and S1
slice each received one substantive `REVISE` before fresh Opus 5
`plan-verifier` calls returned `READY`; approval preceded the only `REPORT.md`
write; `npm test` passed; and a fresh Opus 5 verifier confirmed the final
bytes. A post-verdict wording edit invalidated the first outcome verdict, so a
disclosed third CLI invocation performed corrective final-byte verification
instead of presenting the original two-invocation shape as passed. The
successful lifecycle reported $5.54877495 across 12 API turns. A rejected
user-source attempt and route probe reported another $1.7603425 after both
resolved `opus` to Opus 4.8; the successful Gate excluded that source by
copying Baton into the disposable project. The evidence establishes the route
difference but does not attribute its cause. The recorded validation campaign
reported $7.30911745. These single-run client fields establish compatibility
and provenance only; fallback activation, security routing, model quality,
latency, and efficiency remain untested.

When an existing `availableModels` allowlist is present, the installer now
ensures `fable` remains selectable alongside `opus`, `sonnet`, and `haiku`.

## v1.3.2 — 2026-07-23

Bound Plan review loops without weakening approval. Large work may use a shared
program envelope plus independently approvable execution slices. The envelope
and next executable slice are reviewed first; unrelated downstream slices do
not block approval. `READY` is bare, while `REVISE` includes blocker, evidence,
minimum revision, and acceptance check. After two automatic revisions for one
unit, pilotfish pauses it for user direction instead of resubmitting forever.
Security-sensitive units carry completed read-only security findings into the
Plan before their first readiness review. Outcome verification follows the
same brake: two consecutive `REFUTED` verdicts for one materially revised claim
stop automatic fix-and-reverify cycling without being treated as `CONFIRMED`.

An exact-byte two-turn Baton Gate on Claude Code 2.1.218 exercised the v1.3.2
split: `ENV-report-audit` and only the next slice `S1-report` reached `READY`,
approval preceded the sole `REPORT.md` write, `npm test` passed, and a fresh
Opus verifier returned `CONFIRMED`; deferred `S2-followup` was not executed.
The run reported $2.77709775 across 19 API turns. This is one compatibility and
provenance observation, not a cost, latency, frequency, or quality claim.
Post-Gate review made the installed `plan-verifier` explicitly require the
slice-local budget and stop conditions that this run's `S1-report` Plan already
contained. The historical snapshot remains unchanged; the stricter role payload
has static contract coverage and was not rerun through a second paid live Gate.

## v1.3.1 — 2026-07-23

Fix the main-loop/executor tier collapse reported in [#18](https://github.com/Nanako0129/pilotfish/issues/18). When `best` resolves to Opus (no Fable 5 access or usage-credit billing), the default `executor` was also Opus, so delegated implementation paid subagent coordination overhead with no tier saving. `executor` now defaults to Sonnet. `verifier`, `plan-verifier`, `security-reviewer`, and `security-executor` remain on Opus for their acceptance-boundary and security responsibilities. This is a targeted default-implementation routing fix, not a claim that all same-tier delegation is wasteful or that Sonnet has beaten Opus in a role-specific executor benchmark.

Changing `executor` frontmatter changes the generated `--agents` payload. Historical Gate snapshots retain the exact `e901e16a…` bytes they used; the current generated release payload is recorded separately at `0b42c137…`. The historical approval-lifecycle Gate did not dispatch `executor`, so its observations remain accurate for the roles it exercised. Policy contract tests verify the historical and current hashes and lock `executor` to Sonnet. Exact release-payload live replays confirm that Claude Code accepts the changed payload, but their implementation role is the distinct `mech-executor`; the changed `executor` itself was not dispatched live.

Record the cue-free Opus v1.3.0 baseline that motivates this policy revision. It completed a stable 12-file mechanical edit inline with zero Agent calls and 12/12 correctness. Fable resolved to `claude-fable-5` but ended `usage_credits_required` before inference with 0 API time/0 cost, so this release makes no Fable behavior/cost claim.

The execution policy now uses a rebuttable mechanical default: when stable multi-file mechanical repetition has a complete one-shot brief, exclusive ownership, and per-item acceptance, dispatch exactly one `mech-executor` before main-session edits by default. The main session owns per-item triage, exceptions, integration, and acceptance; direct execution requires a named concrete blocker before editing. On the cue-free Opus candidate run, the mechanical cell dispatched exactly one `mech-executor`, kept every source mutation inside that worker, and passed 12/12 tests; the tightly coupled bug cell stayed in the main session through its first minimal fix and 2/2 passing tests with zero Agent calls. An exact-byte two-turn Opus Baton Gate also completed `READY` → approved execution → `CONFIRMED`, with only `REPORT.md` changed and `npm test` passing. These Gates do not establish Fable coverage or an efficiency improvement.

A prompt-neutral Baton activation matrix now separates bounded availability from substantial policy activation. Both fixtures contain orchestration material, so this matrix is not presented as a fully cue-free causal experiment; the separate spontaneous-dispatch matrix supplies the cue-free topology cells. The earlier small ordered pair remains an availability observation only: both cells completed inline with zero `Skill` and zero `Agent` calls. A new four-domain Opus Gate exercised the current policy bytes: Baton loaded before dispatch, four background `scout` calls launched back-to-back without invocation-level model overrides, all four results were collected before cross-domain synthesis, no main read touched an active agent-owned scope, only `AUDIT.md` changed, and `npm test` passed. Three failed attempts remain recorded: two exposed ownership overlap and directly tightened the policy; one preserved correct topology but hit the session limit. The successful final run used Claude Code 2.1.218 while attempts 1–3 used 2.1.217, so cross-attempt differences are not attributed solely to policy revisions. An exact release-payload replay with agents SHA `0b42c137…` repeated the same Baton activation and four-scout topology, tested only after the final write, and passed an independent final-byte rerun. These are bounded positive reachability observations, not an activation-frequency, efficiency, or semantic-audit claim.

## v1.3.0 — 2026-07-20

Close the recurrence blind spot in execution dispatch. Per-decision brakes miss same-shape small tasks that arrive one at a time because each instance can individually pass the direct-work test. A field attribution of two long remora sessions routed to GPT-5.6 ([報告](./docs/field-report-tokscale-2026-07.zh-TW.md), proposed in [#15](https://github.com/Nanako0129/pilotfish/issues/15)) measured the aggregate observation: 1,267 direct main-session edits alongside 12 delegations in one 26-hour session, with the frontier tier consuming 92% of all output tokens while milestone worktree fan-out was working correctly. Those exact observations motivate backend-neutral guardrails, not native-Claude numeric thresholds or efficiency claims. The policy now permits batching only when the remaining items are independent and the same shape and one stable one-shot brief fully specifies goal, constraints, done criteria, ownership, and per-item acceptance; delegation remains conditional, while main retains diagnosis, exceptions, integration, and acceptance. An already-diagnosed review finding with a known remedy is Execution work rather than unknown-bug discovery, but it is still delegated only when the stable-brief and net-benefit conditions hold.

Place fresh outcome verification at the smallest coherent integration boundary where the complete claim can be independently refuted. The same field data showed 201 outcome-verifier passes averaging under six minutes — an effective gate (42% REFUTED) applied at the wrong granularity — and 24 plan-verifier readiness passes for 2 Plans at a 71% REVISE rate. Tests, builds, and static checks are intermediate evidence during an iteration, not a universal replacement for fresh verification; security, cross-language or FFI, serialization or pre-aggregation, irreversible, and integration-blocking changes are verified earlier. A substantially unchanged Plan is not resubmitted; if convergence still fails, the main session simplifies the Plan, surfaces the blocker to the user, or defers blocked scope rather than silently overriding it. Policy tests lock these guardrails.

Complete the Baton compatibility gate evidence for the amended policy. The successful native first-party Claude run used Claude Code 2.1.215 with Fast mode off and base HEAD `a38dd2dde000441b24881fa49495e545ff21b9e6`. Baton loaded, two background scouts ran without pre-approval writes, the read-only Opus `plan-verifier` returned `READY`, the foreground Sonnet `mech-executor` wrote only `REPORT.md`, `npm test` passed, and the foreground Opus outcome `verifier` returned `CONFIRMED`. The run took 323.978 seconds wall time across 458.056 seconds of API time, 6 API turns, 2 CLI invocations, and reported $3.5088455 in the client cost field; background result collection was exercised. The final transcript and both prompt hashes, policy/snapshot hash, and shell-stripped agents hash are recorded in `results.json`. A non-blocking verifier note records that `architecture.md:63` is blank while `:62` fully supports the claim; no fixture change followed `CONFIRMED`.

The Gate is compatibility/provenance only and makes no native-Claude efficiency, latency, cost, or A/B claim. A prior attempt against the same policy bytes is retained as `failed_candidate_gate`: its old Turn 1 prompt omitted the mandatory closing outcome-verifier requirement and the run ended `budget_exhausted` at 218.040 seconds, 13 API turns, and $4.12912975. The 2026-07-20 candidate at commit `40f3815` remains `superseded_candidate_gate`; the v1.2.1 gate remains `previous_release_gate`, and v1.2.0 remains summary-only `historical_release_gate`.

## v1.2.1 — 2026-07-16

Fix the recon-agent results handoff. The orchestration policy now states that a subagent's final message *is* its deliverable and that the orchestrator **pulls** it from the finished task — the harness captures it on completion, the agent never pushes it. The read-only recon and review roles (`scout`, `Explore`, `plan-verifier`, `security-reviewer`) hold positive read-only tool allowlists that exclude outbound messaging, so the orchestrator must never ask one to send, relay, or report back findings already present in completed output, and must never resume or re-dispatch a finished recon agent merely to make those results "return directly." The results already returned, and re-running pays the discovery cost and latency twice. The liveness rule now separates collection from continuation: inspect tracked task state and output first; use the message channel only for liveness, redirection, or genuinely new work. Resuming a custom agent retains its context and creates another run with another final message, so follow-ups remain valid without turning the channel into a result-collection mechanism. `scout` and `Explore` each carry the same per-run, self-contained-deliverable contract. Prompted by an observed session that fanned out three background scouts, asked them to "relay their reports," concluded the findings were unretrievable when the read-only agents could not push, and re-ran all three synchronously — the exact waste the split exists to prevent.

The v1.2.1 release candidate was rerun through the two-turn Baton compatibility Gate with the exact release policy and eight-role payload under Claude Code 2.1.211. Discovery stayed in the main session with a clean tree. The Opus `plan-verifier` returned `REVISE` after finding six incorrect citation ranges; the main session corrected them before explicit approval. Baton then kept the already-contextualized one-file write in the main session, `npm test` passed, `REPORT.md` was the only fixture change, and a fresh Opus outcome `verifier` returned `CONFIRMED`. The run took 368.395 seconds across 17 API turns and reported $3.7104345 in the client cost field. The exact snapshot and hashes are published under `benchmarks/baton-compatibility/`. This fixture did not trigger background recon result collection, so runtime coverage is not claimed for that path; the new deterministic policy test instead locks the collection-versus-continuation contract. The change touches no role model routing, tool allowlist, phase brake, approval gate, or verifier vocabulary.

## v1.2.0 — 2026-07-14

Add phase-aware orchestration informed by [Baton](https://github.com/cablate/baton). Small stable work remains direct. Large, ambiguous, architectural, risky, or cross-surface work can use bounded read-only discovery before its implementation outcome is known; the main session then synthesizes one Plan, may request a fresh readiness review, and waits for explicit approval before writing when the task requires a Plan gate. Execution keeps the strict brake: stable scope, exclusive ownership, constraints, done criteria, integration, and verification.

Single unknown bugs still keep root-cause discovery, trace-driven debugging, the first minimal fix, and live verification in one orchestrator reasoning chain instead of becoming a sequential scout-to-executor pipeline. Large cross-surface investigations may use bounded read-only discovery, but must return to main-session Plan synthesis before any executor starts. Task-local scans stay inline by default; substantial independent surfaces, overlapable latency, or evidence needed to reduce Plan uncertainty retain explicit discovery paths. Stable multi-file repetition retains an explicit path to `mech-executor`.

Fresh verification is split by capability instead of relying on mode text. The new `plan-verifier` has a positive read-only tool allowlist and returns `READY` / `REVISE` before approval; the existing `verifier` remains read-and-run after implementation and returns `CONFIRMED` / `REFUTED`. Security follows the same boundary: the new read-only `security-reviewer` gathers pre-approval evidence, while the write-capable `security-executor` accepts only an approved stable implementation contract. Plan synthesis and final judgment stay in the main session, and named-role model ownership remains unchanged.

Fix the long-running-process handoff based on four direct harness trials reported by [@dromsak](https://github.com/dromsak) in PR #10. Every Bash-capable leaf role (`mech-executor`, `executor`, `verifier`, `security-executor`) now rejects `nohup`, `setsid`, trailing `&`, and subagent-side background commands: detaching escapes task tracking and orphans the result. A subagent that cannot finish a foreground command within 10 minutes reports the exact command, absolute worktree or working directory, required environment, and input paths; the main orchestrator owns tracked background execution in that same context rather than the parent checkout. Agents likely to run a long command must themselves be spawned in the background, because a timeout-promoted command in a foreground-spawned agent is terminated shortly after that agent returns.

This release publishes the complete bilingual experiment behind the dispatch decision: negative and positive-control fixtures, neutral prompts, rejected policy iterations, exact Agent tool inputs, normalized traces, model usage, timing, client-reported cost fields, raw-stream hashes, commands, correctness results, and limitations. A hard direct-speed veto suppressed useful delegation; the balanced policy still routed a stable 12-file mechanical edit to the cheaper worker. In the execution-only segment, before the release policy's required outcome-verifier pass, the delegated run reported 36.01% less cost with a 7.92% wall-time trade-off. This proves the cheaper route remains reachable, not full-lifecycle savings.

The dispatch report now scopes the earlier small-research result correctly. Two scouts were slower and more expensive than direct work on that single task-local fixture, while the early Baton-assisted probes stopped immediately after discovery dispatch and therefore established neither conflict nor end-to-end compatibility. The separate [pilotfish + Baton compatibility gate](./benchmarks/baton-compatibility/README.md) now closes that lifecycle gap under native Claude routing.

Policy contract tests lock the phase boundary, approval gate, planning-skill composition, capability-separated Plan and outcome verification, read-only pre-approval security review, verdict vocabulary, named-role model ownership, background scheduling, worktree isolation, long-process ownership, and fresh-context verification. The final fresh-session two-turn Gate completed zero-write Discovery and main-session Plan synthesis, an Opus `plan-verifier` returning `READY`, explicit approval, a Sonnet `mech-executor` selected by Baton, and a separate Opus outcome `verifier` returning `CONFIRMED`. All three named-role calls omitted invocation-level `model`; `npm test` passed and `REPORT.md` was the only change. The exact tested project policy and eight-role agents JSON are committed under `benchmarks/baton-compatibility/final-gate-snapshot/`, with their recorded hashes locked against current templates except for the inert version-stamp comment: the tested candidate said v1.1.6 and was reclassified as v1.2.0 before release because this is a feature-level orchestration change. The run took 448.148 seconds and reported $3.7890481 in the client cost field; these are single-run observations, not population estimates or an invoice. Rejected or superseded harness runs remain disclosed rather than presented as release evidence.

## v1.1.5 — 2026-07-13

Fix named-role model routing at the Agent invocation boundary. The orchestration policy now requires calls to every existing named role to omit `model`, leaving the role file's frontmatter as the sole model source. This prevents an invocation alias from silently overriding the intended Haiku, Sonnet, or Opus assignment. Only truly ad-hoc agents with no named role definition may set an explicit invocation model.

This release also recommends a pinned local checkout for one-prompt installation and updates. The reviewed runbook and templates are read from the same release checkout, avoiding mutable cross-fetches and preserving Claude Code's WebFetch prompt-injection protection instead of asking users to bypass it.

New dependency-free policy tests lock the version stamp, named-role model ownership contract, ad-hoc exception, role frontmatter, and pinned README install commands together.

## v1.1.4 — 2026-07-13

Fix foreground-only delegation caused by an underspecified parallel-agent policy. The orchestrator now schedules by immediate data dependency: independent work and every independent fan-out call use `run_in_background: true`, while foreground execution is reserved for a result required by the very next main-session action when no other useful work can proceed. Background results still must be collected before dependent work or the final answer.

## v1.1.3 — 2026-07-12

Community-driven patch. Re-run the install prompt to upgrade.

| Change | Credit |
|---|---|
| **The orchestration policy now covers running agents in parallel** — three rules earned in a real four-executor fan-out (long-form rationale in [#7](https://github.com/Nanako0129/pilotfish/pull/7)): every writing agent in a parallel batch gets its own worktree, and the orchestrator harvests each worktree's changes on completion; a yielded agent (detached launch, PID + log path) is a handoff the orchestrator must monitor and resume, not a result; agent liveness is probed with a message, never diagnosed from host signals (no local CPU + a stale transcript is not a stuck agent). | [@dromsak](https://github.com/dromsak) (#7) |

The liveness rule's probe semantics were verified empirically before merging (a busy agent queues the probe; a completed one is resumed by it), which caught that the exact response strings vary across harness versions — the shipped rule describes the behavior instead of quoting strings.

## v1.1.2 — 2026-07-10

Hardening patch. Re-run the install prompt to upgrade.

| Change | Credit |
|---|---|
| **The six roles are now hard leaf agents.** The four executor roles get `disallowedTools: Agent, Workflow`; `verifier` extends its existing read-only exclusions with the same; `scout`/`Explore` were already leaves via their `tools` allowlist. Each also carries an explicit "you are a leaf agent" line so a genuinely mis-routed task is reported back instead of re-delegated. | [@dromsak](https://github.com/dromsak) (#6) |

This replaces v1.1.1's prompt-only guard with capability removal. The prompt guard put the routing table into every subagent's context, so a `mech-executor` could pattern-match its own task and re-delegate — observed cascading four levels deep in a real incident. Verified before merge: with the prompt guard a nested role still spawned (a haiku scout ran real work); with `disallowedTools` the spawn is blocked and the role does the work itself.

## v1.1.1 — 2026-07-10

Community-driven patch. Re-run the install prompt to upgrade.

| Change | Credit |
|---|---|
| Policy block now forbids subagent roles from spawning further subagents — delegation is a main-session-only concern. The recursive-spawn risk was verified empirically (a sonnet role successfully dispatched a haiku role) before merging | [@nicofirst1](https://github.com/nicofirst1) (#3, #5) |
| `executor` / `mech-executor` no longer babysit long-running processes: launch detached (nohup + log), one sanity check, then yield with PID + log path for the orchestrator to monitor | [@nicofirst1](https://github.com/nicofirst1) (#2, #4) |
| Follow-up to the above: a detached launch must be reported as a handoff, not a completed verification, when done-criteria depend on the process outcome | maintainer |
| Installer Step 4 verification updated for Claude Code 2.1.198+ (the `/agents` wizard was removed); verify via `/model` and by asking Claude which subagent types are available | [@zxcj04](https://github.com/zxcj04) (#1) |

## v1.1.0 — 2026-07-09

Security, accuracy, and update-flow release. Re-running the install prompt upgrades in place.

### Security & trust

| Change | Why |
|---|---|
| New **Trust & security** README section, with a tag/SHA-pinned install variant | `main` can change between review and install (TOCTOU); pinning makes what-you-reviewed = what-installs |
| Runbook: templates must be fetched from the same pinned ref as the runbook | Pinning now covers the actual installed bytes, not just the instructions |
| `scout` / `Explore` switched from a `disallowedTools` denylist to a positive `tools: Read, Glob, Grep` allowlist | They previously retained Bash, so "read-only" was prompted, not enforced |
| Runbook detects agent collisions by frontmatter `name:` (not filename) and flags plugin shadowing | Claude Code loads only one definition per name; `executor`/`scout` are common names |

### Behavior & quality

| Change | Why |
|---|---|
| Policy block self-disables for subagent roles | A custom `Explore` loads user memory (the built-in skips it); the policy is main-session-only |
| New policy rule: scout findings are unverified inputs | The verifier gate covers executor output, not reconnaissance |
| `verifier` runs maximum-thoroughness on security-sensitive work | medium-effort verification of high-effort security work was inconsistent |
| Versioning + "Updating an existing install" flow (this release) | Early installs had no way to learn about updates |

### Docs & claim accuracy

| Change | Why |
|---|---|
| Split Anthropic's endorsement (delegation + fresh-context verification) from pilotfish's own cheap-model routing thesis | Attribution honesty |
| 12-worker numbers reframed as an upper-bound, API-dollar experiment, with inline sources | One community experiment ≠ a guarantee; subscription quota ≠ API dollars |
| Explore warning corrected: inherited model is Opus-capped on the Claude API | Precision |
| `best`-alias fallback at the 7/12 boundary restated honestly (documented rule + June outage precedent; boundary UX unpublished; `fallbackModel` never triggers on billing errors) | The boundary hasn't been observed by anyone yet |
| Windows portability note; subscription-vs-API/Bedrock scope note; FAQ rows for spawn overhead, fast off-switch, managed environments, project-CLAUDE.md stacking | Compatibility coverage |

## v1.0.0 — 2026-07-08

Initial public release: three-layer global architecture (settings `best` + `fallbackModel`, six role agents with tiered model/effort bindings, role-based delegation policy), one-prompt agent-guided installer with approval gate and idempotent upgrades, bilingual README, sourced research report and design rationale.
