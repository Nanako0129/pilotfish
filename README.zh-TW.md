# pilotfish 🐟

> 小而快的角色 agents 處理大量工作；前沿主 session 保留規劃、批准、整合與最終判斷。

**pilotfish** 是 [Claude Code](https://code.claude.com) 的多模型編排政策。
[macOS 與 Linux Plugin](./install/PLUGIN-INSTALL.zh-TW.md) 提供 hook-based ambient activation；
全域設定安裝則保留為 legacy alternative。Policy 以 `opus` family 作為主 session，
Sonnet 負責有界的執行，Haiku 負責偵察，風險觸發的 review 使用全新 Opus context。

[English](./README.md)

## 目錄

- [為什麼](#為什麼)
- [運作方式](#運作方式)
- [安裝](#安裝)
- [日常操作](#日常操作)
- [文件](#文件)
- [專案資訊](#專案資訊)

## 為什麼

Coding session 的大量 tokens 用在搜尋、重複修改、測試與文件，而不是前沿判斷。
pilotfish 把這些有界工作交給較便宜的角色，main session 仍對結果負責，並在重要
acceptance boundary 使用 fresh-context reviewer。

新安裝預設使用 `opus` alias；Fable 仍可用 `/model fable` 明確選擇。這是成本導向的
預設，不代表某個模型在所有任務都更好。理由與數據請見 [研究報告](./docs/research.zh-TW.md)、
[設計說明](./docs/design.md) 與 [#23](https://github.com/Nanako0129/pilotfish/issues/23)。

| Host 或用途 | 專案 |
|---|---|
| Claude Code 全域政策 | 本 repo |
| Claude Code 的 session-scoped GPT routing | [remora](https://github.com/Nanako0129/remora-cc) |
| Grok Build | [pilotfish-grok](https://github.com/Nanako0129/pilotfish-grok) |
| Antigravity CLI（`agy`），preview | 本 repo 的 [`plugin-agy`](./plugin-agy/README.md) |
| pi coding agent，preview | 本 repo 的 [`plugin-pi`](./plugin-pi/README.md) |
| Codex CLI | [pilotfish-codex](https://github.com/miyago9267/pilotfish-codex) |

## 運作方式

Plugin 透過 Claude Code 原生 Plugin lifecycle 封裝 policy 與 namespaced roles。
Legacy global install 則直接使用以下位置：

| 層級 | 安裝位置 | 責任 |
|---|---|---|
| Machine | `~/.claude/settings.json` | 主模型 alias 與 fallback chain |
| Roles | `~/.claude/agents/*.md` | 每個角色的模型、effort 與 capability boundary |
| Policy | `~/.claude/CLAUDE.md` | Dispatch、approval、verification 與長跑行為 |

如果設定了 `CLAUDE_CONFIG_DIR`，以上所有 `~/.claude/` 路徑都移到該設定根目錄。

```mermaid
flowchart TD
    U["你"] --> I
    subgraph MAIN["主 session — opus family alias"]
        I["互動形態
execute / explore_then_plan / co_discover"]
        I --> O
        O["Orchestrator
規劃 / 決策 / 撰寫規格 / 審查"]
    end
    O -->|偵察搜尋| S["scout
haiku · effort low"]
    O -.->|偵察搜尋, 僅 legacy| X["Explore
haiku · effort low"]
    O -->|挑戰 Plan| PV["plan-verifier
opus · 唯讀"]
    PV -->|READY / REVISE| O
    O -->|機械性規格| M["mech-executor
sonnet · effort low"]
    O -->|需判斷的實作| E["executor
sonnet · effort medium"]
    O -->|資安證據| SR["security-reviewer
opus · 唯讀"]
    SR --> O
    O -->|已批准資安實作| SEC["security-executor
opus · effort medium"]
    M --> V["verifier
opus · fresh context"]
    E --> V
    SEC --> V
    V -->|CONFIRMED / REFUTED / INCONCLUSIVE| O
```

| 角色 | 模型 | 預設 Effort | 用途 |
|---|---|---|---|
| `scout` | haiku | low | 唯讀 repo 偵察 |
| `Explore` | haiku | low | 不繼承主模型的廣域唯讀搜尋——僅 legacy global install（[原因](./install/PLUGIN-INSTALL.zh-TW.md#plugin-出貨的角色)） |
| `plan-verifier` | opus | medium | 批准前挑戰 Plan：`READY` 或結構化 `REVISE` |
| `security-reviewer` | opus | high | 批准前蒐集唯讀資安證據 |
| `mech-executor` | sonnet | low | 規格完整的機械性重複工作 |
| `executor` | sonnet | medium | 已批准且需要局部判斷的實作 |
| `verifier` | opus | medium | 實作後以 fresh context 反駁 outcome claim |
| `security-executor` | opus | medium | 已批准的資安敏感實作 |

各角色的 effort 是建議預設值，不是固定設定。policy 會要求主 session
每次委派時傳入 Agent tool 的 `effort`（Claude Code 2.1.292 以上才有），依任務的難度、模糊程度與出錯代價選擇：簡單查詢可以維持 `low`，困難的調查可以用 `high`。審查角色以預設值為下限：`verifier` 與 `plan-verifier` 不低於 `medium`，`security-reviewer` 不低於 `high`。
模型路由維持固定；依 Claude Code 文件，若設定了 `CLAUDE_CODE_EFFORT_LEVEL`，它會蓋過兩者（[證據](./benchmarks/effort-selection/README.zh-TW.md)）。

在 Baton 或 direct／delegated routing 前，pilotfish 依序採用第一個符合的互動形態：
結果或驗收不清楚時用 `co_discover`；否則，方向清楚且範圍廣或影響高時用
`explore_then_plan`；其餘結果清楚且有界的工作用 `execute`。這只改變 main session
如何與你合作，不會繞過風險或批准 gate。
三模式設計源自 [@miyago9267](https://github.com/miyago9267) 在
[pilotfish-codex 的 adaptive intent routing](https://github.com/miyago9267/pilotfish-codex/pull/14)；
詳見[設計說明](./docs/design.md#interaction-shape-before-worker-routing)。

小而穩定的工作留在主 session。較大的工作只有在角色拿到穩定、有界 contract，且委派
整體效益為正時才切分。Independent review 由風險觸發，不以檔案數量判定。精確 lifecycle
以 [政策範本](./templates/claude-md.orchestration.md) 為準，理由見 [設計說明](./docs/design.md)。

> ⚠️ **不保證自動委派。** Claude Code 較高優先級的指示可能壓制 Agent dispatch，
> user-level `CLAUDE.md` 無法覆蓋它。需要 lifecycle 時，請在 request 加上以下文字。

```text
Use pilotfish. Follow its dispatch brake: keep direct work in the main session
and call the named agents only when the policy selects delegation.
```

有邊界的結果與主張限制記錄在
[spontaneous-dispatch benchmark](./benchmarks/spontaneous-dispatch/README.zh-TW.md) 與
[`cue-free-tui.json`](./benchmarks/spontaneous-dispatch/cue-free-tui.json)。這些是行為觀察，
不是 dispatch rate，也不是 active system-prompt bytes 的證明。

## 安裝

### macOS 與 Linux Plugin

原生 user-scope marketplace 指令、從 global v1 遷移、更新、停用／啟用、移除與
rollback，請見 [Plugin 安裝指南](./install/PLUGIN-INSTALL.zh-TW.md)。Plugin
涵蓋 macOS 與 Linux。Linux 的最低版本是 Ubuntu 20.04+、Debian 10+ 或 Alpine Linux
3.19+，並要求其他部分可正常運作、且官方支援的 Claude Code 安裝；依據
[官方系統需求](https://code.claude.com/docs/en/setup#system-requirements)（查核日期
2026-08-22）。macOS 的 Claude Code 2.1.239 已有 live observation；Linux 僅完成
contract qualification，未經測試、驗證或 live observation。Windows 不在範圍內。
必須啟用 SessionStart hooks，且不可與 legacy global install 共存；Plugin 不主張
stable reliability、跨版本相容性或 runtime namespace collision proof。

### Antigravity CLI（preview）

給 `agy` 用的移植版放在 [`plugin-agy`](./plugin-agy/README.md)，角色 prompt 依
Gemini 的特性改寫。只在 macOS 的 agy 1.5.15、1.5.27 與 1.6.1 上觀察過，版本與
Claude Code Plugin 分開計算，也沒有上架 marketplace。從 checkout 安裝：

```bash
agy plugin install "$PWD/plugin-agy"
```

角色、模型層級、觀察結果與已知限制請見該 README（英文）。

### Legacy global install

Clone 已審閱的 release，從該 checkout 啟動 Claude Code，再要求它讀取本地 runbook：

```bash
git clone --branch v1.8.0 --depth 1 https://github.com/Nanako0129/pilotfish.git
cd pilotfish
claude
```

```text
Read the local file install/AGENT-INSTALL.md in the current checkout and follow
it to install pilotfish into my global Claude Code configuration. Show me the
full plan of changes and get my approval before writing anything.
```

> **Runtime 要求：** Claude Code **2.1.219 或更新版本**。安裝後請重啟 Claude Code，
> 讓 agents 目錄與 model 設定重新載入。

> ⚠️ **信任邊界：** policy 會載入未來每個 session。批准寫入前，請檢查釘選的 checkout、
> [agent templates](./templates/agents/)、[policy template](./templates/claude-md.orchestration.md)
> 與 [安裝 runbook](./install/AGENT-INSTALL.md)。不要為了從可變動的 raw URL 安裝而繞過
> WebFetch prompt-injection 防護。

| 目標 | 安裝內容 | 可還原 |
|---|---|---|
| `settings.json` | 補上缺少的 `model` 與 `fallbackModel`；既有 `availableModels` 白名單才會補必要 alias | 還原或移除 `model`；可移除 `fallbackModel`，白名單 additions 除非要求否則保留 |
| `agents/` | 八個角色 agent 檔 | 可 |
| `CLAUDE.md` | 一段有版本的 `pilotfish:begin/end` policy block | 可 |

Installer 可重複執行，寫入前會先顯示 merge plan。人類可讀的步驟、backup、名稱衝突、
verification、更新與移除都在 [install/AGENT-INSTALL.md](./install/AGENT-INSTALL.md)。

## 日常操作

| 任務 | 文件或方法 |
|---|---|
| 安裝、更新、停用或移除 macOS 與 Linux Plugin | [Plugin 指南](./install/PLUGIN-INSTALL.zh-TW.md) |
| 調整模型、effort、委派或 managed settings | [使用指南](./docs/usage.zh-TW.md) |
| 為單一任務或 session 啟用 pilotfish | [安裝 `/pilotfish` 或 CLI wrapper](./install/ACTIVATION-INSTALL.md) |
| 更新既有安裝 | [Runbook：Updating an existing install](./install/AGENT-INSTALL.md#updating-an-existing-install) |
| 查看版本變更 | [CHANGELOG.md](./CHANGELOG.md) |
| 只對一個專案停用 | 使用另一個 `CLAUDE_CONFIG_DIR`；詳見 [使用指南](./docs/usage.zh-TW.md#停用更新或移除) |
| 安全移除 | [Runbook：Uninstall](./install/AGENT-INSTALL.md#uninstall) |

要把移除交給 Claude Code：

```text
Read the local install/AGENT-INSTALL.md, resolve the Claude Code configuration
root exactly as Step 0 specifies, and follow its Uninstall section. In that
configuration root, remove the eight pilotfish agent files and policy block.
Show me the full removal and settings-restoration plan and get my approval
before writing.
```

## 文件

| 主題 | 文件 |
|---|---|
| 日常使用與疑難排解 | [docs/usage.zh-TW.md](./docs/usage.zh-TW.md) · [English](./docs/usage.md) |
| 架構與政策決策 | [docs/design.md](./docs/design.md) |
| PDD（`pdd-kit`）相容與 review 收斂規則（英文） | [docs/pdd-compatibility.md](./docs/pdd-compatibility.md) |
| 每條政策規則靠什麼強制（英文） | [docs/enforcement.md](./docs/enforcement.md) |
| agy 政策逐條對照（英文） | [docs/agy-parity.md](./docs/agy-parity.md) |
| 模型經濟與來源研究 | [docs/research.zh-TW.md](./docs/research.zh-TW.md) · [English](./docs/research.md) |
| 真實長 session field report | [docs/field-report-tokscale-2026-07.zh-TW.md](./docs/field-report-tokscale-2026-07.zh-TW.md) |
| 行為證據與主張限制 | [dispatch brake](./benchmarks/dispatch-brake/README.zh-TW.md) · [spontaneous dispatch](./benchmarks/spontaneous-dispatch/README.zh-TW.md) · [Baton activation](./benchmarks/baton-dispatch-effect/README.zh-TW.md) · [prompt compression](./benchmarks/prompt-compression/README.zh-TW.md) · [verifier boundary](./benchmarks/verifier-boundary/README.zh-TW.md) |
| 貢獻與證據契約 | [CONTRIBUTING.md](./CONTRIBUTING.md) |

## 專案資訊

pilotfish 採用 MIT 授權。Behavioral compatibility 主張需要付費模型 runs、fresh verification
與持續維護的證據；贊助會用於支付這些 Gates。

[![在 Patreon 支持 pilotfish](https://img.shields.io/badge/Support_on_Patreon-FF424D?style=for-the-badge&logo=patreon&logoColor=white)](https://www.patreon.com/cw/Nanako0129/membership)

[授權](./LICENSE) · [參與貢獻](./CONTRIBUTING.md)
