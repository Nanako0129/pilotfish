# pilotfish macOS and Linux Plugin install

[繁體中文](./PLUGIN-INSTALL.zh-TW.md)

> The Plugin targets macOS and Linux. Linux requires Ubuntu 20.04+, Debian 10+, or Alpine Linux 3.19+ and an otherwise-working officially supported Claude Code installation, per the [official system requirements](https://code.claude.com/docs/en/setup#system-requirements) (checked 2026-08-22). macOS with Claude Code 2.1.239 is live-observed. Linux is contract-qualified only; it has not been tested, verified, or live-observed. Windows is excluded. SessionStart hooks are required for ambient activation. It does not claim stable reliability, cross-version compatibility, or runtime namespace-collision proof.

The Plugin and the legacy global install must not coexist. The Plugin hook fails closed when the effective user `CLAUDE.md` contains canonical pilotfish markers or the known legacy policy header: it emits no policy and tells you to migrate.

## Preflight

Run this copy-paste POSIX `/bin/sh` preflight. It executes `claude --version`, accepts a numeric `X.Y.Z` first token only, and requires Claude Code 2.1.219 or newer. That floor is newer than the verified baseline that enforces agent `tools` allowlists; do not install a prompt-only approximation because the read-only `plan-verifier` and `security-reviewer` roles depend on those allowlists.

It also rejects a non-empty `CLAUDE_CODE_SUBAGENT_MODEL` without printing its value because that variable overrides every agent `model` frontmatter. Unset it yourself and rerun rather than letting an installer silently change the caller's environment.

The same preflight resolves the effective user configuration root and checks for a legacy global policy without printing `CLAUDE.md`. `CLAUDE_CONFIG_DIR` must be absolute when non-empty; otherwise Claude Code uses `$HOME/.claude`.

   ```bash
   pilotfish_plugin_preflight() {
     if CLAUDE_VERSION_OUTPUT=$(claude --version 2>/dev/null); then
       :
     else
       echo "Stop: claude --version failed. Install or repair Claude Code, then rerun this preflight." >&2
       return 1
     fi

     read -r CLAUDE_VERSION _ <<EOF
$CLAUDE_VERSION_OUTPUT
EOF
     case "$CLAUDE_VERSION" in
       *.*.*) ;;
       *)
         echo "Stop: Claude Code version must be a first-token numeric X.Y.Z. Update Claude Code, then rerun this preflight." >&2
         return 1
         ;;
     esac
     case "$CLAUDE_VERSION" in
       ''|*[!0-9.]*|*.*.*.*|.*|*.|*..*)
         echo "Stop: Claude Code version must be a first-token numeric X.Y.Z. Update Claude Code, then rerun this preflight." >&2
         return 1
         ;;
     esac

     CLAUDE_MAJOR=${CLAUDE_VERSION%%.*}
     CLAUDE_REST=${CLAUDE_VERSION#*.}
     CLAUDE_MINOR=${CLAUDE_REST%%.*}
     CLAUDE_PATCH=${CLAUDE_REST#*.}
     while [ "${CLAUDE_MAJOR#0}" != "$CLAUDE_MAJOR" ]; do CLAUDE_MAJOR=${CLAUDE_MAJOR#0}; done
     while [ "${CLAUDE_MINOR#0}" != "$CLAUDE_MINOR" ]; do CLAUDE_MINOR=${CLAUDE_MINOR#0}; done
     while [ "${CLAUDE_PATCH#0}" != "$CLAUDE_PATCH" ]; do CLAUDE_PATCH=${CLAUDE_PATCH#0}; done
     CLAUDE_MAJOR=${CLAUDE_MAJOR:-0}
     CLAUDE_MINOR=${CLAUDE_MINOR:-0}
     CLAUDE_PATCH=${CLAUDE_PATCH:-0}

     CLAUDE_VERSION_OK=0
     if [ "${#CLAUDE_MAJOR}" -gt 1 ] || [ "$CLAUDE_MAJOR" -gt 2 ]; then
       CLAUDE_VERSION_OK=1
     elif [ "$CLAUDE_MAJOR" -eq 2 ]; then
       if [ "${#CLAUDE_MINOR}" -gt 1 ] || [ "$CLAUDE_MINOR" -gt 1 ]; then
         CLAUDE_VERSION_OK=1
       elif [ "$CLAUDE_MINOR" -eq 1 ] && \
           { [ "${#CLAUDE_PATCH}" -gt 3 ] || \
             { [ "${#CLAUDE_PATCH}" -eq 3 ] && [ "$CLAUDE_PATCH" -ge 219 ]; }; }; then
         CLAUDE_VERSION_OK=1
       fi
     fi
     if [ "$CLAUDE_VERSION_OK" -ne 1 ]; then
       echo "Stop: pilotfish requires Claude Code 2.1.219 or newer. Update Claude Code, then rerun this preflight." >&2
       return 1
     fi

     if [ -n "${CLAUDE_CODE_SUBAGENT_MODEL:-}" ]; then
       echo "Stop: CLAUDE_CODE_SUBAGENT_MODEL is non-empty and overrides every agent model frontmatter. Unset it yourself, then rerun this preflight." >&2
       return 1
     fi

     CFG="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"
     case "$CFG" in
       /*) ;;
       *) echo "Stop: CLAUDE_CONFIG_DIR must be absolute." >&2; return 1 ;;
     esac

     if [ ! -d "$CFG" ] || [ ! -r "$CFG" ] || [ ! -x "$CFG" ]; then
       echo "Stop: the effective config root must be an existing, readable, searchable directory." >&2
       return 1
     elif [ ! -e "$CFG/CLAUDE.md" ] && [ ! -L "$CFG/CLAUDE.md" ]; then
       echo "No legacy global pilotfish policy detected."
     elif [ ! -f "$CFG/CLAUDE.md" ] || [ ! -r "$CFG/CLAUDE.md" ]; then
       echo "Stop: CLAUDE.md cannot be checked safely." >&2
       return 1
     elif PATH=/usr/bin:/bin grep -F -q \
         -e '<!-- pilotfish:begin -->' \
         -e '<!-- pilotfish:end -->' \
         -e '<!-- pilotfish v' \
         -e 'Main-session policy. Named roles (' \
         "$CFG/CLAUDE.md"; then
       echo "Stop: legacy global pilotfish detected; migrate before installing." >&2
       return 1
     else
       case $? in
         1) echo "No legacy global pilotfish policy detected." ;;
         *) echo "Stop: CLAUDE.md cannot be checked safely." >&2; return 1 ;;
       esac
     fi
   }

   pilotfish_plugin_preflight
   ```

   Continue only after the command prints `No legacy global pilotfish policy detected.` Any other result is fail-closed.

## Migrate from global v1

The easiest path is to let Claude Code perform the migration from a reviewed,
local pilotfish checkout. Start Claude Code in that checkout and paste:

```text
Read install/PLUGIN-INSTALL.md and install/AGENT-INSTALL.md in this checkout.
Migrate my existing global pilotfish v1 installation to the user-scope
pilotfish Plugin, following those runbooks exactly.

Resolve the effective Claude configuration root and run the read-only
preflight. Show me the resolved root, proposed timestamped backup path, and
exact files and settings you will change, then ask for one approval. If
settings.json is a symlink, show the link and its target in that request. After
approval, create and read-back verify that backup. If any required backup copy
or verification fails, stop before removing or installing anything. Only after
the verified backup succeeds, remove the legacy pilotfish policy block,
unmodified pilotfish agent files, and settings attributable to that install;
preserve every unrelated setting and file. If an agent file was customized or
ownership is ambiguous, stop and show me the difference instead of deleting it.
Re-run preflight, install pilotfish@pilotfish at user scope, verify the installed
Plugin, and tell me to restart Claude Code. Do not print credentials or install
the Plugin alongside any remaining legacy policy.
```

The AI should need only that one write approval unless it discovers customized
or ambiguous legacy state, or the `settings.json` target changed. The manual
equivalent follows.

If `$CFG/settings.json` is a symlink, for example from GNU Stow, get approval for its target before you run the backup block. If it is not a symlink, skip these steps and leave `PILOTFISH_APPROVED_SETTINGS_TARGET` unset. A symlinked `CLAUDE.md`, a symlinked `agents/`, or any symlink or non-regular special file inside `agents/` always stops the backup, names the offending path, and leaves the existing configuration unchanged without removing or modifying anything.

1. **Resolve the target.** Follow the whole link chain to its canonical target, as in item 2 of [legacy Step 1](./AGENT-INSTALL.md#step-1--preflight-read-only). The result is the fully physical path that `realpath` prints. Stop in each of these cases:
   - The link is dangling, loops, or does not end at a readable regular file.
   - The target is not valid JSON. Do not print its contents.
   - The uninstall will edit settings, but the target is not writable. Otherwise Uninstall steps 1 and 2 delete files, and step 3 then fails.
   - The path contains a newline or another control character.
2. **Ask for approval.** Show the link and the target in the same single approval. Say so if the target is outside the physical path of `$CFG`. Say that the edit changes a file that other profiles or machines may share. Say that the backup is a lasting plain copy, and that it includes any secrets under `env`.
3. **Pass the approved path to the block.** Put `PILOTFISH_APPROVED_SETTINGS_TARGET='<approved path>'` on its own line before the block, in the same shell invocation. Do not export it. Write each `'` in the path as `'\''`. Use exactly the path that the user approved for this migration. Never recompute it. Never reuse a value from an earlier install.
4. **If the block stops.** If it reports a different path, show that path and get a new approval.

The variable proves only that the link still resolves to that path. It does not prove that the user approved it.

Back up the effective configuration before removing anything:

```bash
set -eu

CFG="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"
case "$CFG" in
  /*) ;;
  *) echo "Stop: CLAUDE_CONFIG_DIR must be absolute." >&2; exit 1 ;;
esac
# Physical path of directory $1, as realpath prints it. Under bash, pwd -P can keep a
# leading // (cd -P //tmp prints //tmp); drop it only when the single-slash path is
# the same directory, so a // path that names something else is kept. If the
# directory can't be entered, print nothing and return non-zero.
pilotfish_physical_dir() {
  PHYS_DIR=$(cd -P -- "$1" && pwd -P) || return 1
  case "$PHYS_DIR" in
    //*) if [ "$PHYS_DIR" -ef "${PHYS_DIR#/}" ]; then PHYS_DIR=${PHYS_DIR#/}; fi ;;
  esac
  printf '%s\n' "$PHYS_DIR"
}

pilotfish_canonical_path() {
  CANON_CUR=$1
  CANON_HOPS=0
  while [ -L "$CANON_CUR" ]; do
    CANON_HOPS=$((CANON_HOPS + 1))
    if [ "$CANON_HOPS" -gt 40 ]; then
      echo "Stop: symlink loop while resolving $1." >&2
      exit 1
    fi
    CANON_DIR=${CANON_CUR%/*}
    CANON_DIR=${CANON_DIR:-/}
    CANON_PHYS=$(pilotfish_physical_dir "$CANON_DIR") || return 1
    CANON_LINK=$(readlink "$CANON_CUR") || return 1
    case "$CANON_LINK" in
      /*) CANON_CUR=$CANON_LINK ;;
      *) CANON_CUR="$CANON_PHYS/$CANON_LINK" ;;
    esac
  done
  CANON_DIR=${CANON_CUR%/*}
  CANON_DIR=${CANON_DIR:-/}
  CANON_PHYS=$(pilotfish_physical_dir "$CANON_DIR") || return 1
  if [ "$CANON_PHYS" = "/" ]; then
    printf '/%s\n' "${CANON_CUR##*/}"
  else
    printf '%s/%s\n' "$CANON_PHYS" "${CANON_CUR##*/}"
  fi
}

# A symlinked settings.json is backed up only when it still resolves to the approved target.
pilotfish_check_settings_link() {
  if [ -L "$CFG/settings.json" ]; then
    if [ -z "${PILOTFISH_APPROVED_SETTINGS_TARGET:-}" ]; then
      echo "Stop: settings.json is a symlink, but PILOTFISH_APPROVED_SETTINGS_TARGET is unset. Get the user's approval for its target first." >&2
      return 1
    elif [ ! -f "$CFG/settings.json" ] || [ ! -r "$CFG/settings.json" ]; then
      echo "Stop: settings.json must resolve to a readable regular file." >&2
      return 1
    fi
    ACTUAL_SETTINGS_TARGET=$(pilotfish_canonical_path "$CFG/settings.json") || return 1
    if [ "$ACTUAL_SETTINGS_TARGET" != "$PILOTFISH_APPROVED_SETTINGS_TARGET" ]; then
      echo "Stop: settings.json resolves to $ACTUAL_SETTINGS_TARGET, not approved target $PILOTFISH_APPROVED_SETTINGS_TARGET." >&2
      return 1
    fi
  elif [ -n "${PILOTFISH_APPROVED_SETTINGS_TARGET:-}" ]; then
    echo "Stop: settings.json is no longer a symlink to $PILOTFISH_APPROVED_SETTINGS_TARGET." >&2
    return 1
  fi
}

# Reject symlinks and non-regular entries inside an agents directory.
pilotfish_check_agents_dir() {
  case "$1" in
    /*) ;;
    *) printf 'Stop: %s path must be absolute.\n' "$2" >&2; return 1 ;;
  esac
  if ! AGENTS_SYMLINKS=$(find "$1" -type l -print); then
    printf 'Stop: could not scan %s for symlinks.\n' "$2" >&2
    return 1
  fi
  if [ -n "$AGENTS_SYMLINKS" ]; then
    SAFE_AGENTS_SYMLINKS=$(printf '%s' "$AGENTS_SYMLINKS" | LC_ALL=C tr '\001-\011\013-\037\177' '???????????????????????????????') || SAFE_AGENTS_SYMLINKS=$AGENTS_SYMLINKS
    printf 'Stop: %s contains a symlink:\n%s\n' "$2" "$SAFE_AGENTS_SYMLINKS" >&2
    return 1
  fi
  if ! AGENTS_SPECIAL=$(find "$1" ! -type f ! -type d -print); then
    printf 'Stop: could not scan %s for non-regular files.\n' "$2" >&2
    return 1
  fi
  if [ -n "$AGENTS_SPECIAL" ]; then
    SAFE_AGENTS_SPECIAL=$(printf '%s' "$AGENTS_SPECIAL" | LC_ALL=C tr '\001-\011\013-\037\177' '???????????????????????????????') || SAFE_AGENTS_SPECIAL=$AGENTS_SPECIAL
    printf 'Stop: %s contains a non-regular entry:\n%s\n' "$2" "$SAFE_AGENTS_SPECIAL" >&2
    return 1
  fi
  return 0
}

if ! pilotfish_check_settings_link; then
  exit 1
fi
if [ -e "$CFG/agents" ] || [ -L "$CFG/agents" ]; then
  if [ -L "$CFG/agents" ] || [ ! -d "$CFG/agents" ]; then
    echo "Stop: agents must be a directory." >&2
    exit 1
  fi
  if ! pilotfish_check_agents_dir "$CFG/agents" agents; then
    exit 1
  fi
fi
SETTINGS_SOURCE=${PILOTFISH_APPROVED_SETTINGS_TARGET:-$CFG/settings.json}

STAMP=$(date +%Y%m%d-%H%M%S)
BACKUP="$CFG/pilotfish-backups/pilotfish-global-$STAMP"
BACKUP_TEMP="$CFG/pilotfish-backups/.pilotfish-global-$STAMP.tmp"
mkdir -p "$CFG/pilotfish-backups"
if [ -e "$BACKUP" ] || [ -L "$BACKUP" ]; then
  echo "Stop: backup destination already exists: $BACKUP" >&2
  exit 1
elif [ -e "$BACKUP_TEMP" ] || [ -L "$BACKUP_TEMP" ]; then
  echo "Stop: backup temporary path already exists: $BACKUP_TEMP" >&2
  exit 1
fi
mkdir -m 700 "$BACKUP_TEMP"

pilotfish_backup_fail() {
  PILOTFISH_BACKUP_ERROR=$1
  rm -rf "$BACKUP_TEMP"
  echo "Stop: $PILOTFISH_BACKUP_ERROR" >&2
  exit 1
}

pilotfish_published_backup_fail() {
  PILOTFISH_BACKUP_ERROR=$1
  rm -rf "$BACKUP"
  echo "Stop: $PILOTFISH_BACKUP_ERROR" >&2
  exit 1
}

BACKED_UP_CLAUDE=0
BACKED_UP_SETTINGS=0
BACKED_UP_AGENTS=0

if [ -e "$CFG/CLAUDE.md" ] || [ -L "$CFG/CLAUDE.md" ]; then
  if [ -L "$CFG/CLAUDE.md" ] || [ ! -f "$CFG/CLAUDE.md" ]; then
    pilotfish_backup_fail "CLAUDE.md must be a regular file."
  elif ! cp "$CFG/CLAUDE.md" "$BACKUP_TEMP/CLAUDE.md"; then
    pilotfish_backup_fail "CLAUDE.md backup copy failed."
  fi
  if [ -L "$BACKUP_TEMP/CLAUDE.md" ] || [ ! -f "$BACKUP_TEMP/CLAUDE.md" ] || \
      ! cmp -s "$CFG/CLAUDE.md" "$BACKUP_TEMP/CLAUDE.md"; then
    pilotfish_backup_fail "CLAUDE.md backup verification failed."
  fi
  BACKED_UP_CLAUDE=1
fi

if [ -e "$CFG/settings.json" ] || [ -L "$CFG/settings.json" ]; then
  if ! pilotfish_check_settings_link; then
    pilotfish_backup_fail "settings.json changed after the first check."
  elif [ -L "$SETTINGS_SOURCE" ] || [ ! -f "$SETTINGS_SOURCE" ]; then
    pilotfish_backup_fail "settings.json must be a regular file or an approved symlink to one."
  elif ! cp "$SETTINGS_SOURCE" "$BACKUP_TEMP/settings.json"; then
    pilotfish_backup_fail "settings.json backup copy failed."
  fi
  if [ -L "$BACKUP_TEMP/settings.json" ] || \
      [ ! -f "$BACKUP_TEMP/settings.json" ] || \
      ! cmp -s "$CFG/settings.json" "$BACKUP_TEMP/settings.json"; then
    pilotfish_backup_fail "settings.json backup verification failed."
  fi
  BACKED_UP_SETTINGS=1
fi

if [ -e "$CFG/agents" ] || [ -L "$CFG/agents" ]; then
  if [ -L "$CFG/agents" ] || [ ! -d "$CFG/agents" ]; then
    pilotfish_backup_fail "agents must be a directory."
  elif ! pilotfish_check_agents_dir "$CFG/agents" agents; then
    pilotfish_backup_fail "agents backup pre-copy verification failed."
  elif ! cp -R -P "$CFG/agents" "$BACKUP_TEMP/agents"; then
    pilotfish_backup_fail "agents backup copy failed."
  fi
  if [ -L "$BACKUP_TEMP/agents" ] || [ ! -d "$BACKUP_TEMP/agents" ] || \
      [ -L "$CFG/agents" ] || [ ! -d "$CFG/agents" ] || \
      ! pilotfish_check_agents_dir "$BACKUP_TEMP/agents" "agents backup" || \
      ! pilotfish_check_agents_dir "$CFG/agents" agents || \
      ! diff -r "$CFG/agents" "$BACKUP_TEMP/agents" >/dev/null 2>&1; then
    pilotfish_backup_fail "agents backup verification failed."
  fi
  BACKED_UP_AGENTS=1
fi

if ! mv "$BACKUP_TEMP" "$BACKUP"; then
  pilotfish_backup_fail "backup publication failed."
fi
if ! pilotfish_check_settings_link; then
  pilotfish_published_backup_fail "settings.json changed while it was being backed up."
elif [ -L "$BACKUP" ] || [ ! -d "$BACKUP" ]; then
  pilotfish_published_backup_fail "published backup must be a directory."
elif [ "$BACKED_UP_CLAUDE" -eq 1 ] && \
    { [ -L "$BACKUP/CLAUDE.md" ] || [ ! -f "$BACKUP/CLAUDE.md" ] || \
      ! cmp -s "$CFG/CLAUDE.md" "$BACKUP/CLAUDE.md"; }; then
  pilotfish_published_backup_fail "published CLAUDE.md backup verification failed."
elif [ "$BACKED_UP_SETTINGS" -eq 1 ] && \
    { [ -L "$BACKUP/settings.json" ] || [ ! -f "$BACKUP/settings.json" ] || \
      ! cmp -s "$CFG/settings.json" "$BACKUP/settings.json"; }; then
  pilotfish_published_backup_fail "published settings.json backup verification failed."
elif [ "$BACKED_UP_AGENTS" -eq 1 ] && \
    { [ -L "$BACKUP/agents" ] || [ ! -d "$BACKUP/agents" ] || \
      [ -L "$CFG/agents" ] || [ ! -d "$CFG/agents" ] || \
      ! pilotfish_check_agents_dir "$BACKUP/agents" "published agents backup" || \
      ! pilotfish_check_agents_dir "$CFG/agents" agents || \
      ! diff -r "$CFG/agents" "$BACKUP/agents" >/dev/null 2>&1 || \
      [ -L "$CFG/agents" ] || [ ! -d "$CFG/agents" ] || \
      ! pilotfish_check_agents_dir "$CFG/agents" agents; }; then
  pilotfish_published_backup_fail "published agents backup verification failed."
elif ! pilotfish_check_settings_link; then
  pilotfish_published_backup_fail "settings.json changed during the final verification."
fi
```

Continue only if the backup block exits `0`. If any copy or read-back verification fails, stop before legacy removal or Plugin installation and leave the original configuration unchanged.

If the approved migration backed up a symlinked `$CFG/settings.json`, do one more check before uninstalling: verify `$CFG/settings.json` is still a symlink (stop if it was replaced by a regular file or removed). Right before Uninstall step 1, check the link, the target, writability, and JSON again. If anything differs from what the user approved, stop and ask again. In Uninstall step 3, edit that same approved target.

Then follow the [legacy uninstall procedure](./AGENT-INSTALL.md#uninstall): remove only the matching pilotfish agent files, the single `pilotfish:begin/end` block, and settings values attributable to that install. Preserve user-customized files and unrelated settings. Re-run the preflight check above; continue only after it prints the no-legacy diagnostic.

## Choose the main model before installation

The Plugin does not edit `settings.json`. Before running the install commands, repeat this check inside every project where the Plugin will run: use `/status` to identify active managed, local (`.claude/settings.local.json`), project (`.claude/settings.json`), and user settings, then confirm the effective model picker exposes every shipped role-model alias—`"opus"`, `"sonnet"`, and `"haiku"`. `scout` uses `"haiku"`; Claude Code resolves it to Haiku 5.5 from 2.1.293 according to its changelog (observed on 2.1.294), and to Haiku 4.5 on older clients (observed on 2.1.287).

User, project, and local `availableModels` arrays merge and deduplicate. Evaluate their effective non-managed union first. Only when that union omits a shipped alias should the user explicitly approve appending each missing alias to one appropriate editable scope while preserving every existing entry; do not duplicate an alias already supplied by another scope. Managed policy is highest priority and can enforce a strict `availableModels` allowlist that lower scopes cannot loosen; if it excludes any shipped alias and an administrator cannot change it, stop. See the [official settings precedence](https://code.claude.com/docs/en/configuration#settings-precedence). Any effective model set that omits a shipped alias does not establish the advertised tiering.

Then make one explicit user-approved main-model choice and use `/status` inside every intended project to confirm the effective main model is Opus:

1. **Persistent:** merge `"model": "opus"` into the highest-priority editable scope that currently sets `model`—local, project, or user—while preserving every other key. If no editable scope sets `model` and no managed selection blocks persistent setup, explicitly approve creating or merging `"model": "opus"` in the user `$CFG/settings.json`. A lower-priority user setting does not override a project or local model selection. A managed non-Opus `model` remains the startup default, so this option alone does not establish persistent Opus selection.
2. **Per session:** leave persistent settings unchanged and launch every pilotfish session explicitly with `claude --model opus`. Model selection is a documented key-specific exception to generic settings precedence: `--model` overrides a `model` value from any settings file for that session. It remains constrained by managed `availableModels` and organization model restrictions, so the common effective-scope checks above still apply. See the [official model configuration](https://code.claude.com/docs/en/model-config) and [command-line override behavior](https://code.claude.com/docs/en/configuration#the-command-line-overrides-your-files-for-one-session).

One rule covers every settings file you edit in this section: user, project, or local, for `model` or `availableModels`. Resolve the canonical target before you read the file. If it is not the path you expect, the file or a parent folder such as `.claude` is a symlink, and the rest of this rule applies. Stop if the target is dangling, loops, or is not a regular file. A missing file is different from a dangling link. If the file does not exist, is not itself a symlink, and its folder resolves to an existing directory, show the physical path where the file will be created. Get approval, then create the file at that path. Never print unexpected contents. Show the link and the canonical target. Say so if the target is outside the project or `$CFG`. Then get approval. Edit the target in place, by its canonical path, with the safe write rules of [legacy Step 3.2](./AGENT-INSTALL.md#32-settingsjson--merge-key-by-key). Keep the link, and never rename a new file over it. After the edit, confirm that the link and its raw target are unchanged. Stop and ask if the target is not writable, changed, or is shared with another profile.

Stop only when managed `availableModels` or another organization restriction prevents selecting Opus, or when `/status` does not confirm an effective Opus main after the chosen setup. Do not silently mutate configuration. If the user keeps a non-Opus main model, the Plugin may still install and load, but the advertised Opus-main tiering is not established.

## Install at user scope

For the current marketplace branch:

```bash
claude plugin marketplace add --scope user Nanako0129/pilotfish
claude plugin install --scope user pilotfish@pilotfish
```

For a reviewed immutable release, replace `X.Y.Z` with one version and pin the marketplace to that exact repository tag:

```bash
claude plugin marketplace add --scope user Nanako0129/pilotfish@vX.Y.Z
claude plugin install --scope user pilotfish@pilotfish
```

Review and accept the declared SessionStart hook if Claude Code prompts. Restart Claude Code; installation alone does not activate the hook in the current process.

## Roles the Plugin ships

The Plugin ships seven namespaced roles: `pilotfish:scout`, `pilotfish:plan-verifier`, `pilotfish:security-reviewer`, `pilotfish:mech-executor`, `pilotfish:executor`, `pilotfish:verifier`, and `pilotfish:security-executor`.

Each role's `effort` is a recommended default. On Claude Code 2.1.292 or newer the policy asks the main session to pass the Agent tool's `effort` for each delegation, based on the task, with a floor for the reviewers: `pilotfish:verifier` and `pilotfish:plan-verifier` never below `medium`, `pilotfish:security-reviewer` never below `high`. Older clients have no such parameter; in one run on 2.1.287, with the policy as it stood before the floor was added, the main session passed none and the delegation completed normally, presumably at the role default. Per the Claude Code sub-agents documentation, `CLAUDE_CODE_EFFORT_LEVEL`, when set, overrides both.

The eighth role in the README table, `Explore`, is deliberately **not** shipped, and shipping it would not work. Claude Code names a plugin agent after its file inside the plugin namespace, so `agents/Explore.md` would load as `pilotfish:Explore` and shadow nothing (see the [plugins reference](https://code.claude.com/docs/en/plugins-reference)). A plugin's `agents/` directory is also the lowest-priority source, below `~/.claude/agents/` (see [subagents](https://code.claude.com/docs/en/sub-agents)). Overriding the built-in `Explore` is a user- or project-level mechanism; the legacy global install uses it, the Plugin cannot.

Under the Plugin, the built-in `Explore` keeps inheriting the main-session model — on an Opus main session, that runs your cheapest workload on your most expensive model. Two options if that matters:

| Option | What it gives you | Where it stops |
|---|---|---|
| Name `pilotfish:scout` for reconnaissance (`model: haiku`, `effort: low`, `tools: Read, Glob, Grep`) | The same Haiku tier as an `Explore` override and the same enforced read-only surface | It is a separate role, not an override. Only calls that name it are routed; anything that still reaches for the built-in `Explore` runs on the main model |
| Place your own `~/.claude/agents/Explore.md` with `model: haiku` | A real override of the built-in: every call that would reach `Explore` gets it, not only calls that name a role | It is yours to maintain outside the Plugin, and it wins only where no higher-priority same-name definition exists — managed settings, `--agents`, and a project `.claude/agents/` all outrank `~/.claude/agents/`. Claude Code watches the directory and picks up an edit within seconds; restart only when you are creating it for the first time, or when the session was started with `--disable-slash-commands` |

## Update

If you installed the mutable current marketplace branch:

```bash
claude plugin marketplace update pilotfish
claude plugin update --scope user pilotfish@pilotfish
```

If you pinned an immutable release, `marketplace update` intentionally stays on that tag. To move to reviewed release `vX.Y.Z`, replace the registered tag explicitly:

```bash
claude plugin uninstall --scope user pilotfish@pilotfish
claude plugin marketplace remove --scope user pilotfish
claude plugin marketplace add --scope user Nanako0129/pilotfish@vX.Y.Z
claude plugin install --scope user pilotfish@pilotfish
```

Restart Claude Code after either path. Updating the marketplace does not update the installed Plugin by itself.

## Disable or re-enable

```bash
claude plugin disable --scope user pilotfish@pilotfish
# restart Claude Code

claude plugin enable --scope user pilotfish@pilotfish
# restart Claude Code again
```

Disable/enable state takes effect in a new Claude Code process. A disabled hook is not a security boundary; do not reinstall the legacy global policy alongside it.

## Uninstall

```bash
claude plugin uninstall --scope user pilotfish@pilotfish
claude plugin marketplace remove --scope user pilotfish
```

Restart Claude Code. The first command removes the installed Plugin; the second removes its marketplace registration.

## Manual rollback

For the first Plugin-capable release, rollback means removing the Plugin and marketplace:

```bash
claude plugin uninstall --scope user pilotfish@pilotfish
claude plugin marketplace remove --scope user pilotfish
```

Restart Claude Code. If you need the legacy global installation again, restore only the reviewed backup made during migration by following the legacy runbook; never run both installation methods together. That backup is in `$CFG/pilotfish-backups/pilotfish-global-<stamp>/`; a migration made before backups moved there left it in `$CFG/backups/pilotfish-global-<stamp>/`, if it still exists.

If `$CFG/settings.json` is a symlink, never copy the backed-up `settings.json` over it, and never rename a file over it. A copy drops the keys added after the migration. A rename replaces the link. Merge back only the keys that the migration removed or changed (`model`, `fallbackModel`, `availableModels`). The backup is evidence for those keys, not a replacement file. If the backup has no `model` key but the current settings do, show the current value and ask whether to remove it or keep it.

1. Show the link and its canonical target. The backup does not record which file it came from. Ask the user to confirm that the link still points to the file used in the migration. If it does not, or the user is not sure, stop. Show the current and the restored value of each key. Then get approval.
2. Merge the approved keys into the target. For `availableModels`, add missing entries and never replace the list.
3. In both steps, follow the symlink rule in [Choose the main model](#choose-the-main-model-before-installation): the same stops, the same safe write rules, and the same link check after the edit.

From the second Plugin-capable release onward, choose a prior `A.B.C` release whose root `vA.B.C` and Plugin `pilotfish--vA.B.C` tags identify the same reviewed pilotfish version. Then reinstall from that immutable root tag:

```bash
claude plugin uninstall --scope user pilotfish@pilotfish
claude plugin marketplace remove --scope user pilotfish
claude plugin marketplace add --scope user Nanako0129/pilotfish@vA.B.C
claude plugin install --scope user pilotfish@pilotfish
```

Restart Claude Code. Do not combine a root release tag with a differently versioned Plugin tag.

## Troubleshooting

If startup shows this diagnostic, the hook intentionally emitted neither its sentinel nor policy:

```text
pilotfish Plugin blocked: legacy global pilotfish detected. Follow https://github.com/Nanako0129/pilotfish/blob/main/install/PLUGIN-INSTALL.md#migrate-from-global-v1 to migrate, then restart Claude Code.
```

Use the effective config root from Preflight, back it up, complete the legacy uninstall, and restart. A relative `CLAUDE_CONFIG_DIR`, missing absolute `HOME`, unreadable `CLAUDE.md`, or config-probe error also blocks policy emission until corrected.

Every SessionStart also rechecks `CLAUDE_CODE_SUBAGENT_MODEL`. If it is non-empty, the hook prints no value, sentinel, or policy; unset it in the launching environment, then restart or relaunch Claude Code.
