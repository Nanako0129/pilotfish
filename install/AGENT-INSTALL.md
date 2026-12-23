# pilotfish — Legacy Global Agent Install Runbook

> This document is written for an AI agent (Claude Code) performing the installation on a user's machine. If you are that agent: follow the steps in order, never skip the approval gate in Step 2, and prefer merging over overwriting at every point. A human can follow the same steps by hand.

> New macOS and Linux users can use the [Claude Code Plugin](./PLUGIN-INSTALL.md) instead. The Plugin and this legacy global installation must not coexist.

## What you are installing

pilotfish is a global multi-model orchestration layer for Claude Code. It touches exactly three places, all under the Claude Code configuration root — written `$CFG` throughout this runbook and resolved in [Step 0](#step-0--resolve-the-configuration-root):

| Target | Change |
|---|---|
| `$CFG/settings.json` | Set `model` to `"opus"`, add `fallbackModel`, conditionally extend `availableModels` |
| `$CFG/agents/` | Install eight role agent files: `scout.md`, `Explore.md`, `plan-verifier.md`, `security-reviewer.md`, `mech-executor.md`, `executor.md`, `verifier.md`, `security-executor.md` |
| `$CFG/CLAUDE.md` | Insert one `## Orchestration` section between `<!-- pilotfish:begin -->` and `<!-- pilotfish:end -->` markers |

Before changing any of them, it writes backups to `$CFG/pilotfish-backups/` ([Step 3.1](#31-backup-and-directories)).

Source of truth for the files: the [templates/](../templates/) directory of this repository. If you are running inside a local clone, use those files directly; otherwise fetch each from `https://raw.githubusercontent.com/Nanako0129/pilotfish/main/templates/...`.

> ⚠️ **Commit pinning:** If the user's install prompt referenced this runbook at a specific commit SHA instead of `main`, fetch **every template from that same SHA** — never fall back to `main`. The point of pinning is that what the user reviewed is exactly what gets installed.

> **Portability:** Prefer your own Read / Write / Edit tools over shell commands for all file operations — they behave identically on macOS, Linux, WSL, and native Windows. The bash snippets below are references, not requirements: on native Windows (PowerShell, no Git Bash) they will not run — create directories and copy backups with your file tools, count markers by reading the file, and if `jq` is unavailable validate JSON by parsing it yourself.

## Step 0 — Resolve the configuration root

Claude Code reads global configuration from `~/.claude/` **only when `CLAUDE_CONFIG_DIR` is unset**. When that variable is set, every path in this runbook lives under it instead:

> `CLAUDE_CONFIG_DIR` — Override the configuration directory (default: `~/.claude`). All settings, session history, and plugins are stored under this path […]
> — [Claude Code environment variables](https://code.claude.com/docs/en/env-vars)

Resolve it before reading or writing anything, and use the printed path verbatim as `$CFG` for the rest of this runbook:

```bash
echo "${CLAUDE_CONFIG_DIR:-$HOME/.claude}"
```

> ⚠️ **Do not assume `~/.claude`.** On a machine where `CLAUDE_CONFIG_DIR` points elsewhere, installing into `~/.claude/` *creates* that directory, passes every check in Step 4, and installs nothing Claude Code will ever load — a silent no-op with no error to explain it. The same mistake makes an upgrade look like a fresh install (no markers found in the decoy directory) and makes an uninstall delete the decoy while leaving the real install in place.

Carry the resolved path into the Step 2 plan so the user can catch a wrong root before anything is written.

> ⚠️ **Do not normalize the value.** Claude Code does not expand a leading `~` inside `CLAUDE_CONFIG_DIR`, and it resolves a relative value against the current working directory. Observed on 2.1.220: with `CLAUDE_CONFIG_DIR='~/.claude-probe'` it creates a directory named literally `~` under the cwd, and with `CLAUDE_CONFIG_DIR='.claude-probe'` it uses `$PWD/.claude-probe`. Rewriting either value into `$HOME/...` installs into a directory Claude Code never reads — the exact failure this step exists to prevent. Use the value as Claude Code sees it.

If the resolved root is not absolute, **stop and tell the user** their `CLAUDE_CONFIG_DIR` is almost certainly misconfigured: a relative root moves with whatever directory the shell happens to be in, so their configuration is already split across every cwd they have launched `claude` from. Let them fix the variable; do not guess an absolute path on their behalf.

## Updating an existing install

When the user asks to **update** (rather than fresh-install), run this before Step 1:

1. Detect the installed version: search `$CFG/CLAUDE.md` for `pilotfish v` inside the marker block. A version comment like `<!-- pilotfish v1.1.0 -->` gives the installed version; **markers present but no version comment means a pre-v1.1.0 install** (update recommended).
2. Fetch the latest version and changelog from the same ref you were invoked from (`VERSION` and `CHANGELOG.md` at the repo root — e.g. `https://raw.githubusercontent.com/Nanako0129/pilotfish/main/VERSION`).
3. If already up to date, say so and stop. Otherwise show the user the changelog entries between their version and the latest, then proceed with Steps 1–4 below — the install is idempotent, so an update is just a re-run: unchanged files are skipped, the policy block is replaced in place, and settings keys are only touched if missing.
4. If the user customized any agent file, the Step 3.3 diff will surface it — never overwrite a customization without showing the diff and asking.

## Step 1 — Preflight (read-only)

Gather the current state before proposing anything:

1. Run `claude --version` and parse its semantic version. pilotfish requires **Claude Code 2.1.219 or newer** as its tested floor for Opus 5-aware alias routing; this is also newer than the verified baseline that enforces agent `tools` allowlists. The version floor does not guarantee one exact backend for every provider, account, or settings stack. If the command is unavailable, its version cannot be parsed, or it reports an older version, **stop before presenting a write plan or changing anything** and ask the user to update Claude Code. Do not install a prompt-only approximation: `plan-verifier` and `security-reviewer` depend on enforced tool exclusion to preserve the pre-approval read-only boundary.
2. Inspect `$CFG/settings.json`. If it is a symlink, resolve the full symlink chain to its canonical target path; **stop before presenting a write plan** if the link is broken (dangling), loops, or resolves to anything other than a readable regular file (e.g. a directory, FIFO, or unreadable file) — the same applies if `$CFG/settings.json` exists as a non-symlink that is not a readable regular file. The canonical target path is the fully physical path: every symlink in the chain and in every parent directory is resolved, as `realpath "$CFG/settings.json"` prints it. This is the exact path that Step 2 shows and that Step 3.1 compares against. Validate that it is valid JSON without printing raw contents of an unexpected or non-JSON file, then note the current `model` and whether `fallbackModel` / `availableModels` exist. If Step 3.2 will need to modify `settings.json`, verify that the canonical target is writable (`[ -w "$CANONICAL_TARGET" ]`) before proceeding to Step 2 and Step 3.1, so read-only targets (such as a Nix store path) stop cleanly before any backup or directory mutation (no-op updates where Step 3.2 makes no edit may still proceed). If `$CFG/settings.json` is a symlink whose resolved canonical target lies outside `$CFG` (e.g. a dotfiles repo or GNU Stow link), note that path for Step 2. If `$CFG/settings.json` does not exist at all (neither a file nor a symlink), you will create a minimal one in Step 3.2.
3. Read `$CFG/CLAUDE.md` if it exists. Check for existing `<!-- pilotfish:begin -->` / `<!-- pilotfish:end -->` markers — their presence means this is an **upgrade**, not a fresh install.
4. List `$CFG/agents/` and note which of the eight pilotfish filenames already exist. **Also read the `name:` frontmatter of every existing agent file (any filename)** — Claude Code resolves collisions by the `name` field, not the filename, and loads only one definition per name. If any existing agent already declares `name: scout`, `Explore`, `plan-verifier`, `security-reviewer`, `mech-executor`, `executor`, `verifier`, or `security-executor`, flag it as a name collision in the plan and ask the user whether to rename theirs, skip that pilotfish role, or overwrite. Likewise note any enabled **plugin** that ships agents with these names — a user-level file shadows the plugin's version (still reachable via its scoped `plugin:name`).
5. Check whether the environment variable `CLAUDE_CODE_SUBAGENT_MODEL` is set (`echo "$CLAUDE_CODE_SUBAGENT_MODEL"`).

> ⚠️ **Warning:** If `CLAUDE_CODE_SUBAGENT_MODEL` is set, it silently overrides every per-agent `model` frontmatter and defeats the entire tiering design. Flag it in your plan and recommend unsetting it. Do not unset it yourself without approval.

## Step 2 — Present the plan and get approval

State the resolved `$CFG` from Step 0 above the table, then show the user a table of every change you intend to make: each file, the exact modification, and whether it is a create / merge / replace-between-markers / skip. Include a backup line (Step 3.1). If `$CFG/settings.json` is a symlink, explicitly list both `$CFG/settings.json` and its canonical resolved target path in the approval table, note explicitly when that target lies outside `$CFG`, and state that pilotfish will preserve the symlink and edit the resolved target in place. **Do not write anything until the user approves.**

## Step 3 — Apply

### 3.1 Backup and directories

Backups go to `$CFG/pilotfish-backups/`, never to `$CFG/backups/`. Claude Code manages `$CFG/backups/` itself and has been observed deleting older files there by modification time ([#118](https://github.com/Nanako0129/pilotfish/issues/118)). Installs made before this change wrote their backups to `$CFG/backups/`; the block below copies any that are still there into `$CFG/pilotfish-backups/` and leaves the originals in place. Copies are made without `cp -p`, so a backup's modification time is when it was made, not when its source was last edited. When `$CFG/settings.json` is a symlink, set `PILOTFISH_APPROVED_SETTINGS_TARGET` to the exact canonical target path shown in the Step 2 approval before running this block. The block stops if the variable is unset. It checks the link against the approved path at the start, before and after the settings backup when one is made, and again at the end of the block. So a symlink that appears during the run and is still there at one of these checks also stops it. Use the path from Step 2; never compute it again in this step (for example with `realpath`). If you do not have that path, go back to Step 2. If the block stops because the link resolves to a different path than the approved one, do not set the variable to the reported path yourself. Go back to Step 2, show the user the path that the block reported, and get their approval for it before you run the block again.

```bash
set -eu

CFG="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"   # Step 0
case "$CFG" in
  /*) ;;
  *) echo "Stop: CLAUDE_CONFIG_DIR must be absolute." >&2; exit 1 ;;
esac
STAMP=$(date +%Y%m%d-%H%M%S)
BACKUPS="$CFG/pilotfish-backups"
LEGACY_BACKUPS="$CFG/backups"   # written by older installs; read only, never created

pilotfish_backup_file() {
  BACKUP_SOURCE=$1
  BACKUP_FINAL=$2
  BACKUP_TEMP=$3
  BACKUP_LABEL=$4
  BACKUP_MODE=${5:-strict}
  case "$BACKUP_MODE" in
    strict)
      if [ -L "$BACKUP_SOURCE" ] || [ ! -f "$BACKUP_SOURCE" ] || [ ! -r "$BACKUP_SOURCE" ]; then
        echo "Stop: $BACKUP_LABEL must be a readable regular file." >&2
        exit 1
      fi
      ;;
    # No caller since #127: settings.json is backed up in strict mode.
    allow-symlink)
      if [ ! -f "$BACKUP_SOURCE" ] || [ ! -r "$BACKUP_SOURCE" ]; then
        echo "Stop: $BACKUP_LABEL must be a readable regular file (or a symlink to one)." >&2
        exit 1
      fi
      ;;
    *)
      echo "Stop: invalid backup mode for $BACKUP_LABEL: $BACKUP_MODE" >&2
      exit 1
      ;;
  esac
  if [ -e "$BACKUP_FINAL" ] || [ -L "$BACKUP_FINAL" ]; then
    echo "Stop: backup destination already exists: $BACKUP_FINAL" >&2
    exit 1
  elif [ -e "$BACKUP_TEMP" ] || [ -L "$BACKUP_TEMP" ]; then
    echo "Stop: backup temporary path already exists: $BACKUP_TEMP" >&2
    exit 1
  fi
  if ! cp "$BACKUP_SOURCE" "$BACKUP_TEMP"; then
    rm -f "$BACKUP_TEMP"
    echo "Stop: $BACKUP_LABEL backup copy failed." >&2
    exit 1
  fi
  if [ -L "$BACKUP_TEMP" ] || [ ! -f "$BACKUP_TEMP" ] || \
      ! cmp -s "$BACKUP_SOURCE" "$BACKUP_TEMP"; then
    rm -f "$BACKUP_TEMP"
    echo "Stop: $BACKUP_LABEL backup verification failed." >&2
    exit 1
  fi
  if ! mv "$BACKUP_TEMP" "$BACKUP_FINAL"; then
    rm -f "$BACKUP_TEMP"
    echo "Stop: $BACKUP_LABEL backup publication failed." >&2
    exit 1
  fi
  if [ -L "$BACKUP_FINAL" ] || [ ! -f "$BACKUP_FINAL" ] || \
      ! cmp -s "$BACKUP_SOURCE" "$BACKUP_FINAL"; then
    # Checked after the compare fails, so a source removed at any point is caught.
    if [ ! -e "$BACKUP_SOURCE" ] && \
        { [ "$BACKUP_MODE" = allow-symlink ] || [ ! -L "$BACKUP_SOURCE" ]; } && \
        [ -f "$BACKUP_FINAL" ] && [ ! -L "$BACKUP_FINAL" ]; then
      echo "Stop: $BACKUP_SOURCE was removed during its backup." >&2
      echo "The copy that matched it is kept at $BACKUP_FINAL. Run this block again." >&2
      exit 1
    fi
    rm -f "$BACKUP_FINAL"
    echo "Stop: published $BACKUP_LABEL backup verification failed." >&2
    exit 1
  fi
}

pilotfish_retained_file() {
  RETAINED_PATH=$1
  RETAINED_LABEL=$2
  RETAINED_NAME=${RETAINED_PATH##*/}
  if [ -L "$RETAINED_PATH" ] || [ ! -f "$RETAINED_PATH" ] || [ ! -r "$RETAINED_PATH" ]; then
    echo "Stop: retained $RETAINED_LABEL backup must be a readable regular file: $RETAINED_PATH" >&2
    exit 1
  fi
  case "$RETAINED_NAME" in
    settings.json.pilotfish-[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]-[0-9][0-9][0-9][0-9][0-9][0-9].absent|\
    settings.json.pilotfish-restored-[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]-[0-9][0-9][0-9][0-9][0-9][0-9].absent)
      if [ -s "$RETAINED_PATH" ]; then
        echo "Stop: retained $RETAINED_LABEL absence marker must be empty: $RETAINED_PATH" >&2
        exit 1
      fi
      ;;
    *.absent)
      echo "Stop: invalid retained absence marker: $RETAINED_PATH" >&2
      exit 1
      ;;
  esac
}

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

pilotfish_check_approved_settings_target() {
  if [ -L "$CFG/settings.json" ] && [ -z "${PILOTFISH_APPROVED_SETTINGS_TARGET:-}" ]; then
    echo "Stop: settings.json is a symlink, but PILOTFISH_APPROVED_SETTINGS_TARGET is unset. Go back to Step 2 and get the user's approval for its target." >&2
    return 1
  fi
  if [ -n "${PILOTFISH_APPROVED_SETTINGS_TARGET:-}" ]; then
    case "$PILOTFISH_APPROVED_SETTINGS_TARGET" in
      /*) ;;
      *) echo "Stop: PILOTFISH_APPROVED_SETTINGS_TARGET must be absolute." >&2; return 1 ;;
    esac
    if [ ! -L "$CFG/settings.json" ]; then
      echo "Stop: settings.json is no longer a symlink to $PILOTFISH_APPROVED_SETTINGS_TARGET." >&2
      return 1
    fi
    ACTUAL_SETTINGS_TARGET=$(pilotfish_canonical_path "$CFG/settings.json") || return 1
    if [ "$ACTUAL_SETTINGS_TARGET" != "$PILOTFISH_APPROVED_SETTINGS_TARGET" ]; then
      echo "Stop: settings.json resolves to $ACTUAL_SETTINGS_TARGET, not approved target $PILOTFISH_APPROVED_SETTINGS_TARGET." >&2
      return 1
    fi
  fi
}

pilotfish_retained_label() {
  case "${1##*/}" in
    settings.json.*) echo settings ;;
    *) echo CLAUDE.md ;;
  esac
}

# CLAUDE.md, if present, must be a readable regular file. Check it before any backup is
# written: otherwise pilotfish looks not installed and the settings backup below would be
# named as a pre-install baseline while holding pilotfish's own values.
if { [ -e "$CFG/CLAUDE.md" ] || [ -L "$CFG/CLAUDE.md" ]; } && \
    { [ -L "$CFG/CLAUDE.md" ] || [ ! -f "$CFG/CLAUDE.md" ] || [ ! -r "$CFG/CLAUDE.md" ]; }; then
  echo "Stop: CLAUDE.md must be a readable regular file." >&2
  exit 1
fi

# settings.json, if present or a symlink, must resolve to a readable regular file.
if { [ -e "$CFG/settings.json" ] || [ -L "$CFG/settings.json" ]; } && \
    { [ ! -f "$CFG/settings.json" ] || [ ! -r "$CFG/settings.json" ]; }; then
  echo "Stop: settings.json must be a readable regular file (or a symlink to one)." >&2
  exit 1
fi
if ! pilotfish_check_approved_settings_target; then
  exit 1
fi

# Backups already in $CFG/pilotfish-backups/: check them all before anything is copied.
for RETAINED_BACKUP in "$BACKUPS"/settings.json.pilotfish-* \
    "$BACKUPS"/CLAUDE.md.pilotfish-*; do
  if [ -e "$RETAINED_BACKUP" ] || [ -L "$RETAINED_BACKUP" ]; then
    pilotfish_retained_file "$RETAINED_BACKUP" \
      "$(pilotfish_retained_label "$RETAINED_BACKUP")"
  fi
done

# Backups left in $CFG/backups/ by older installs: check them all first, then copy.
for LEGACY_BACKUP in "$LEGACY_BACKUPS"/settings.json.pilotfish-* \
    "$LEGACY_BACKUPS"/CLAUDE.md.pilotfish-*; do
  if [ -e "$LEGACY_BACKUP" ] || [ -L "$LEGACY_BACKUP" ]; then
    LEGACY_NAME=${LEGACY_BACKUP##*/}
    LEGACY_LABEL=$(pilotfish_retained_label "$LEGACY_BACKUP")
    pilotfish_retained_file "$LEGACY_BACKUP" "$LEGACY_LABEL"
    case "$LEGACY_NAME" in
      settings.json.pilotfish-upgrade-*) ;;
      settings.json.pilotfish-restored-*)
        UNRETIRED_BACKUP="$BACKUPS/settings.json.pilotfish-${LEGACY_NAME#settings.json.pilotfish-restored-}"
        if [ -e "$UNRETIRED_BACKUP" ] || [ -L "$UNRETIRED_BACKUP" ]; then
          echo "Stop: $LEGACY_BACKUP was retired while $UNRETIRED_BACKUP is not; finish Uninstall step 4 before installing." >&2
          exit 1
        fi
        ;;
      settings.json.pilotfish-*)
        RETIRED_BACKUP="$BACKUPS/settings.json.pilotfish-restored-${LEGACY_NAME#settings.json.pilotfish-}"
        if [ -e "$RETIRED_BACKUP" ] || [ -L "$RETIRED_BACKUP" ]; then
          echo "Stop: $LEGACY_BACKUP was already retired at $RETIRED_BACKUP; finish Uninstall step 4 before installing." >&2
          exit 1
        fi
        ;;
    esac
    MIGRATED_BACKUP="$BACKUPS/$LEGACY_NAME"
    if [ -e "$MIGRATED_BACKUP" ] || [ -L "$MIGRATED_BACKUP" ]; then
      pilotfish_retained_file "$MIGRATED_BACKUP" "$LEGACY_LABEL"
      if ! cmp -s "$LEGACY_BACKUP" "$MIGRATED_BACKUP"; then
        echo "Stop: $MIGRATED_BACKUP differs from $LEGACY_BACKUP." >&2
        exit 1
      fi
    fi
  fi
done
mkdir -p "$BACKUPS"
for LEGACY_BACKUP in "$LEGACY_BACKUPS"/settings.json.pilotfish-* \
    "$LEGACY_BACKUPS"/CLAUDE.md.pilotfish-*; do
  if [ -e "$LEGACY_BACKUP" ] || [ -L "$LEGACY_BACKUP" ]; then
    LEGACY_NAME=${LEGACY_BACKUP##*/}
    MIGRATED_BACKUP="$BACKUPS/$LEGACY_NAME"
    if [ ! -e "$MIGRATED_BACKUP" ] && [ ! -L "$MIGRATED_BACKUP" ]; then
      pilotfish_backup_file "$LEGACY_BACKUP" "$MIGRATED_BACKUP" \
        "$BACKUPS/.pilotfish-migrate-$STAMP-$LEGACY_NAME.tmp" "retained $LEGACY_NAME"
    fi
  fi
done

# Is pilotfish already installed? Then settings.json already holds pilotfish's values.
PILOTFISH_INSTALLED=0
if [ -f "$CFG/CLAUDE.md" ] && [ ! -L "$CFG/CLAUDE.md" ] && \
    grep -q 'pilotfish:begin' "$CFG/CLAUDE.md"; then
  PILOTFISH_INSTALLED=1
fi

# settings backup: once per install. Made on a fresh install it is the pre-install baseline
# (or an empty .absent marker when settings.json did not exist); made on an upgrade it is
# labelled -upgrade- and is never a baseline.
# A fresh install counts only baselines, so an -upgrade- backup left by an
# earlier install does not stop it from saving one. A -restored- backup is a
# baseline that an Uninstall already used: it never counts.
SETTINGS_BACKUP_EXISTS=0
for EXISTING_BACKUP in "$BACKUPS"/settings.json.pilotfish-*; do
  if [ -e "$EXISTING_BACKUP" ] || [ -L "$EXISTING_BACKUP" ]; then
    pilotfish_retained_file "$EXISTING_BACKUP" settings
    case "${EXISTING_BACKUP##*/}" in
      settings.json.pilotfish-upgrade-*)
        if [ "$PILOTFISH_INSTALLED" -eq 1 ]; then
          SETTINGS_BACKUP_EXISTS=1
        fi
        ;;
      settings.json.pilotfish-restored-*) ;;
      *) SETTINGS_BACKUP_EXISTS=1 ;;
    esac
  fi
done
WRITE_SETTINGS_ABSENT=0
if [ "$SETTINGS_BACKUP_EXISTS" -eq 0 ]; then
  if [ -e "$CFG/settings.json" ] || [ -L "$CFG/settings.json" ]; then
    if [ "$PILOTFISH_INSTALLED" -eq 1 ]; then
      SETTINGS_BACKUP="$BACKUPS/settings.json.pilotfish-upgrade-$STAMP"
    else
      SETTINGS_BACKUP="$BACKUPS/settings.json.pilotfish-$STAMP"
    fi
    SETTINGS_BACKUP_TEMP="$BACKUPS/.pilotfish-settings-$STAMP.tmp"
    SETTINGS_BACKUP_SOURCE="$CFG/settings.json"
    SETTINGS_BACKUP_MODE=strict
    if ! pilotfish_check_approved_settings_target; then
      exit 1
    fi
    if [ -n "${PILOTFISH_APPROVED_SETTINGS_TARGET:-}" ]; then
      SETTINGS_BACKUP_SOURCE="$PILOTFISH_APPROVED_SETTINGS_TARGET"
    fi
    pilotfish_backup_file \
      "$SETTINGS_BACKUP_SOURCE" "$SETTINGS_BACKUP" "$SETTINGS_BACKUP_TEMP" settings.json "$SETTINGS_BACKUP_MODE"
    if ! pilotfish_check_approved_settings_target; then
      rm -f "$SETTINGS_BACKUP"
      exit 1
    fi
  elif [ "$PILOTFISH_INSTALLED" -eq 0 ]; then
    ABSENT_MARKER="$BACKUPS/settings.json.pilotfish-$STAMP.absent"
    ABSENT_TEMP="$BACKUPS/.pilotfish-settings-absent-$STAMP.tmp"
    if [ -e "$ABSENT_TEMP" ] || [ -L "$ABSENT_TEMP" ]; then
      echo "Stop: absence marker temporary path already exists: $ABSENT_TEMP" >&2
      exit 1
    fi
    WRITE_SETTINGS_ABSENT=1
  fi
fi
# CLAUDE.md backup: every run
if [ -e "$CFG/CLAUDE.md" ] || [ -L "$CFG/CLAUDE.md" ]; then
  CLAUDE_BACKUP="$BACKUPS/CLAUDE.md.pilotfish-$STAMP"
  CLAUDE_BACKUP_TEMP="$BACKUPS/.pilotfish-CLAUDE-$STAMP.tmp"
  pilotfish_backup_file \
    "$CFG/CLAUDE.md" "$CLAUDE_BACKUP" "$CLAUDE_BACKUP_TEMP" CLAUDE.md
fi
if [ "$WRITE_SETTINGS_ABSENT" -eq 1 ]; then
  if [ -e "$CFG/settings.json" ] || [ -L "$CFG/settings.json" ]; then
    echo "Stop: $CFG/settings.json appeared during absence marker creation." >&2
    exit 1
  fi
  if ! (set -C; : > "$ABSENT_TEMP"); then
    echo "Stop: settings.json absence marker creation failed." >&2
    exit 1
  fi
  if [ -L "$ABSENT_TEMP" ] || [ ! -f "$ABSENT_TEMP" ] || \
      [ ! -r "$ABSENT_TEMP" ] || [ -s "$ABSENT_TEMP" ]; then
    rm -f "$ABSENT_TEMP"
    echo "Stop: settings.json absence marker verification failed." >&2
    exit 1
  fi
  if [ -e "$ABSENT_MARKER" ] || [ -L "$ABSENT_MARKER" ]; then
    rm -f "$ABSENT_TEMP"
    echo "Stop: absence marker destination already exists: $ABSENT_MARKER" >&2
    exit 1
  fi
  if ! mv "$ABSENT_TEMP" "$ABSENT_MARKER"; then
    rm -f "$ABSENT_TEMP"
    echo "Stop: settings.json absence marker publication failed." >&2
    exit 1
  fi
  if [ -L "$ABSENT_MARKER" ] || [ ! -f "$ABSENT_MARKER" ] || \
      [ ! -r "$ABSENT_MARKER" ] || [ -s "$ABSENT_MARKER" ]; then
    rm -f "$ABSENT_MARKER"
    echo "Stop: published settings.json absence marker verification failed." >&2
    exit 1
  fi
  if [ -e "$CFG/settings.json" ] || [ -L "$CFG/settings.json" ]; then
    rm -f "$ABSENT_MARKER"
    echo "Stop: $CFG/settings.json appeared during absence marker creation." >&2
    exit 1
  fi
fi
# Last check: settings.json must still match the approval (or still be a regular file or missing).
if ! pilotfish_check_approved_settings_target; then
  exit 1
fi
mkdir -p "$CFG/agents"
```

This block must exit `0` before Steps 3.2–3.4 may begin. If `$CFG/CLAUDE.md` exists but is a symlink, unreadable, or not a regular file, if `CLAUDE_CONFIG_DIR` is not absolute, if `$CFG/settings.json` exists (or is a symlink) but does not resolve to a readable regular file or has drifted from `PILOTFISH_APPROVED_SETTINGS_TARGET`, if `$CFG/settings.json` is a symlink and `PILOTFISH_APPROVED_SETTINGS_TARGET` is unset, if an existing source or retained backup cannot be copied and read-back verified, if a retained backup is not a readable regular file (or a retained `.absent` marker is non-empty or invalidly named), if a copy already in `$CFG/pilotfish-backups/` differs from its original in `$CFG/backups/`, if a baseline was only partially retired across the two backup folders, if `$CFG/settings.json` appears while creating an `.absent` marker, or if a required destination or temporary path collides, stop and do not change settings, agent files, or `CLAUDE.md`. If a source is removed while it is being backed up, the block keeps the copy that matched it and stops; run the block again. When `$CFG/settings.json` is a symlink to a readable regular file, the backup saves a regular non-symlink copy of its target's bytes and leaves the symlink untouched. A missing `$CFG/CLAUDE.md` requires no backup; on a fresh install with no `$CFG/settings.json` and no active baseline, the block records an empty `settings.json.pilotfish-<stamp>.absent` sentinel instead.

> **Note:** If `$CFG/settings.json` did not exist before a fresh install (fresh machine), Step 3.1 writes an empty sentinel `settings.json.pilotfish-<stamp>.absent` in `$CFG/pilotfish-backups/`. This marker prevents a rerun after Step 3.2 from mistaking pilotfish's new `settings.json` for a pre-install baseline, gives a future Uninstall evidence that the pre-install state had **no `model` key** (still confirmed with the user before removing `model`), and is retired to `settings.json.pilotfish-restored-<stamp>.absent` by Uninstall step 4. Also note in your final summary that `settings.json` was absent before install.

> **Note:** A settings backup named `settings.json.pilotfish-upgrade-<stamp>` was made when pilotfish was already installed and no earlier settings backup could be found. It holds pilotfish's values, not the pre-install state. Say so in your final summary.

> **Note:** A settings backup named `settings.json.pilotfish-restored-<stamp>` (or `settings.json.pilotfish-restored-<stamp>.absent`) is a baseline that an earlier Uninstall already used (Uninstall step 4). It is kept for reference only. It does not stop this install from saving a new baseline (or a new `.absent` marker).

### 3.2 settings.json — merge, key by key

Never rewrite the whole file; edit only these keys and preserve everything else:

| Key | Rule |
|---|---|
| `model` | If absent → set `"opus"`. If present and different → **ask** the user: keep their value, or switch to `"opus"` (a provider-resolved family alias; the isolated Claude Code 2.1.219 first-party Gate observed Opus 5; on 2.1.280 first-party, a session started with `--model opus` resolved to `claude-opus-5-5`, and so did the `model: opus` `verifier` role it dispatched, but exact resolution can vary by provider, account, and settings). Opus 5 is not recommended: on 2.1.280 its system prompt carries an injected instruction not to use the Agent tool unless the user, a CLAUDE.md file, or a skill asks, which Opus 5.5 does not receive and which the Plugin's SessionStart policy is neither. When the main session is pinned to `claude-opus-5`, `model: opus` roles were observed running as `claude-opus-5` too, so when the user's `model` is pinned to `claude-opus-5`, recommend switching it to `"opus"`: roles follow the main session's Opus version, and the switch avoids Opus 5 only where `"opus"` resolves to Opus 5.5, as observed on 2.1.280 first-party. Never replace an existing `best`, `fable`, full model ID, or other user choice without approval. If already `"opus"` → no change. |
| `fallbackModel` | If absent → add `["sonnet"]` (handles primary-model overload/unavailability). If present → leave it and note it in the summary. |
| `availableModels` | **Only if the key already exists** (it is an allowlist): ensure it contains `"opus"`, `"fable"`, `"sonnet"`, `"haiku"`, and the chosen main-model value — append whatever is missing. This keeps the documented `/model fable` opt-in reachable. If the key is absent → do not add it (absent = unrestricted, which is fine). |

If `$CFG/settings.json` is a symlink, re-verify immediately before editing that `$CFG/settings.json` is still a symlink resolving to the exact canonical target approved in Step 2 and that the resolved target is a writable regular file (`[ -f "$CANONICAL_TARGET" ] && [ -w "$CANONICAL_TARGET" ]`); stop if the target has drifted or is read-only. If the target's contents changed since Step 1, re-read and re-merge rather than overwriting external edits. Preserve the symlink and edit the resolved canonical target in place — never rename or move a new regular file over `$CFG/settings.json` (which would replace the symlink and break dotfiles/Stow links), and never redirect `jq` output directly onto the same file (`jq ... "$TARGET" > "$TARGET"` truncates it before reading). If you use `jq`, first take a verified immediate pre-edit snapshot of the resolved target in a temporary file outside any external repo (for example via `mktemp`, verified with `cmp -s`), write the merged JSON to a second temporary file outside any external repo, validate it with `jq empty`, copy its bytes into the resolved target in place, and remove both temporary files only after the copy and `jq empty "$CFG/settings.json"` succeed so no stray files remain. If the in-place copy fails, keep both temporary files and stop: retry the copy from the validated temporary file or restore the target from that verified immediate pre-edit snapshot — never overwrite the whole target with a historical Step 3.1 baseline (which may omit later user edits; keep the baseline solely as evidence for restoring `model`). If the file did not exist before Step 3.2 (fresh install with an `.absent` marker), ask the user before removing a partial file. In all cases, keep the symlink intact and validate with `jq empty "$CFG/settings.json"` before continuing.

Validate afterwards: `jq empty "$CFG/settings.json"`.

> **Note:** `opus` is a family alias, not a full model pin; it follows the provider's current Opus version. Users can opt into Fable 5 with `/model fable`, or choose `"opus[1m]"` when they explicitly need the documented 1M alias. pilotfish does not replace those choices on later installs without approval.

### 3.3 Agent files

For each of the eight files in `templates/agents/`, write it to `$CFG/agents/<same-name>.md`:

| Existing state | Action |
|---|---|
| File doesn't exist, no `name:` collision (Step 1.3) | Write it |
| File exists, identical content | Skip (report as up-to-date) |
| File exists, different content | Show the diff, ask: overwrite (upgrade) or keep theirs |
| A *different* file declares the same `name:` | Stop and ask (see Step 1.3) — never install a second file with a duplicate `name` |

> **Note:** A user-level agent named `Explore` intentionally shadows Claude Code's built-in Explore subagent to pin exploration to Haiku. This is expected, not a conflict.

### 3.4 CLAUDE.md policy section

The canonical section content is [templates/claude-md.orchestration.md](../templates/claude-md.orchestration.md) — it already includes the begin/end markers.

Before writing, count the markers: `grep -c "pilotfish:begin" "$CFG/CLAUDE.md"`. The count must be `0` (fresh) or `1` (upgrade).

| Marker count | Action |
|---|---|
| File missing | Create it with the section as its content |
| `0` | Append the section at the end (or after the first `#` heading if the file has one — either is fine) |
| `1` | Replace exactly that one block, from its `<!-- pilotfish:begin -->` through its matching `<!-- pilotfish:end -->` inclusive (idempotent upgrade) |
| `>1` | **Stop and ask the user** — do not blind-replace; a greedy first-begin-to-last-end replacement could delete user content sitting between two marker pairs |

Do not modify anything outside the markers.

## Step 4 — Verify and hand off

1. Every path you wrote is under the `$CFG` resolved in Step 0, with the sole exception of the Step-2-approved canonical symlink target when `$CFG/settings.json` is a symlink outside `$CFG`. Re-run `echo "${CLAUDE_CONFIG_DIR:-$HOME/.claude}"` and compare it against your Step 2 plan. The checks below cannot catch a wrong root: they inspect whichever directory you just wrote to, so they pass either way.
2. `jq empty "$CFG/settings.json"` exits 0. If `$CFG/settings.json` was a symlink before Step 3, verify that it is still a symlink (`[ -L "$CFG/settings.json" ]`) with an unchanged raw link target resolving to the exact same canonical target, and that `[ -f "$CFG/settings.json" ] && [ -r "$CFG/settings.json" ]` holds.
3. `ls "$CFG/agents/"` shows all eight files.
4. The markers appear exactly once in `$CFG/CLAUDE.md`: `grep -c "pilotfish:begin" "$CFG/CLAUDE.md"` prints `1`.
5. Read the installed policy block and verify that it says existing named roles are invoked without `model`, while only truly ad-hoc agents with no named role definition receive an explicit invocation model.
6. Tell the user to **restart their Claude Code session**: Claude Code watches `$CFG/agents/`, but its watcher covers only directories that already existed when the session started, so a first install that creates that directory needs a restart to load the roles; the `model` setting applies on restart in either case. After restart, `/model` should show whichever value Step 3.2 left in `settings.json` — `"opus"` where it was absent or the user approved the switch, otherwise their preserved choice — and asking Claude "which subagent types are available?" should list the eight roles (scout, Explore, plan-verifier, security-reviewer, mech-executor, executor, verifier, security-executor). On Claude Code before 2.1.198 you can also run `/agents` to see them; that wizard was removed in 2.1.198.
7. Summarize what changed, what was skipped, and where the backups are (`$CFG/pilotfish-backups/`), including whether a settings backup is a pre-install baseline, an `.absent` marker (when `settings.json` did not exist before install), or an `-upgrade-` one.

## Uninstall

On request, reverse the three targets:

1. Delete the eight files from `$CFG/agents/` (only ones whose content matches pilotfish templates — show a diff first if they were customized).
2. Remove the block from `<!-- pilotfish:begin -->` through `<!-- pilotfish:end -->` (inclusive) in `$CFG/CLAUDE.md`; delete the file only if that leaves it empty and the user confirms.
3. In `$CFG/settings.json`: restore `model` from the **oldest** active baseline settings backup — either `settings.json.pilotfish-<YYYYMMDD-HHMMSS>` or `settings.json.pilotfish-<YYYYMMDD-HHMMSS>.absent` — in `$CFG/pilotfish-backups/`. For an install made before backups moved there, also look in `$CFG/backups/`. Never restore from a `settings.json.pilotfish-upgrade-*` backup: it was made from a settings file pilotfish had already changed. Never restore from a `settings.json.pilotfish-restored-*` backup: an earlier Uninstall already used it, and the settings may have changed since. Before trusting any chosen baseline, verify it is a readable regular non-symlink file; if it is a `settings.json.pilotfish-<YYYYMMDD-HHMMSS>.absent` sentinel, verify it is empty (`0` bytes) and stop if it is non-empty, unreadable, or a symlink. If both a regular baseline and an `.absent` sentinel share the oldest timestamp, or if the oldest regular baseline is not valid JSON, **stop and ask the user** rather than guessing. When the oldest active baseline is a valid `.absent` sentinel, show its path to the user as evidence that `$CFG/settings.json` did not exist before install (no `model` key), get confirmation, and **remove** the `model` key. For a regular baseline, show the user the backup's path and its `model` value and get confirmation before restoring, because a backup made by an older install during an upgrade can hold pilotfish's own value and cannot be told apart by its name; if the baseline backup has no `model` key, **remove** the `model` key instead of leaving the pilotfish value. If no baseline backup exists (including older installs that never wrote `.absent`), the pre-install value is unknown, not necessarily absent: say so, show the current `model` value, and ask whether to remove `model` or keep it. If the user declines the restore, ask the same question. If `$CFG/settings.json` is a symlink, disclose both `$CFG/settings.json` and its canonical resolved target path (explicitly noting when the target lies outside `$CFG`; if another `$CFG` profile shares that external target, confirm before changing `model`), re-verify target identity and writability before writing, preserve the symlink, and update the resolved canonical target in place using the same safe write rules as Step 3.2 (take a verified immediate pre-edit snapshot outside any external repo before writing; never replace the symlink and never truncate in place via `jq ... "$TARGET" > "$TARGET"`). If an in-place copy fails, keep both temporary files and stop: retry the copy from the validated temporary file or restore the target from that verified immediate pre-edit snapshot — never overwrite the whole target with the historical baseline (keep the baseline solely as evidence for restoring `model`), keeping the symlink intact and validating with `jq empty "$CFG/settings.json"` before continuing. Remove `fallbackModel` if the user doesn't want it. Leave `availableModels` additions in place unless asked — they are harmless.
4. After step 3, whatever the user chose there, run this block. It renames every active baseline settings backup in both folders to `settings.json.pilotfish-restored-<stamp>` (and every active `settings.json.pilotfish-<stamp>.absent` marker to `settings.json.pilotfish-restored-<stamp>.absent`), so that a later install saves a new baseline instead of reusing this one. It deletes nothing. If `CLAUDE_CONFIG_DIR` is not absolute, if any active baseline or `.absent` marker is invalid (symlink, unreadable, non-regular, malformed `.absent` name, or non-empty `.absent`), or if a target name already exists, it stops before renaming anything; show the user the message.

```bash
set -eu

CFG="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"   # Step 0
case "$CFG" in
  /*) ;;
  *) echo "Stop: CLAUDE_CONFIG_DIR must be absolute." >&2; exit 1 ;;
esac
for PASS in check rename; do
  for USED_BASELINE in "$CFG/pilotfish-backups"/settings.json.pilotfish-* \
      "$CFG/backups"/settings.json.pilotfish-*; do
    if [ ! -e "$USED_BASELINE" ] && [ ! -L "$USED_BASELINE" ]; then
      continue
    fi
    USED_NAME=${USED_BASELINE##*/}
    case "$USED_NAME" in
      settings.json.pilotfish-upgrade-*|settings.json.pilotfish-restored-*) continue ;;
    esac
    RESTORED_NAME="settings.json.pilotfish-restored-${USED_NAME#settings.json.pilotfish-}"
    RESTORED="${USED_BASELINE%/*}/$RESTORED_NAME"
    if [ "$PASS" = check ]; then
      if [ -L "$USED_BASELINE" ] || [ ! -f "$USED_BASELINE" ] || [ ! -r "$USED_BASELINE" ]; then
        echo "Stop: baseline must be a readable regular file: $USED_BASELINE; nothing was renamed." >&2
        exit 1
      fi
      case "$USED_NAME" in
        settings.json.pilotfish-[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]-[0-9][0-9][0-9][0-9][0-9][0-9].absent)
          if [ -s "$USED_BASELINE" ]; then
            echo "Stop: baseline absence marker must be empty: $USED_BASELINE; nothing was renamed." >&2
            exit 1
          fi
          ;;
        *.absent)
          echo "Stop: invalid baseline absence marker: $USED_BASELINE; nothing was renamed." >&2
          exit 1
          ;;
      esac
      if [ -e "$RESTORED" ] || [ -L "$RESTORED" ]; then
        echo "Stop: $RESTORED already exists; nothing was renamed." >&2
        exit 1
      fi
    else
      mv "$USED_BASELINE" "$RESTORED"
    fi
  done
done
```
