# Gemini Decision 2 Guardian（V2.6.2 双层反偷懒全自动版）

面向 Antigravity 全局环境的「AI 神经反射层」插件：基于 Google `gemini-decision-2`（$0.10 / 1M 输入 tokens，0 输出 tokens，约 450ms），零第三方依赖，严格 Fail-Open，全链路出站密钥脱敏。

## 快速安装

```bash
git clone https://github.com/gangtiexia007/decision-guardian.git
cd decision-guardian
./install.sh
```

随后打开 `~/.gemini/config/plugins/decision-guardian/.env` 填入你的 `GEMINI_API_KEY`（可在 [Google AI Studio](https://aistudio.google.com/api-keys) 获取），Antigravity 下一轮对话自动热生效，无需重启。

如需仅对单个项目生效（团队共享）：

```bash
./install.sh --workspace /path/to/your-project
```

## 核心能力（V2.6.1 全量）

1. **新会话项目级递增中文编号（`SessionStart` + `title_sync.py`）**：每个新会话首轮自动分配所属项目下一个 `01 / 02 / 03...` 编号与目标导向中文标题，历史编号永不重排。
2. **智能会话守门员 & `auto` 自动拉新会话（`PreInvocation`）**：防 Swarm/子智能体回调刷屏去重；长会话提醒 `/compact`；换无关话题或 80K+ 换阶段自动拉起带项目递增中文编号 + 推荐模型档位 + 交接包的新会话。
3. **思考层反垃圾方案（`PreInvocation` + `Stop` + `rules/AGENTS.md`）**：
   - 出招前自动识别设计/方案/复杂成品任务并触发**强制自我反审**；
   - 交卷前硬抓 **`pushed_burden_to_user`（把系统能自动判断的事甩给用户记口令/手动切）** 与 **`shallow_or_shortcut_solution`（浅层套话/抄近道凑合）**，直接打回重写。
4. **执行层反偷懒铁面监工 & 零口令自动交付分级（`Stop`）**：
   - Decision 2 自动推断交付等级（`lightweight` / `standard` / `production`），无需任何人工口令；
   - **4 项硬证据取证**：未完 `update_steps` 清单拦截、写入代码 `TODO/FIXME/pass 空壳/省略号/假数据` 扫描、前端改动未预览/未构建核查、同会话历史约束防遗忘钉板 + 改超范围（Scope Creep）检测；
   - 精准区分本地开发（成品档允许最多 2 次自动返工）与外部不可逆副作用（严锁 1 次并防重放）。
5. **60+ 高频领域 Skill 智能点名（`PreInvocation`）**：自动识别飞书、即梦/小云雀、Google Flow/Colab/NotebookLM、Gemini API、拓竹 3D 打印、深度商业策略等场景并提醒主模型先读对应 Skill。
6. **Agent 死循环熔断器（`PreInvocation`, `invocationNum >= 3`）**：连续报错原地打转时自动熔断逼停盲试。
7. **极窄灾备安全保镖（`PreToolUse`）**：日常开发、测试、构建与业务改码 0ms 直接放行零打扰，仅对不可逆删非临时目录、强推/删库/发布部署、窃密外传及源码硬编码明文密钥触发 `force_ask` 确认。
8. **高价值经验沉淀提示 + 业务复用 Skill**：自动提示 `/learn` 沉淀；附带 `skills/decision-patterns/SKILL.md`。

## 常用维护命令

```bash
# 查看复盘、打回维度、Skill 路由与费用报表
python3 ~/.gemini/config/plugins/decision-guardian/scripts/guardian_report.py --days 7

# 为所有未编号会话干跑检查 / 应用项目递增中文编号（自动先备份）
python3 ~/.gemini/config/plugins/decision-guardian/scripts/title_sync.py --sync-all
python3 ~/.gemini/config/plugins/decision-guardian/scripts/title_sync.py --sync-all --apply
```

## 热开关（改完 `config.json` 立即生效，无需重启）

* 会话自动分流：`session_guard.mode` → `"auto"` / `"assist"` / `"shadow"`
* 质检分级模式：`quality_judge.mode` → `"auto_bar"`（默认零口令自动分级）/ `"shadow"`（仅记录不打回）
* 出招自审 / Skill 路由：`session_guard.enable_deep_craft_gate` / `enable_skill_router`
* 代码取证 / 清单取证 / 前端验收 / 历史约束 / 改超范围：`quality_judge.enable_*`
* 死循环熔断：`loop_breaker.enabled`
* 安全保镖：`tool_guard.mode` → `"enforce"` / `"shadow"`
