# Gemini Decision 2 Guardian (`v2.7.1`)

[English](README.md) · **简体中文** · [繁體中文](README.zh-TW.md)

[![Release](https://img.shields.io/badge/release-v2.7.1-2563eb?style=flat-square)](https://github.com/gangtiexia007/decision-guardian/releases/tag/v2.7.1)
[![License: MIT](https://img.shields.io/badge/license-MIT-10b981?style=flat-square)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.9%2B%20%7C%20zero%20deps-f59e0b?style=flat-square)](scripts/guardian.py)
[![Powered by](https://img.shields.io/badge/Gemini%20Decision%202-0%20output%20tokens-8b5cf6?style=flat-square)](https://ai.google.dev/)
[![Antigravity Plugin](https://img.shields.io/badge/Antigravity-global%20plugin-0ea5e9?style=flat-square)](plugin.json)

![Gemini Decision 2 Guardian](assets/social-preview.png)

> 面向 **Antigravity** 的全局「AI 神经反射层」插件 —— 基于 Google `gemini-decision-2`（`v1beta/decisions`，**$0.10 / 1M 输入 tokens，0 输出 tokens，平均约 450ms**），纯 Python 标准库零第三方依赖，严格 Fail-Open，全链路出站密钥脱敏。

---

## 为什么需要这个插件？

长期重度使用 AI 编程与任务 Agent 时，最消耗精力的往往不是模型智商上限，而是以下 5 类高频退化问题：

1. **思考偷懒**：给方案时泛泛而谈、抄近道凑合，甚至把系统本该自动判断的事甩给用户（比如让用户手打 `@` 魔法口令或手动切换开关）。
2. **执行偷懒**：代码里留下 `TODO` / `FIXME` / `pass` 空壳 / `... 其余省略` / 假数据；任务清单未完就提前收工；改完代码或前端页面不编译/不测试/不预览就直接宣称完成；聊久了忘掉前面立下的限制，或者顺手改超范围。
3. **上下文失控**：长会话堆到 300K–500K 后响应变慢、注意力涣散；但如果在 512K 窗口刚用到 25% 就盲目压缩，又会打碎提示词缓存并把刚读完的代码细节压失忆。
4. **死循环空转**：Agent 遇到环境/权限报错时反复重试相似命令，原地打转白烧额度。
5. **会话与能力管理混乱**：几十个并行会话标题杂乱难找；本地装了大量 Skills 或 `Context Mode` 沙盒降噪工具，主模型却经常忘了用。

**设计理念**：与其往主模型系统提示词里硬塞几千字“求你别偷懒”的规矩（反而占用注意力让模型变笨），不如只保留 **220 字极简底线规则**（`rules/AGENTS.md`），再在 Antigravity 生命周期钩子上外挂一层 **0 输出 token 的高速校准判定器（`gemini-decision-2`）**——让它充当「神经反射层」，在每轮出招前做路由与防呆、在交卷前拿磁盘与工具铁证做质量验收，不合格直接打回重做。

---

## 架构与生命周期流转

```mermaid
flowchart LR
    U["用户消息 / 新会话"] --> SS["SessionStart<br/>新会话自动分配<br/>项目递增 01/02/03 中文标题"]
    U --> PI["PreInvocation<br/>上下文自适应提醒 · 会话分流<br/>Context Mode / Skill 路由 · 出招自审<br/>死循环熔断 (invocation >= 3)"]
    PI --> M["Antigravity 主模型执行<br/>(原生工具审批 / 仅 ~220 字精简规则)"]
    M --> ST["Stop 交付终审<br/>零口令自动分级 · 4 项硬取证<br/>思考层 & 执行层双层反偷懒"]
    ST -->|"合格放行"| OUT["交付给用户<br/>(+ 适时 /learn 沉淀提示)"]
    ST -->|"检出缺陷 (自动返工 1~2 次)"| M
    M -.->|"可选 (默认关闭, 0ms 开销)"| PT["PreToolUse<br/>极窄灾备安全保镖"]

    PI & ST -.-> D2["Gemini Decision 2 API<br/>0 输出 token · ~450ms<br/>出站脱敏 + 严格 Fail-Open"]
```

---

## 核心功能详解

### 1. 双层反偷懒质检 & 零口令自动交付分级（`Stop` + `PreInvocation` + `rules/AGENTS.md`）

无需用户记任何 `@严检` / `@快答` 魔法前缀，系统自动识别任务分量，从**思考层**与**执行层**双向兜底：

* **思考层反垃圾方案**：
  * **出招前自我反审（`PreInvocation`）**：识别到架构设计、产品/商业方案、复杂功能或 UI 交付时，触发 1 次极简自审提示（同会话最多 1 次，绝不重复刷屏），逼迫主模型先砍掉“甩锅给用户”或“抄近道凑合”的弱设计。
  * **交卷前硬红线（`Stop`）**：专项检测 `pushed_burden_to_user`（把系统可自动判断/完成的工作甩给用户手打口令或手动配）与 `shallow_or_shortcut_solution`（浅层套话/抄近道未直击根因），命中直接打回重写。
* **零口令自动交付分级（`quality_judge.mode: "auto_bar"`）**：

| 自动推断档位 | 适用场景 | 最低综合分 | 红线打回阈值 | 最大自动返工 | 特别策略 |
| :--- | :--- | :---: | :---: | :---: | :--- |
| **`lightweight`** | 闲聊、概念问答、单行查询、明确只要草稿/骨架 | `1.05` | `0.88` | `1` 次 | 自动跳过吹毛求疵项（草稿/占位/前端核验等） |
| **`standard`** | 日常开发小改动、文档编辑、常规分析排查 | `1.25` | `0.84` | `1` 次 | 全维度标准核验 |
| **`production`** | 完整功能/模块交付、核心方案、上线级页面/脚本 | `1.45` | `0.80` | **`2` 次** | 严查思考与执行全维度，允许连续返工打磨到位 |
| **`external_irreversible`** | 已执行发邮件/发消息/推送/部署/付费等不可逆外发 | `1.20` | `0.85` | **严锁 `1` 次** | 防重复外发重放；仅核查漏项、虚报与越界 |

* **4 项本地硬证据取证（不轻信模型自夸，直接核验磁盘与工具轨迹）**：
  1. **未完清单拦截**：检查 `update_steps` 是否仍有未完成（`pending`/`in_progress`）步骤就宣称完工。
  2. **磁盘源码偷懒扫描**：直接扫描本轮实际落盘的源码文件，抓取未要求的 `TODO` / `FIXME` / `NotImplementedError`、孤立 `def ...: pass` 空壳函数、`... 其余省略` 类省略注释以及硬编码 `mockData`/`dummyData`/`占位数据`。
  3. **前端/UI 验收核查**：修改 `.html/.css/.jsx/.tsx/.vue/.svelte` 等前端文件却未运行任何构建、类型检查、测试或本地/浏览器预览验证时，直接标红打回。
  4. **历史约束防遗忘钉板 + 改超范围检测**：自动抽取本会话历史中用户立下的禁止项与纠偏（`PRIOR_SESSION_CONSTRAINTS`），防止长对话遗忘老规矩；同时核对本轮实际改动文件清单，拦截擅自改无关文件的 Scope Creep。
* **任务专项加试**：按任务类型自动附加 `coding`（改码未验证）、`strategy_plan`（缺利弊权衡与明确立场）、`external_action`（外发缺真实返回状态核实）。
* **Swarm / 子智能体安全**：`fullyIdle == false`（后台子智能体/任务仍在运行）时 `Stop` 钩子 0ms 自动放行，不会误打回等待态；同时自动收录子智能体/Swarm 汇报到 `TOOL_EVIDENCE`，防止协调器汇总时被误判“无证据虚报”。

---

### 2. 按模型窗口自适应的上下文提醒 & 智能会话分流（`PreInvocation`）

* **按当前模型上下文窗口比例自适应的两档提醒（0ms 本地计算，不盲目制造焦虑）**：
  * 自动识别当前会话模型窗口上限 —— **Gemini 系列（512K 窗口）** vs **Claude / GPT-4 / o-series（200K 窗口）**：

| 模型窗口 | 第一档：温和提示（`~47–50%`） | 第二档：高水位提醒（`~68–70%`） |
| :--- | :--- | :--- |
| **512K**（Gemini 4 Neon / Carbon / Hydrogen 等） | **`240K`**（明确提示“若正在连续推进任务**无需打断**，等当前阶段收尾后再 `/compact`”） | **`350K`**（提示响应变慢与遗忘风险，建议合适节点 `/compact` 或带摘要换窗） |
| **200K**（Claude Sonnet / Opus / Haiku 等） | **`100K`**（温和提示，阶段收尾再压） | **`140K`**（高水位提醒） |

  * 同一档位只提醒一次，绝不刷屏；执行 `/compact` 上下文显著回落后，自动清零档位状态以便未来重新达到高水位时正常生效。
* **自动拉起新会话与智能模型选档（`session_guard.mode: "auto"`）**：
  * **全新独立话题（`new_session_clean`）**：置信度 `>= 88%` 且对旧上下文依赖 `<= 25%` 时，自动调用 Antigravity 本地 `ConversationService` 拉起带项目递增中文编号 + 智能推荐模型档位（`flash_lite` / `flash` / `pro`）的新会话，并停止旧会话止损。
  * **同项目换阶段平滑交接（`new_session_handoff`）**：上下文超过窗口 35%（512K 约 `180K+` / 200K 约 `80K+`）且确实开启独立后续任务时，携带原会话关键文件与摘要自动交接至新会话；**显式排除“刚定完方案确认开工”的场景**，避免临门一脚被切窗打断。
  * **随时单轮跳过**：消息以 `@stay`、`@继续` 或 `/` 开头时自动跳过会话分流检查。

---

### 3. 新会话项目级递增中文编号（`SessionStart` + `title_sync.py`）

* 每个全新会话在首轮结束前自动调用 `scripts/title_sync.py`，为该会话分配所属项目下的下一个两位递增编号（`01`、`02`、`03`…）和一眼看懂目标的简洁中文标题（`<=16` 字），例如 `11 接入 Decision 2 全局守护与质检`。
* **历史编号永不重排**：各项目序号持久化在 `logs/.project_seq.json`，归档或删除旧会话不会导致已有编号错乱。
* **存量旧会话一键补编**：提供 `--sync-all` 干跑预览与 `--sync-all --apply` 批量补编号，执行修改前自动在 `logs/.title_backup_*.json` 备份原始标题。

---

### 4. `Context Mode` 大输出降噪联动路由（`PreInvocation`）

* 自动检测同级插件目录是否已安装并启用独立的 [Context Mode](https://github.com/mksglu/context-mode) MCP 插件（`../context-mode/mcp_config.json`）；**未安装时 0 开销自动跳过**，保持本插件纯 Python 零依赖。
* 已安装时，当 Decision 2 识别到用户请求涉及**大测试/构建日志、批量扫仓、大 JSON/CSV/SQL 数据或长文档/网页检索**（置信度 `>= 85%`），自动提醒主模型优先使用 `ctx_execute` / `ctx_batch` / `ctx_index` / `ctx_search` 在本地沙盒过滤输出，将大体积原文挡在上下文窗口之外（同会话最多提醒 1 次）。

---

### 5. 高频领域 Skill 智能路由 + 策略节流阀（`PreInvocation`）

* 自动识别 9 大高频专业领域并提醒主模型先读已安装的对应 Skill，减少手写野路子脚本：
  * 飞书 / Lark / 妙搭（`lark-*`）、多媒体创作（`dreamina-canvas-cli` / `xyq-*`）、Google Ultra / Supergravity（Flow / Whisk / Colab / NotebookLM / Deep Research）、Gemini API / SDK、受限网页读取与浏览器自动化、3D 打印（`bambu-p3c-print`）、深度商业策略（`deep-strategy`）、插件与应用全生命周期开发、Gmail。
* 同步支持**重体力只读检索委派轻量模型（`flash`/`flash_lite`）**、**高影响改动先出方案**、**时效事实先查再答**。
* **严格节流防变笨**：首轮最多注入 2 条策略提示，第 2 轮起每轮最多 1 条，同类 Skill / 自审 / Context Mode 提示同会话自动去重。

---

### 6. Agent 死循环熔断器（`PreInvocation`, `invocationNum >= 3`）

* 当单轮工具调用深度达到 `3` 步以上且累计报错 `>= 2` 次时，自动检查最近工具轨迹；若判定 Agent 正原地重复试错无进展（置信度 `>= 82%`），立即注入熔断指令逼停盲试。
* 智能区分两类出路：**缺权限/凭据/需求不清** → 要求直接向用户求助；**技术卡点** → 要求退一步只读诊断定位根因。
* 内置**无新错冷却窗口**（`cooldown_invocations: 6`）与**单轮最多检查 3 次**上限，彻底避免长任务高频空转调用外网 API。

---

### 7. 可选极窄灾备安全保镖（`PreToolUse`，默认关闭、0ms 零打扰）

* **`v2.7.0` 默认关闭**：已将 `PreToolUse` 拆分至独立钩子 `decision-guardian-tool-guard`（`hooks.json` 中 `"enabled": false`）且 `config.json` 中 `tool_guard.enabled: false`，所有工具确认交由 Antigravity 原生审批，**零子进程启动开销、零额外弹窗**。
* **按需开启极窄灾备模式**：如果你希望加一层只拦真正灾难的语义防线，只需把 `hooks.json` 的 `decision-guardian-tool-guard.enabled` 与 `config.json` 的 `tool_guard.enabled` 改为 `true`：
  * 日常开发、测试、构建、单文件清理（`rm -f`）与普通业务改码全部 **0ms 直接放行**；
  * 仅拦截递归删除非临时目录（`rm -r` / `rm -rf` / `--recursive`）、删除系统/密钥路径（`/etc/`、`~/.ssh`）、通配符清盘（`rm -f *`）、`git push --force` / `git reset --hard`、`DROP TABLE`、窃密外传，以及往非 `.env` 源码写入明文真实密钥。

---

### 8. Trellis 工作流兼容、代理免疫与观测复盘

* **Trellis（`mindfold-ai/Trellis`）自动零冲突适配**：检测到工作区存在 `.trellis/` 时自动启用兼容模式 —— 0ms 放行 Trellis 脚手架脚本，跳过与 Trellis 重复的先出方案/开发 Skill 路由，同项目换阶段不强切以保护 `/dev next` 与 `task.py` 闭环，并将 `.trellis/`、`.agents/project-memory/`、`docs/PROJECT-STATE.md` 排除在改超范围与代码取证之外。
* **本地环回代理免疫 + 404 负缓存**：访问本地 Antigravity `ConversationService` 时显式绕过系统代理（`ProxyHandler({})`），解决开启 Clash / Surge / v2ray 等 HTTP 代理后访问 `127.0.0.1` 异常报 404 或高延迟的问题；对临时子智能体 ID 的 404 结果做 30 分钟本地负缓存。
* **高价值经验沉淀提示**：`Stop` 阶段自动识别攻克疑难根因的回合，于下轮温和提醒用 `/learn` 固化经验（含 5 轮冷却）。
* **复盘报表 + 可复用业务 Skill**：附带 `scripts/guardian_report.py` 统计延迟、费用、打回分布与隐式纠偏率，以及 `skills/decision-patterns/SKILL.md` 指导在自有 AI 应用中落地 Gemini Decision 2。

---

## 快速安装

### 环境要求

* 已安装 **Antigravity**
* **Python 3.9+**（仅使用标准库，无需 `pip install`）
* 一个 **Google AI Studio API Key**（可在 [Google AI Studio](https://aistudio.google.com/api-keys) 获取）

### 1. 克隆并一键安装

```bash
git clone https://github.com/gangtiexia007/decision-guardian.git
cd decision-guardian

# 全局安装（推荐，所有项目自动生效）
./install.sh

# 或仅对单个项目安装（适合团队共享）
./install.sh --workspace /path/to/your-project
```

> 升级重装时，`install.sh` 会自动保留你原有的 `.env` 密钥与 `logs/` 历史数据。

### 2. 填入 API Key

打开 `~/.gemini/config/plugins/decision-guardian/.env`（单项目安装则在 `<project>/.agents/plugins/decision-guardian/.env`），写入：

```env
GEMINI_API_KEY=你的_Google_AI_Studio_API_Key
```

保存后无需重启 Antigravity，**下一轮对话（包括已有旧会话）自动热生效**。

---

## 热开关与核心配置（`config.json`）

修改 `config.json` 后**下一轮即刻热生效**，无需重启：

| 配置路径 | 默认值 | 说明 |
| :--- | :--- | :--- |
| `session_guard.mode` | `"auto"` | `auto`（高置信度自动拉新会话）/ `assist`（仅提醒不自动切）/ `shadow`（仅记录日志） |
| `session_guard.compact_alert_ratios` | `[0.475, 0.675]` | 按模型窗口比例自动换算两档提醒（512K ≈ `240K`/`350K`；200K ≈ `100K`/`140K`） |
| `session_guard.enable_context_mode_hint` | `true` | 检测到同级 `context-mode` 插件时，大日志/大数据场景自动点名走沙盒 |
| `session_guard.enable_deep_craft_gate` | `true` | 出招前自我反审闸门（同会话最多触发 1 次） |
| `session_guard.enable_skill_router` | `true` | 高频领域 Skill 智能路由 |
| `quality_judge.mode` | `"auto_bar"` | `auto_bar`（零口令自动分级打回）/ `shadow`（仅打分记录不打回） |
| `quality_judge.enable_code_forensics` | `true` | 落盘源码偷懒标记扫描（`TODO`/`pass` 空壳/省略号/假数据） |
| `quality_judge.enable_checklist_forensics` | `true` | 未完成 `update_steps` 清单拦截 |
| `quality_judge.enable_frontend_verify_check` | `true` | 前端/UI 改动未构建/未预览核查 |
| `quality_judge.enable_prior_constraints` | `true` | 同会话历史约束防遗忘钉板 |
| `quality_judge.enable_scope_creep_check` | `true` | 未授权修改无关文件检测 |
| `loop_breaker.enabled` | `true` | Agent 原地打转死循环熔断器 |
| `tool_guard.enabled` | `false` | 可选灾备安全保镖（如需开启，需同步将 `hooks.json` 中 `decision-guardian-tool-guard.enabled` 设为 `true`） |

---

## 常用维护命令

```bash
# 查看近 7 天运行统计：调用量、平均延迟、打回维度、Skill 命中与估算费用
python3 ~/.gemini/config/plugins/decision-guardian/scripts/guardian_report.py --days 7

# 预览所有未编号旧会话将分配的中文编号（仅预览不修改）
python3 ~/.gemini/config/plugins/decision-guardian/scripts/title_sync.py --sync-all

# 应用项目递增中文编号（自动先备份原标题至 logs/.title_backup_*.json）
python3 ~/.gemini/config/plugins/decision-guardian/scripts/title_sync.py --sync-all --apply
```

---

## 安全、隐私与成本说明

* **严格 Fail-Open**：未填 Key、网络超时（默认 2.5s）、额度受限或 API 波动时，全部静默放行，绝不阻塞主对话。
* **全链路出站脱敏**：所有发往 Gemini Decision 2 的文本及本地 `logs/` 记录，都会先经过正则脱敏，自动抹除 `Bearer`、`sk-*`、`ghp_*`、`AKIA*`、`AIza*`、`AQ.*`、`xox*`、JWT、PEM 私钥以及 `api_key/token/secret/password` 赋值。
* **凭证隔离**：`.env` 自动设置 `0600` 权限，`.env` 与 `logs/` 均已列入 `.gitignore`。
* **极低运行成本**：`gemini-decision-2` 仅按输入 token 计费（约 **$0.10 / 1M input tokens**，0 输出 token），日常高频使用约 1,000 次判定仅消耗几美分。

---

## 目录结构

```text
decision-guardian/
├── plugin.json                    # Antigravity 插件清单 (v2.7.1)
├── hooks.json                     # 生命周期钩子配置 (含默认关闭的独立 tool-guard)
├── config.json                    # 阈值、档位与热开关配置
├── install.sh                     # macOS / Linux 一键安装与无损升级脚本
├── LICENSE                        # MIT 开源协议
├── README.md                      # 英文主文档 (默认)
├── README.zh-CN.md                # 简体中文详细文档
├── README.zh-TW.md                # 繁體中文詳細文件
├── .env.example                   # API Key 配置模板
├── rules/
│   └── AGENTS.md                  # ~220 字精简交付底线规则
├── scripts/
│   ├── run_guardian.sh            # 跨平台 Python 启动器 (Fail-Open)
│   ├── guardian.py                # 核心判定与钩子处理引擎
│   ├── title_sync.py              # 项目递增中文标题同步与备份工具
│   └── guardian_report.py         # 运行日志、质检维度与费用复盘报表
└── skills/
    └── decision-patterns/
        └── SKILL.md               # 业务应用复用 Gemini Decision 2 设计模式指南
```

---

## 版本更新记录

### `v2.7.1`
* **修复 `Stop` 质检 4,500 字长回答自伤误判 Bug**：将送审草稿上限由 `4,500` 字提升至 `16,000` 字（`config.json` 可配 `max_draft_chars`），用户提问上限提至 `3,000` 字；超长时改用**保头保尾省略中间**（`clip_preserve_ends` + `[HARNESS_EXCERPT_OMITTED_MIDDLE]` 标记），彻底消除 4,500+ 字详尽回答被误判 `truncated_logic` 打回的问题，同时真实中途截断仍以 ~99% 精准拦截。
* **复盘报告动态版本号**：`guardian_report.py` 改为自动读取 `plugin.json` 当前版本。

### `v2.7.0`
* **新增 `Context Mode` 动态降噪路由**：自动感知同级 `context-mode` MCP 插件，大日志/大数据/长文档场景自动引导沙盒过滤（同会话去重，未装零开销）。
* **升级按模型窗口自适应上下文提醒**：自动区分 512K（`240K` 温和 / `350K` 高水位）与 200K（`100K` / `140K`）模型窗口，取消过早的 120K 焦虑弹窗，`/compact` 回落后自动重置档位；同步抬高 `new_session_handoff` 门槛并排除“确认开工”误切。
* **拆分并默认关闭 `PreToolUse` 保镖**：零延迟、零误拦弹窗（交回原生审批）；同步收窄可选保镖正则，单文件 `rm -f` 0ms 放行。
* **增强本地通信稳定性**：本地 `ConversationService` 请求绕过系统 HTTP 代理（免疫 Clash/Surge 等代理干扰），并新增 30 分钟子智能体 404 负缓存；死循环熔断新增无新错冷却与单轮上限。
* **完善三语详细文档**：提供英文主文档（`README.md`）、简体中文（`README.zh-CN.md`）与繁體中文（`README.zh-TW.md`）完整说明，并附 MIT 开源协议。
