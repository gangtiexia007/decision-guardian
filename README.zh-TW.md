# Gemini Decision 2 Guardian (`v2.7.1`)

[English](README.md) · [简体中文](README.zh-CN.md) · **繁體中文**

[![Release](https://img.shields.io/badge/release-v2.7.1-2563eb?style=flat-square)](https://github.com/gangtiexia007/decision-guardian/releases/tag/v2.7.1)
[![License: MIT](https://img.shields.io/badge/license-MIT-10b981?style=flat-square)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.9%2B%20%7C%20zero%20deps-f59e0b?style=flat-square)](scripts/guardian.py)
[![Powered by](https://img.shields.io/badge/Gemini%20Decision%202-0%20output%20tokens-8b5cf6?style=flat-square)](https://ai.google.dev/)
[![Antigravity Plugin](https://img.shields.io/badge/Antigravity-global%20plugin-0ea5e9?style=flat-square)](plugin.json)

![Gemini Decision 2 Guardian](assets/social-preview.png)

> 專為 **Antigravity** 打造的全域「AI 神經反射層」外掛 —— 基於 Google `gemini-decision-2`（`v1beta/decisions`，**$0.10 / 1M 輸入 tokens，0 輸出 tokens，平均約 450ms**），純 Python 標準函式庫零第三方依賴，嚴格 Fail-Open，全鏈路出站密鑰去敏。

---

## 為什麼需要這個外掛？

長期重度使用 AI 程式開發與任務 Agent 時，最拖垮體驗的往往不是模型智商上限，而是以下 5 類高頻退化問題：

1. **思考偷懶**：提案時泛泛而談、抄近路敷衍，甚至把系統本來能自動判斷的工作丟給使用者（例如要使用者手打 `@` 魔法口令或手動切換開關）。
2. **執行偷懶**：程式碼中留下 `TODO` / `FIXME` / `pass` 空殼 / `... 其餘省略` / 假資料；任務清單還沒做完就提前收工；改完程式碼或前端頁面不編譯、不測試、不預覽就直接宣稱完成；聊久了忘記前面立下的限制，或順手改到無關檔案。
3. **上下文失控**：長對話累積到 300K–500K 後回應變慢、注意力渙散；但若在 512K 視窗才用到 25% 就急著壓縮，反而會打碎提示詞快取（Prompt Cache），把剛讀進腦中的程式碼細節壓到失憶。
4. **無窮迴圈空轉**：Agent 遇到環境或權限報錯時反覆重試相似指令，原地打轉白白消耗額度。
5. **會話與能力管理混亂**：數十個並行會話標題雜亂難找；本機裝了大量 Skills 或 `Context Mode` 沙盒降噪工具，主模型卻經常忘記呼叫。

**設計理念**：與其往主模型系統提示詞硬塞數千字「拜託別偷懶」的長篇規範（反而佔用注意力讓模型變笨），不如只保留 **~220 字極簡底線規則**（`rules/AGENTS.md`），再於 Antigravity 生命週期掛鉤（Hooks）上掛載一層 **0 輸出 token 的高速校準判定器（`gemini-decision-2`）**——讓它擔任「神經反射層」，在每輪動手前負責路由與防呆、在交付前拿磁碟與工具實證做品質驗收，不合格直接打回重做。

---

## 架構與生命週期流轉

```mermaid
flowchart LR
    U["使用者訊息 / 新會話"] --> SS["SessionStart<br/>新會話自動分配<br/>專案遞增 01/02/03 中文標題"]
    U --> PI["PreInvocation<br/>上下文自適應提醒 · 會話分流<br/>Context Mode / Skill 路由 · 出招自審<br/>死迴圈熔斷 (invocation >= 3)"]
    PI --> M["Antigravity 主模型執行<br/>(原生工具審批 / 僅 ~220 字精簡規則)"]
    M --> ST["Stop 交付終審<br/>零口令自動分級 · 4 項硬取證<br/>思考層 & 執行層雙層反偷懶"]
    ST -->|"合格放行"| OUT["交付給使用者<br/>(+ 適時 /learn 沉澱提示)"]
    ST -->|"檢出缺陷 (自動返工 1~2 次)"| M
    M -.->|"可選 (預設關閉, 0ms 開銷)"| PT["PreToolUse<br/>極窄災備安全保鑣"]

    PI & ST -.-> D2["Gemini Decision 2 API<br/>0 輸出 token · ~450ms<br/>出站去敏 + 嚴格 Fail-Open"]
```

---

## 核心功能詳解

### 1. 雙層反偷懶品質檢核 & 零口令自動交付分級（`Stop` + `PreInvocation` + `rules/AGENTS.md`）

無需使用者記憶任何 `@嚴檢` / `@快答` 魔法前綴，系統會自動判別任務份量，從**思考層**與**執行層**雙向把關：

* **思考層防敷衍方案**：
  * **出招前自我反審（`PreInvocation`）**：偵測到架構設計、產品/商業策略、複雜功能或 UI 交付時，觸發 1 次極簡自審提示（同會話最多 1 次，絕不重複洗版），迫使主模型先砍掉「甩鍋給使用者」或「抄近路湊合」的薄弱設計。
  * **交付前硬紅線（`Stop`）**：專項偵測 `pushed_burden_to_user`（把系統可自動判斷/完成的工作丟給使用者手打口令或手動設定）與 `shallow_or_shortcut_solution`（淺層套話/抄近路未直擊根因），命中直接打回重寫。
* **零口令自動交付分級（`quality_judge.mode: "auto_bar"`）**：

| 自動推斷檔位 | 適用情境 | 最低綜合分 | 紅線打回門檻 | 最大自動返工 | 特別策略 |
| :--- | :--- | :---: | :---: | :---: | :--- |
| **`lightweight`** | 閒聊、概念問答、單行查詢、明確只要草稿/骨架 | `1.05` | `0.88` | `1` 次 | 自動略過吹毛求疵項（草稿/佔位/前端驗收等） |
| **`standard`** | 日常開發小幅修改、文件編修、常規分析排查 | `1.25` | `0.84` | `1` 次 | 全維度標準檢核 |
| **`production`** | 完整功能/模組交付、核心方案、上線級頁面/腳本 | `1.45` | `0.80` | **`2` 次** | 嚴查思考與執行全維度，允許連續返工打磨到位 |
| **`external_irreversible`** | 已執行寄信/發訊息/推送/部署/付費等不可逆外部操作 | `1.20` | `0.85` | **嚴鎖 `1` 次** | 防止重複外發重放；僅檢核遺漏、虛報與越界 |

* **4 項本機硬證據取證（不輕信模型自誇，直接檢驗磁碟檔案與工具軌跡）**：
  1. **未完清單攔截**：檢查 `update_steps` 是否仍有未完成（`pending`/`in_progress`）步驟卻宣稱完工。
  2. **磁碟原始碼偷懶掃描**：直接掃描本輪實際寫入磁碟的原始碼檔案，揪出未要求的 `TODO` / `FIXME` / `NotImplementedError`、孤立 `def ...: pass` 空殼函式、`... 其餘省略` 類省略註解與硬編碼 `mockData`/`dummyData`/`佔位資料`。
  3. **前端/UI 驗收查核**：修改 `.html/.css/.jsx/.tsx/.vue/.svelte` 等前端檔案卻未執行任何建置、型別檢查、測試或本機/瀏覽器預覽驗證時，直接標紅打回。
  4. **歷史約束防遺忘釘板 + 改超範圍偵測**：自動擷取本會話歷史中使用者立下的禁止項與糾偏（`PRIOR_SESSION_CONSTRAINTS`），防止長對話遺忘先前規定；同時核對本輪實際異動檔案清單，攔截擅自修改無關檔案的 Scope Creep。
* **任務專項加試**：依任務類型自動附加 `coding`（改碼未驗證）、`strategy_plan`（缺利弊權衡與明確立場）、`external_action`（外發缺真實回傳狀態核實）。
* **Swarm / 子智能體安全**：當 `fullyIdle == false`（背景子智能體或任務仍在執行）時，`Stop` 掛鉤 0ms 自動放行，不會誤打回等待狀態；同時將子智能體/Swarm 回報納入 `TOOL_EVIDENCE`，避免協調器彙整時被誤判「無證據虛報」。

---

### 2. 依模型視窗自適應的上下文提醒 & 智慧會話分流（`PreInvocation`）

* **依目前模型上下文視窗比例自適應的兩檔提醒（0ms 本機計算，不盲目製造焦慮）**：
  * 自動辨識目前會話模型視窗上限 —— **Gemini 系列（512K 視窗）** vs **Claude / GPT-4 / o-series（200K 視窗）**：

| 模型視窗 | 第一檔：溫和提示（`~47–50%`） | 第二檔：高水位提醒（`~68–70%`） |
| :--- | :--- | :--- |
| **512K**（Gemini 4 Neon / Carbon / Hydrogen 等） | **`240K`**（明確提示「若正在連續推進任務**無需打斷**，等目前階段收尾後再 `/compact`」） | **`350K`**（提示回應變慢與遺忘風險，建議於合適節點 `/compact` 或攜帶摘要換新會話） |
| **200K**（Claude Sonnet / Opus / Haiku 等） | **`100K`**（溫和提示，階段收尾再壓縮） | **`140K`**（高水位提醒） |

  * 同一檔位僅提醒一次，絕不洗版；執行 `/compact` 後上下文顯著回落時，自動歸零檔位狀態以便未來再次達高水位時正常觸發。
* **自動拉起新會話與智慧模型選檔（`session_guard.mode: "auto"`）**：
  * **全新獨立話題（`new_session_clean`）**：信心度 `>= 88%` 且對舊上下文依賴 `<= 25%` 時，自動呼叫 Antigravity 本機 `ConversationService` 拉起帶有專案遞增中文編號 + 智慧推薦模型檔位（`flash_lite` / `flash` / `pro`）的新會話，並暫停舊會話止損。
  * **同專案換階段平滑交接（`new_session_handoff`）**：上下文超過視窗 35%（512K 約 `180K+` / 200K 約 `80K+`）且確實展開獨立後續任務時，自動附帶關鍵檔案清單與交接摘要開啟新會話；**明確排除「剛定完方案確認開工」的情境**，避免準備寫碼時被強行切窗。
  * **隨時單輪跳過**：訊息以 `@stay`、`@继续` 或 `/` 開頭時自動略過會話分流檢查。

---

### 3. 新會話專案級遞增中文編號（`SessionStart` + `title_sync.py`）

* 每個全新會話在首輪結束前自動呼叫 `scripts/title_sync.py`，為其分配所屬專案的下一個兩位遞增編號（`01`、`02`、`03`…）與一眼看懂目標的精簡中文標題（`<=16` 字），例如 `11 接入 Decision 2 全域守護與質檢`。
* **歷史編號永不重排**：各專案序號持久化於 `logs/.project_seq.json`，封存或刪除舊會話不會打亂既有編號。
* **存量舊會話一鍵補編**：提供 `--sync-all` 預覽模式與 `--sync-all --apply` 批次補編號，異動前會自動將原始標題備份至 `logs/.title_backup_*.json`。

---

### 4. `Context Mode` 大輸出降噪聯動路由（`PreInvocation`）

* 自動偵測同級外掛目錄是否已安裝並啟用獨立的 [Context Mode](https://github.com/mksglu/context-mode) MCP 外掛（`../context-mode/mcp_config.json`）；**未安裝時 0 開銷自動略過**，維持本外掛純 Python 零依賴特性。
* 已安裝時，當 Decision 2 辨識出使用者需求涉及**大量測試/建置日誌、批次掃描儲存庫、大型 JSON/CSV/SQL 資料或長文件/網頁檢索**（信心度 `>= 85%`），自動提醒主模型優先使用 `ctx_execute` / `ctx_batch` / `ctx_index` / `ctx_search` 於本機沙盒過濾輸出，將龐大原文擋在上下文視窗之外（同會話最多提醒 1 次）。

---

### 5. 高頻領域 Skill 智慧路由 + 策略節流閥（`PreInvocation`）

* 自動辨識 9 大高頻專業領域並提醒主模型先讀取對應 Skill，避免自寫土法腳本繞路：
  * 飛書 / Lark / 妙搭（`lark-*`）、多媒體創作（`dreamina-canvas-cli` / `xyq-*`）、Google Ultra / Supergravity（Flow / Whisk / Colab / NotebookLM / Deep Research）、Gemini API / SDK、受限網頁讀取與瀏覽器自動化、3D 列印（`bambu-p3c-print`）、深度商業策略（`deep-strategy`）、外掛與應用全生命週期開發、Gmail。
* 同步支援**高負載唯讀檢索委派輕量模型（`flash`/`flash_lite`）**、**高影響異動先出方案**、**時效性事實先查再答**。
* **嚴格節流防變笨**：首輪最多注入 2 條策略提示，第 2 輪起每輪最多 1 條，同類 Skill / 自審 / Context Mode 提示同會話自動去重。

---

### 6. Agent 死迴圈熔斷器（`PreInvocation`, `invocationNum >= 3`）

* 當單輪工具呼叫深度達 `3` 步以上且累計錯誤 `>= 2` 次時，自動檢視近期工具軌跡；若判定 Agent 陷入原地重複試錯無進展（信心度 `>= 82%`），立即注入熔斷指令逼停盲目重試。
* 智慧區分兩種處置：**缺少權限/憑證/需求不明** → 要求直接向使用者說明卡點求助；**技術瓶頸** → 要求退一步唯讀診斷重新定位根因。
* 內建**無新錯冷卻視窗**（`cooldown_invocations: 6`）與**單輪最多檢查 3 次**上限，避免長任務高頻空轉呼叫外部 API。

---

### 7. 可選極窄災備安全保鑣（`PreToolUse`，預設關閉、0ms 零打擾）

* **`v2.7.0` 預設關閉**：已將 `PreToolUse` 拆分為獨立掛鉤 `decision-guardian-tool-guard`（`hooks.json` 中 `"enabled": false`）且 `config.json` 中 `tool_guard.enabled: false`，所有工具確認交回 Antigravity 原生審批，**零子行程啟動延遲、零額外彈窗**。
* **按需開啟極窄災備模式**：若希望額外加掛一層只攔真正災難的語意防線，只需將 `hooks.json` 的 `decision-guardian-tool-guard.enabled` 與 `config.json` 的 `tool_guard.enabled` 改為 `true`：
  * 日常開發、測試、建置、單檔清理（`rm -f`）與一般業務改碼全部 **0ms 直接放行**；
  * 僅攔截遞迴刪除非暫存目錄（`rm -r` / `rm -rf` / `--recursive`）、刪除系統/密鑰路徑（`/etc/`、`~/.ssh`）、萬用字元清盤（`rm -f *`）、`git push --force` / `git reset --hard`、`DROP TABLE`、竊密外傳，以及往非 `.env` 原始碼寫入明文真實密鑰。

---

### 8. Trellis 工作流相容、代理免疫與觀測複盤

* **Trellis（`mindfold-ai/Trellis`）自動零衝突適配**：偵測到工作區存在 `.trellis/` 時自動啟用相容模式 —— 0ms 放行 Trellis 腳手架指令，略過與 Trellis 重複的先出方案/開發 Skill 提示，同專案換階段不強切以保護 `/dev next` 與 `task.py` 閉環，並將 `.trellis/`、`.agents/project-memory/`、`docs/PROJECT-STATE.md` 排除在改超範圍與原始碼取證之外。
* **本機迴路代理免疫 + 404 負快取**：存取本機 Antigravity `ConversationService` 時顯式繞過系統代理（`ProxyHandler({})`），解決開啟 Clash / Surge / v2ray 等 HTTP 代理後連線 `127.0.0.1` 異常回傳 404 或高延遲的問題；對暫時性子智能體 ID 的 404 結果做 30 分鐘本機負快取。
* **高價值經驗沉澱提示**：`Stop` 階段自動辨識攻克疑難根因的回合，於下輪溫和提醒用 `/learn` 固化為長期經驗（含 5 輪冷卻）。
* **複盤報表 + 可複用開發 Skill**：內附 `scripts/guardian_report.py` 統計延遲、費用、打回分佈與隱式糾偏率，以及 `skills/decision-patterns/SKILL.md` 協助在自有 AI 應用中複用 Gemini Decision 2 設計模式。

---

## 快速安裝

### 環境需求

* 已安裝 **Antigravity**
* **Python 3.9+**（僅使用標準函式庫，無需 `pip install`）
* 一組 **Google AI Studio API Key**（可於 [Google AI Studio](https://aistudio.google.com/api-keys) 取得）

### 1. 下載並一鍵安裝

```bash
git clone https://github.com/gangtiexia007/decision-guardian.git
cd decision-guardian

# 全域安裝（推薦，所有專案自動生效）
./install.sh

# 或僅針對單一專案安裝（適合團隊共用）
./install.sh --workspace /path/to/your-project
```

> 升級重裝時，`install.sh` 會自動保留原有的 `.env` 密鑰與 `logs/` 歷史紀錄。

### 2. 填入 API Key

開啟 `~/.gemini/config/plugins/decision-guardian/.env`（單專案安裝則在 `<project>/.agents/plugins/decision-guardian/.env`），寫入：

```env
GEMINI_API_KEY=你的_Google_AI_Studio_API_Key
```

儲存後無需重啟 Antigravity，**下一輪對話（包含既有舊會話）立即熱生效**。

---

## 熱開關與核心設定（`config.json`）

修改 `config.json` 後**下一輪立即熱生效**，無需重啟：

| 設定路徑 | 預設值 | 說明 |
| :--- | :--- | :--- |
| `session_guard.mode` | `"auto"` | `auto`（高信心自動拉新會話）/ `assist`（僅提醒不自動切）/ `shadow`（僅紀錄日誌） |
| `session_guard.compact_alert_ratios` | `[0.475, 0.675]` | 依模型視窗比例自動換算兩檔提醒（512K ≈ `240K`/`350K`；200K ≈ `100K`/`140K`） |
| `session_guard.enable_context_mode_hint` | `true` | 偵測到同級 `context-mode` 外掛時，大日誌/大資料情境自動點名走沙盒 |
| `session_guard.enable_deep_craft_gate` | `true` | 出招前自我反審閘門（同會話最多觸發 1 次） |
| `session_guard.enable_skill_router` | `true` | 高頻領域 Skill 智慧路由 |
| `quality_judge.mode` | `"auto_bar"` | `auto_bar`（零口令自動分級打回）/ `shadow`（僅評分紀錄不打回） |
| `quality_judge.enable_code_forensics` | `true` | 磁碟原始碼偷懶標記掃描（`TODO`/`pass` 空殼/省略號/假資料） |
| `quality_judge.enable_checklist_forensics` | `true` | 未完成 `update_steps` 清單攔截 |
| `quality_judge.enable_frontend_verify_check` | `true` | 前端/UI 異動未建置/未預覽核查 |
| `quality_judge.enable_prior_constraints` | `true` | 同會話歷史約束防遺忘釘板 |
| `quality_judge.enable_scope_creep_check` | `true` | 未授權修改無關檔案偵測 |
| `loop_breaker.enabled` | `true` | Agent 原地打轉死迴圈熔斷器 |
| `tool_guard.enabled` | `false` | 可選災備安全保鑣（如需開啟，須同步將 `hooks.json` 的 `decision-guardian-tool-guard.enabled` 設為 `true`） |

---

## 常用維護指令

```bash
# 檢視近 7 天運行統計：呼叫量、平均延遲、打回維度、Skill 命中與估算費用
python3 ~/.gemini/config/plugins/decision-guardian/scripts/guardian_report.py --days 7

# 預覽所有未編號舊會話將分配的中文編號（僅預覽不修改）
python3 ~/.gemini/config/plugins/decision-guardian/scripts/title_sync.py --sync-all

# 套用專案遞增中文編號（自動先備份原標題至 logs/.title_backup_*.json）
python3 ~/.gemini/config/plugins/decision-guardian/scripts/title_sync.py --sync-all --apply
```

---

## 安全、隱私與成本說明

* **嚴格 Fail-Open**：未填 Key、網路逾時（預設 2.5s）、額度受限或 API 波動時，一律靜默放行，絕不阻塞主對話。
* **全鏈路出站去敏**：所有送往 Gemini Decision 2 的文字與本機 `logs/` 日誌均先經正規表示式去敏，自動遮罩 `Bearer`、`sk-*`、`ghp_*`、`AKIA*`、`AIza*`、`AQ.*`、`xox*`、JWT、PEM 私鑰及 `api_key/token/secret/password` 賦值。
* **憑證隔離**：`.env` 自動設為 `0600` 權限，`.env` 與 `logs/` 均已列入 `.gitignore`。
* **極低運行成本**：`gemini-decision-2` 僅依輸入 token 計費（約 **$0.10 / 1M input tokens**，0 輸出 token），日常高頻使用約 1,000 次判定僅花費數美分。

---

## 目錄結構

```text
decision-guardian/
├── plugin.json                    # Antigravity 外掛清單 (v2.7.1)
├── hooks.json                     # 生命週期掛鉤設定 (含預設關閉的獨立 tool-guard)
├── config.json                    # 門檻、檔位與熱開關設定
├── install.sh                     # macOS / Linux 一鍵安裝與無損升級腳本
├── LICENSE                        # MIT 開源授權
├── README.md                      # 英文主文件 (預設)
├── README.zh-CN.md                # 简体中文详细文档
├── README.zh-TW.md                # 繁體中文詳細文件
├── .env.example                   # API Key 設定範本
├── rules/
│   └── AGENTS.md                  # ~220 字精簡交付底線規則
├── scripts/
│   ├── run_guardian.sh            # 跨平台 Python 啟動器 (Fail-Open)
│   ├── guardian.py                # 核心判定與掛鉤處理引擎
│   ├── title_sync.py              # 專案遞增中文標題同步與備份工具
│   └── guardian_report.py         # 運行日誌、品質維度與費用複盤報表
└── skills/
    └── decision-patterns/
        └── SKILL.md               # 業務應用複用 Gemini Decision 2 設計模式指南
```

---

## 版本更新紀錄

### `v2.7.1`
* **修復 `Stop` 質檢 4,500 字長回答誤判截斷 Bug**：將送審草稿上限由 `4,500` 字提升至 `16,000` 字（可於 `config.json` 調整 `max_draft_chars`），使用者提問上限提至 `3,000` 字；超長時改採**保頭保尾省略中段**（`clip_preserve_ends` + `[HARNESS_EXCERPT_OMITTED_MIDDLE]` 標記），徹底消除 4,500+ 字詳盡回答被誤判 `truncated_logic` 打回的情況，同時真實中途截斷仍維持 ~99% 精準攔截。
* **複盤報表動態版本號**：`guardian_report.py` 改為自動讀取 `plugin.json` 目前版本。

### `v2.7.0`
* **新增 `Context Mode` 動態降噪路由**：自動偵測同級 `context-mode` MCP 外掛，大日誌/大資料/長文件情境自動引導沙盒過濾（同會話去重，未安裝零開銷）。
* **升級依模型視窗自適應上下文提醒**：自動區分 512K（`240K` 溫和 / `350K` 高水位）與 200K（`100K` / `140K`）模型視窗，取消過早的 120K 焦慮彈窗，`/compact` 回落後自動重設檔位；同步調高 `new_session_handoff` 門檻並排除「確認開工」誤切。
* **拆分並預設關閉 `PreToolUse` 保鑣**：零延遲、零誤攔彈窗（交回原生審批）；同步收窄可選保鑣正則，單檔 `rm -f` 0ms 放行。
* **強化本機通訊穩定度**：本機 `ConversationService` 請求繞過系統 HTTP 代理（免疫 Clash/Surge 等代理干擾），新增 30 分鐘子智能體 404 負快取；死迴圈熔斷新增無新錯冷卻與單輪上限。
* **完善三語詳細文件**：提供英文主文件（`README.md`）、簡體中文（`README.zh-CN.md`）與繁體中文（`README.zh-TW.md`）完整說明，並附 MIT 開源授權。
