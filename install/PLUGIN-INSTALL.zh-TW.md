# pilotfish macOS 與 Linux Plugin 安裝指南

[English](./PLUGIN-INSTALL.md)

> Plugin 適用於 macOS 與 Linux。依據[官方系統需求](https://code.claude.com/docs/en/setup#system-requirements)（查核日期 2026-08-22），Linux 需要 Ubuntu 20.04+、Debian 10+ 或 Alpine Linux 3.19+，並且 Claude Code 本身已能在官方支援範圍內正常運作。macOS 搭配 Claude Code 2.1.239 已有 live observation；Linux 僅完成 contract qualification，未經測試、驗證或 live observation。Windows 不在範圍內。Ambient activation 需要 SessionStart hooks。Plugin 不主張 stable reliability、跨版本相容性或 runtime namespace-collision proof。

Plugin 不可與 legacy global install 共存。若有效的 user `CLAUDE.md` 包含 pilotfish 的標準 markers 或已知 legacy policy header，Plugin hook 會 fail closed：不輸出 policy，並要求先完成遷移。

## 目錄

- [安裝前檢查](#安裝前檢查)
- [從 global v1 遷移](#從-global-v1-遷移)
- [安裝前選擇主模型](#安裝前選擇主模型)
- [安裝到 user scope](#安裝到-user-scope)
- [Plugin 出貨的角色](#plugin-出貨的角色)
- [更新](#更新)
- [停用或重新啟用](#停用或重新啟用)
- [移除](#移除)
- [手動 rollback](#手動-rollback)
- [疑難排解](#疑難排解)

## 安裝前檢查

執行以下可直接貼上的 POSIX `/bin/sh` preflight。它會執行 `claude --version`，只接受第一個 token 為數字格式 `X.Y.Z`，並要求 Claude Code 2.1.219 或更新版本。這個最低版本比已驗證能強制 agent `tools` allowlists 的 baseline 更新；不要安裝只有 prompt 的近似版本，因為 read-only 的 `plan-verifier` 與 `security-reviewer` roles 依賴這些 allowlists。

若 `CLAUDE_CODE_SUBAGENT_MODEL` 非空，preflight 也會拒絕繼續，且不會輸出其值，因為這個變數會覆蓋所有 agent 的 `model` frontmatter。請自行 unset 後重跑，不要讓 installer 默默修改呼叫端環境。

同一個 preflight 會解析有效的 user configuration root，並在不輸出 `CLAUDE.md` 內容的情況下檢查 legacy global policy。若 `CLAUDE_CONFIG_DIR` 非空，必須是 absolute path；否則 Claude Code 使用 `$HOME/.claude`。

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

只有在指令輸出 `No legacy global pilotfish policy detected.` 後才能繼續；任何其他結果都代表 fail closed。

## 從 global v1 遷移

最簡單的方式，是讓 Claude Code 從已審閱的本地 pilotfish checkout 執行遷移。請在該 checkout 中啟動 Claude Code，貼上以下 prompt：

```text
請讀取這個 checkout 中的 install/PLUGIN-INSTALL.zh-TW.md 與
install/AGENT-INSTALL.md，嚴格依照這兩份 runbook，把我既有的 global
pilotfish v1 安裝遷移成 user-scope pilotfish Plugin。

請先解析有效的 Claude configuration root，並執行 read-only preflight。顯示
解析後的 root、預定的 timestamped backup path，以及將要修改的確切檔案與
settings，然後只向我要求一次批准。若 settings.json 是 symlink，請在該次要求中
顯示該 link 與其 target。批准後，先建立該 backup，
並進行 read-back verification。若任何必要的 backup copy 或 verification 失敗，
請在移除或安裝任何內容之前停止。只有 verified backup 成功後，才能移除 legacy
pilotfish policy block、未經修改的 pilotfish agent files，以及可歸因於該安裝
的 settings；保留所有無關的設定與檔案。如果 agent file 曾被自訂，或 ownership
不明，請停止並顯示差異，不要刪除。重新執行 preflight，將
pilotfish@pilotfish 安裝到 user scope，驗證已安裝的 Plugin，最後告訴我重啟
Claude Code。不要輸出 credentials，也不要在仍有 legacy policy 時安裝 Plugin。
```

除非 AI 發現自訂內容或無法確認的 legacy state，或 `settings.json` 的 target 已變更，否則只需要這一次寫入批准。以下是對應的手動操作。

若 `$CFG/settings.json` 是 symlink（例如由 GNU Stow 建立），請在執行 backup block 前先取得其 target 的批准。若它不是 symlink，請略過以下步驟，並讓 `PILOTFISH_APPROVED_SETTINGS_TARGET` 保持 unset。`CLAUDE.md` 是 symlink、`agents/` 是 symlink，或 `agents/` 內有任何 symlink 或非 regular file 的特殊檔案（例如 FIFO、socket、device node），一律會讓 backup 停止並顯示違規路徑，在未移除或修改任何內容前保留既有設定不變。

1. **解析 target。** 依照 [legacy Step 1](./AGENT-INSTALL.md#step-1--preflight-read-only) 第 2 項，沿著整條 link chain 解析到 canonical target。結果是 `realpath` 輸出的完整實體路徑。遇到以下任一情況，請停止：
   - Link 是 dangling、形成 loop，或最終不是可讀取的 regular file。
   - Target 不是有效的 JSON。不要輸出其內容。
   - Uninstall 將修改 settings，但 target 不可寫入。否則 Uninstall 步驟 1 與 2 會先刪除檔案，接著步驟 3 才失敗。
   - 路徑包含 newline 或其他 control character。
2. **要求批准。** 在同一次批准中顯示 link 與 target。若 target 位於 `$CFG` 的實體路徑之外，請明確說明。請說明這次修改會變更其他 profile 或機器可能共用的檔案。請說明 backup 是會長期保留的 plain copy，並包含 `env` 中的 secrets。
3. **把已批准的路徑交給 block。** 在 block 之前，以獨立一行寫入 `PILOTFISH_APPROVED_SETTINGS_TARGET='<已批准的路徑>'`，並在同一次 shell invocation 中執行。不要 export。路徑中的每個 `'` 都要寫成 `'\''`。只能使用使用者為這次遷移批准的確切路徑。絕對不要重新計算。絕對不要沿用先前安裝的值。
4. **若 block 停止。** 若它回報不同的路徑，請顯示該路徑並重新取得批准。

這個變數只能證明 link 仍解析到該路徑，不能證明使用者已批准。

移除任何內容前，先備份有效設定：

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

只有 backup block 以 `0` 結束時才能繼續。若任何 copy 或 read-back verification 失敗，請在 legacy removal 或 Plugin installation 之前停止，並保持原始 configuration 不變。

若已批准的遷移備份了身為 symlink 的 `$CFG/settings.json`，請在反安裝前多做一次檢查：確認 `$CFG/settings.json` 仍是 symlink（若已被一般檔案取代或移除，請停止）。就在 Uninstall 步驟 1 之前，請再次檢查 link、target、可寫入性與 JSON。若有任何一項與使用者批准的內容不同，請停止並重新詢問。在 Uninstall 步驟 3 中，請修改同一個已批准的 target。

接著依照 [legacy uninstall procedure](./AGENT-INSTALL.md#uninstall)：只移除相符的 pilotfish agent files、唯一的 `pilotfish:begin/end` block，以及可歸因於該次安裝的 settings values。保留使用者自訂檔案與無關設定。重新執行上方 preflight；只有在輸出 no-legacy diagnostic 後才能繼續。

## 安裝前選擇主模型

Plugin 不會修改 `settings.json`。執行安裝指令前，請在每個要使用 Plugin 的 project 中重複以下檢查：使用 `/status` 找出有效的 managed、local（`.claude/settings.local.json`）、project（`.claude/settings.json`）與 user settings，再確認有效的 model picker 包含所有隨附 role-model aliases：`"opus"`、`"sonnet"` 與 `"haiku"`。`scout` 使用 `"haiku"`；依 Claude Code changelog，2.1.293 起會解析為 Haiku 5.5（已在 2.1.294 實測），較舊的 client 則是 Haiku 4.5（已在 2.1.287 實測）。

User、project 與 local 的 `availableModels` arrays 會合併並去除重複項目。先計算它們有效的 non-managed union。只有該 union 缺少隨附 alias 時，才由使用者明確批准，把每個缺少的 alias 加到一個適當、可編輯的 scope，並保留所有既有 entries；若另一個 scope 已提供 alias，請勿重複加入。Managed policy 優先級最高，可強制執行 lower scopes 無法放寬的嚴格 `availableModels` allowlist；若它排除任何隨附 alias，且 administrator 無法修改，請停止。請參考[官方 settings precedence](https://code.claude.com/docs/en/configuration#settings-precedence)。任何缺少隨附 alias 的有效 model set，都不足以證明所宣稱的 tiering。

接著，由使用者明確批准以下其中一種主模型選擇，並在每個預定 project 中使用 `/status` 確認有效主模型是 Opus：

| 選擇 | 操作與限制 |
|---|---|
| Persistent | 將 `"model": "opus"` merge 到目前設定 `model` 的最高優先級 editable scope：local、project 或 user，並保留其他所有 key。若 editable scopes 都沒有設定 `model`，且 managed selection 未阻止 persistent setup，請明確批准在 user `$CFG/settings.json` 建立或 merge `"model": "opus"`。低優先級 user setting 無法覆蓋 project 或 local model selection。Managed non-Opus `model` 仍是 startup default，因此僅設定此選項不足以證明 persistent Opus selection。 |
| Per session | 不修改 persistent settings，每次啟動 pilotfish session 時明確使用 `claude --model opus`。Model selection 是 generic settings precedence 的已記錄 key-specific exception：`--model` 會在該 session 覆蓋任何 settings file 的 `model` value。它仍受 managed `availableModels` 與 organization model restrictions 限制，因此仍須通過上述 effective-scope checks。請參考[官方 model configuration](https://code.claude.com/docs/en/model-config)與[命令列 override 行為](https://code.claude.com/docs/en/configuration#the-command-line-overrides-your-files-for-one-session)。 |

本節中修改的每個 settings file 都適用同一條規則：不論是 user、project 或 local，也不論修改 `model` 或 `availableModels`。讀取檔案前，先解析 canonical target。若它不是預期的路徑，代表該檔案或 `.claude` 等上層資料夾是 symlink，此時適用本規則的其餘部分。若 target 是 dangling、形成 loop，或不是 regular file，請停止。檔案不存在與 dangling link 不同。若檔案不存在、本身不是 symlink，且其資料夾解析到既有的目錄，請顯示將建立該檔案的實體路徑。取得批准後，在該路徑建立檔案。絕對不要輸出非預期的內容。顯示 link 與 canonical target。若 target 位於 project 或 `$CFG` 之外，請明確說明。接著取得批准。依照 [legacy Step 3.2](./AGENT-INSTALL.md#32-settingsjson--merge-key-by-key) 的安全寫入規則，以 canonical path 就地修改 target。保留 link，絕對不要用新檔案 rename 覆蓋它。修改後，確認 link 與其 raw target 都沒有改變。若 target 不可寫入、已變更，或與其他 profile 共用，請停止並詢問。

只有在 managed `availableModels` 或其他 organization restriction 阻止選擇 Opus，或完成所選設定後 `/status` 仍未確認有效 Opus main 時才停止。不要默默修改 configuration。若使用者保留 non-Opus main model，Plugin 仍可能安裝並載入，但不能宣稱已建立 advertised Opus-main tiering。

## 安裝到 user scope

若要使用目前的 marketplace branch：

```bash
claude plugin marketplace add --scope user Nanako0129/pilotfish
claude plugin install --scope user pilotfish@pilotfish
```

若要使用已審閱的 immutable release，將 `X.Y.Z` 換成同一個版本，並把 marketplace pin 到該 repository tag：

```bash
claude plugin marketplace add --scope user Nanako0129/pilotfish@vX.Y.Z
claude plugin install --scope user pilotfish@pilotfish
```

若 Claude Code 詢問，請檢查並接受宣告的 SessionStart hook。接著重啟 Claude Code；只完成安裝不會在目前 process 啟用 hook。

## Plugin 出貨的角色

Plugin 出貨七個帶 namespace 的角色：`pilotfish:scout`、`pilotfish:plan-verifier`、`pilotfish:security-reviewer`、`pilotfish:mech-executor`、`pilotfish:executor`、`pilotfish:verifier`、`pilotfish:security-executor`。

各角色的 `effort` 是建議預設值。在 Claude Code 2.1.292 以上，policy 會要求主 session 每次委派時依任務傳入 Agent tool 的 `effort`，審查角色另有下限：`pilotfish:verifier` 與 `pilotfish:plan-verifier` 不低於 `medium`，`pilotfish:security-reviewer` 不低於 `high`。較舊的 client 沒有這個參數；在 2.1.287 上實測一次（用的是加入下限之前的 policy），主 session 沒有傳入 effort，委派正常完成，推測是以角色預設值執行。依 Claude Code 的 sub-agents 文件，若設定了 `CLAUDE_CODE_EFFORT_LEVEL`，它會蓋過兩者。

README 角色表裡的第八個角色 `Explore` **不在**出貨範圍內，這是刻意的，而且就算出貨也不會生效。Claude Code 會以檔名在 plugin 的 namespace 下命名 agent，因此 `agents/Explore.md` 會載成 `pilotfish:Explore`，覆寫不到任何東西（見 [plugins reference](https://code.claude.com/docs/en/plugins-reference)）。plugin 的 `agents/` 也是優先序最低的來源，低於 `~/.claude/agents/`（見 [subagents](https://code.claude.com/docs/en/sub-agents)）。覆寫內建 `Explore` 是 user 層或 project 層的機制；legacy global install 用得到，Plugin 用不到。

在 Plugin 路徑下，內建 `Explore` 仍然繼承主 session 模型——主 session 是 Opus 時，等於把最廉價的工作量跑在最昂貴的模型上。若這件事有影響，有兩個選項：

| 選項 | 你會得到什麼 | 邊界在哪 |
|---|---|---|
| 偵察工作改為指名 `pilotfish:scout`（`model: haiku`、`effort: low`、`tools: Read, Glob, Grep`） | 與 `Explore` 覆寫相同的 Haiku 層級，以及同樣被強制的唯讀介面 | 它是另一個角色，不是覆寫。只有指名它的呼叫會被分流；任何仍然走內建 `Explore` 的路徑照樣跑主模型 |
| 自行放一份 `~/.claude/agents/Explore.md` 並設 `model: haiku` | 對內建角色的真正覆寫：任何會走到 `Explore` 的呼叫都適用，不限於指名某個角色的呼叫 | 這份檔案在 Plugin 之外、由你自己維護，而且只有在沒有更高優先序的同名定義時才會勝出——managed settings、`--agents` 與專案層 `.claude/agents/` 的優先序都在 `~/.claude/agents/` 之上。Claude Code 會監看這個目錄，編輯後數秒內生效；只有在你第一次建立它時，或 session 以 `--disable-slash-commands` 啟動時才需要重啟 |

## 更新

若安裝的是可變動的 current marketplace branch：

```bash
claude plugin marketplace update pilotfish
claude plugin update --scope user pilotfish@pilotfish
```

若 pin 到 immutable release，`marketplace update` 會刻意留在該 tag。要移動到已審閱的 release `vX.Y.Z`，請明確替換已註冊的 tag：

```bash
claude plugin uninstall --scope user pilotfish@pilotfish
claude plugin marketplace remove --scope user pilotfish
claude plugin marketplace add --scope user Nanako0129/pilotfish@vX.Y.Z
claude plugin install --scope user pilotfish@pilotfish
```

兩種路徑都要在完成後重啟 Claude Code。只更新 marketplace 不會同時更新已安裝的 Plugin。

## 停用或重新啟用

```bash
claude plugin disable --scope user pilotfish@pilotfish
# restart Claude Code

claude plugin enable --scope user pilotfish@pilotfish
# restart Claude Code again
```

Disable/enable state 會在新的 Claude Code process 生效。停用 hook 不是 security boundary；不要同時重新安裝 legacy global policy。

## 移除

```bash
claude plugin uninstall --scope user pilotfish@pilotfish
claude plugin marketplace remove --scope user pilotfish
```

重啟 Claude Code。第一個指令移除已安裝的 Plugin；第二個指令移除其 marketplace registration。

## 手動 rollback

對第一個支援 Plugin 的 release，rollback 代表移除 Plugin 與 marketplace：

```bash
claude plugin uninstall --scope user pilotfish@pilotfish
claude plugin marketplace remove --scope user pilotfish
```

重啟 Claude Code。若要恢復 legacy global installation，只能依照 legacy runbook 還原遷移時建立且已審閱的 backup；絕對不要同時使用兩種安裝方式。該 backup 位於 `$CFG/pilotfish-backups/pilotfish-global-<stamp>/`；在 backup 移到該處之前進行的遷移，則把它留在 `$CFG/backups/pilotfish-global-<stamp>/`（若仍存在）。

若 `$CFG/settings.json` 是 symlink，絕對不要把 backup 中的 `settings.json` 複製覆蓋它，也絕對不要用 rename 覆蓋它。複製會遺失遷移後新增的 key。Rename 會取代該 link。只 merge 回遷移時移除或變更的 key（`model`、`fallbackModel`、`availableModels`）。Backup 是這些 key 的證據，不是替換用的檔案。若 backup 沒有 `model` key，但目前的 settings 有，請顯示目前的值，並詢問要移除或保留。

1. 顯示 link 與其 canonical target。Backup 不會記錄它來自哪個檔案。請使用者確認 link 仍指向遷移時使用的檔案。若不是，或使用者不確定，請停止。顯示每個 key 目前的值與還原後的值。接著取得批准。
2. 將已批准的 key merge 到 target。對於 `availableModels`，只加入缺少的 entries，絕對不要取代整個 list。
3. 以上兩個步驟都要遵守[安裝前選擇主模型](#安裝前選擇主模型)中的 symlink 規則：相同的停止條件、相同的安全寫入規則，以及修改後相同的 link 檢查。

從第二個支援 Plugin 的 release 開始，請選擇先前版本 `A.B.C`，其 root `vA.B.C` 與 Plugin `pilotfish--vA.B.C` tags 必須指向同一個已審閱的 pilotfish version。接著從該 immutable root tag 重新安裝：

```bash
claude plugin uninstall --scope user pilotfish@pilotfish
claude plugin marketplace remove --scope user pilotfish
claude plugin marketplace add --scope user Nanako0129/pilotfish@vA.B.C
claude plugin install --scope user pilotfish@pilotfish
```

重啟 Claude Code。不可混用 root release tag 與不同版本的 Plugin tag。

## 疑難排解

若 startup 顯示以下 diagnostic，代表 hook 刻意沒有輸出 sentinel 或 policy：

```text
pilotfish Plugin blocked: legacy global pilotfish detected. Follow https://github.com/Nanako0129/pilotfish/blob/main/install/PLUGIN-INSTALL.md#migrate-from-global-v1 to migrate, then restart Claude Code.
```

使用 Preflight 解析出的有效 config root，完成備份與 legacy uninstall，再重新啟動。Relative `CLAUDE_CONFIG_DIR`、缺少 absolute `HOME`、無法讀取 `CLAUDE.md`，或 config-probe error，也會阻止 policy emission，直到問題修正為止。

每次 SessionStart 也會重新檢查 `CLAUDE_CODE_SUBAGENT_MODEL`。若其值非空，hook 不會輸出該值、sentinel 或 policy；請從啟動環境 unset，然後重新啟動或 relaunch Claude Code。
