# Gemini Decision 2 Guardian (`v2.7.1`)

**English** · [简体中文](README.zh-CN.md) · [繁體中文](README.zh-TW.md)

[![Release](https://img.shields.io/badge/release-v2.7.1-2563eb?style=flat-square)](https://github.com/gangtiexia007/decision-guardian/releases/tag/v2.7.1)
[![License: MIT](https://img.shields.io/badge/license-MIT-10b981?style=flat-square)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.9%2B%20%7C%20zero%20deps-f59e0b?style=flat-square)](scripts/guardian.py)
[![Powered by](https://img.shields.io/badge/Gemini%20Decision%202-0%20output%20tokens-8b5cf6?style=flat-square)](https://ai.google.dev/)
[![Antigravity Plugin](https://img.shields.io/badge/Antigravity-global%20plugin-0ea5e9?style=flat-square)](plugin.json)

![Gemini Decision 2 Guardian](assets/social-preview.png)

> A global **"AI Neural Reflex Layer"** plugin for **Antigravity**, powered by Google's `gemini-decision-2` (`v1beta/decisions`, **$0.10 / 1M input tokens, 0 output tokens, ~450ms average latency**). Zero third-party dependencies (pure Python 3 stdlib), strict Fail-Open, and end-to-end outbound secret redaction.

---

## Why This Plugin?

When running AI coding and workflow agents heavily every day, productivity rarely hits the model's raw intelligence ceiling — it degrades from 5 recurring failure modes:

1. **Thinking Laziness**: Settling for generic boilerplate, shallow shortcuts, or offloading automatable work onto the user (like forcing users to memorize `@magic` prefixes or manually toggle modes).
2. **Execution Laziness**: Leaving unrequested `TODO` / `FIXME` / empty `pass` stubs / `... rest omitted` comments / hardcoded dummy data; stopping before `update_steps` checklists finish; claiming code or frontend UI changes work without compiling, testing, or previewing; forgetting constraints established earlier in the conversation; or quietly editing unrelated files (scope creep).
3. **Context Window Mismanagement**: Letting long conversations bloat to 300K–500K tokens until latency spikes and attention rots — or conversely, compacting prematurely at 25% of a 512K window, shattering prompt caches and wiping freshly read code details right before implementation starts.
4. **Retry Death Loops**: Agents stubbornly repeating similar failing commands on environment or permission errors, burning time and quota.
5. **Session & Capability Sprawl**: Dozens of parallel conversations with cryptic auto-titles, and installed Skills or `Context Mode` sandboxing tools that the main model routinely forgets to invoke.

**Design Philosophy**: Instead of stuffing thousands of words of "please don't be lazy" rules into your main system prompt (which consumes attention and makes models dumber), this plugin keeps only **~220 characters of razor-sharp delivery guardrails** (`rules/AGENTS.md`) and attaches a **0-output-token calibrated classifier (`gemini-decision-2`)** across Antigravity's lifecycle hooks. It routes and self-checks before execution, then audits real disk files and tool evidence before delivery — rejecting sloppy drafts automatically.

---

## Architecture & Lifecycle Flow

```mermaid
flowchart LR
    U["User Prompt / New Session"] --> SS["SessionStart<br/>Auto-assign per-project sequential<br/>01/02/03 goal-oriented title"]
    U --> PI["PreInvocation<br/>Model-aware context alerts · Session split<br/>Context Mode / Skill routing · Self-critique<br/>Loop breaker (invocation >= 3)"]
    PI --> M["Antigravity Main Model<br/>(Native tool approvals / ~220-char rule)"]
    M --> ST["Stop Delivery Audit<br/>Zero-prefix auto delivery bar · 4 hard forensics<br/>Thinking + Execution anti-laziness gate"]
    ST -->|"Pass"| OUT["Deliver to User<br/>(+ /learn hint when high-value)"]
    ST -->|"Defects found (1-2 auto retries)"| M
    M -.->|"Optional (off by default, 0ms)"| PT["PreToolUse<br/>Narrow disaster tool guard"]

    PI & ST -.-> D2["Gemini Decision 2 API<br/>0 output tokens · ~450ms<br/>Outbound redaction + Strict Fail-Open"]
```

---

## Detailed Features

### 1. Dual-Layer Anti-Laziness Audit & Zero-Prefix Auto Delivery Bar (`Stop` + `PreInvocation` + `rules/AGENTS.md`)

No `@strict` or `@fast` prefixes to remember. The plugin automatically infers the stakes of each task and enforces craftsmanship on both **thinking** and **execution**:

* **Thinking-Layer Anti-Slop Guard**:
  * **Pre-Response Self-Critique (`PreInvocation`)**: Detects architecture designs, product/business proposals, complex features, and UI deliverables, injecting a concise self-audit prompt (capped at once per session so it never adds noise) to eliminate lazy shortcuts before drafting.
  * **Pre-Delivery Redlines (`Stop`)**: Specifically catches `pushed_burden_to_user` (pushing automatable decisions, manual toggles, or magic prefixes onto the user) and `shallow_or_shortcut_solution` (generic templates or low-craft workarounds dodging the root cause).
* **Zero-Prefix Auto Delivery Bar (`quality_judge.mode: "auto_bar"`)**:

| Auto-Inferred Tier | Intended Scope | Min Score | Redline Threshold | Max Auto-Retries | Special Policy |
| :--- | :--- | :---: | :---: | :---: | :--- |
| **`lightweight`** | Casual Q&A, quick lookups, explicit rough drafts/skeletons | `1.05` | `0.88` | `1` | Skips nitpick checks (drafts, placeholders, UI preview) |
| **`standard`** | Routine small code edits, doc updates, everyday troubleshooting | `1.25` | `0.84` | `1` | Full standard quality rubric |
| **`production`** | Complete features/modules, core proposals, shippable UI/scripts | `1.45` | `0.80` | **`2`** | Strict thinking + execution audit with multi-pass refinement |
| **`external_irreversible`** | Turn executed external irreversible actions (email/chat/push/deploy/pay) | `1.20` | `0.85` | **Locked at `1`** | Prevents duplicate replay; audits only misses, fabrication & scope |

* **4 Local Hard-Evidence Forensics (trusts disk & tool transcripts, never self-praise)**:
  1. **Unfinished Checklist Gate**: Detects `update_steps` items still `pending` or `in_progress` when the model tries to wrap up.
  2. **On-Disk Source Code Scanner**: Inspects actual files written/edited during the turn for unrequested `TODO` / `FIXME` / `NotImplementedError`, empty `def ...: pass` stubs, omitted-code ellipsis comments, and hardcoded `mockData`/`dummyData` placeholders.
  3. **Frontend / UI Verification Check**: Flags modifications to `.html/.css/.jsx/.tsx/.vue/.svelte` when no build, typecheck, lint, test, or local/browser preview command appears in tool evidence.
  4. **Prior Session Constraints Pinboard + Scope Creep Check**: Automatically extracts explicit user constraints and corrections from earlier turns (`PRIOR_SESSION_CONSTRAINTS`) so long sessions never forget rules, while auditing modified file paths against user scope.
* **Dynamic Task-Specific Checks**: Automatically adds `coding` (unverified code edits), `strategy_plan` (missing concrete tradeoffs or clear recommendation), and `external_action` (unconfirmed return status).
* **Swarm & Subagent Safe**: Fast-skips `Stop` at 0ms when `fullyIdle == false` (background workers still running) and ingests subagent/Swarm system reports into `TOOL_EVIDENCE` so coordinators summarizing worker outputs are never falsely flagged.

---

### 2. Model-Window Adaptive Context Alerts & Smart Session Splitting (`PreInvocation`)

* **Proportional Two-Tier Context Alerts (0ms local computation, zero premature anxiety)**:
  * Automatically detects the active model's context window — **512K (Gemini family)** vs **200K (Claude / GPT-4 / o-series)**:

| Model Window | Tier 1: Gentle Notice (`~47–50%`) | Tier 2: High-Watermark Alert (`~68–70%`) |
| :--- | :--- | :--- |
| **512K** (Gemini 4 Neon / Carbon / Hydrogen, etc.) | **`240K`** (explicitly notes **no need to interrupt** active work; consider `/compact` after finishing the current phase) | **`350K`** (warns of rising latency & context rot; recommends `/compact` or a fresh handoff session at a good stopping point) |
| **200K** (Claude Sonnet / Opus / Haiku, etc.) | **`100K`** (gentle non-disruptive hint) | **`140K`** (high-watermark alert) |

  * Fires at most once per tier (never spams). Automatically resets the tier tracker once context drops after `/compact` so future growth is tracked cleanly.
* **Automatic New-Session Launch & Model Tiering (`session_guard.mode: "auto"`)**:
  * **Unrelated New Topic (`new_session_clean`)**: When confidence `>= 88%` and dependence on prior context `<= 25%`, launches a fresh conversation via Antigravity's local `ConversationService` with an optimal model tier (`flash_lite` / `flash` / `pro`) and sequential numbered title, pausing the old session cleanly.
  * **Same-Project Phase Handoff (`new_session_handoff`)**: Triggers only when context exceeds 35% of the window (`~180K+` on 512K / `~80K+` on 200K) and a genuinely distinct subsequent phase begins — **explicitly excluding plan-approval ("go ahead and start implementing") turns**.
  * **Instant Per-Turn Bypass**: Prefix any message with `@stay`, `@继续`, or `/` to skip session splitting for that turn.

---

### 3. Per-Project Sequential Numbered Titles (`SessionStart` + `title_sync.py`)

* Every new conversation automatically gets the next two-digit sequential number (`01`, `02`, `03`…) scoped to its project along with a concise, goal-oriented title (`<=16` chars).
* **Immutable History**: Per-project counters persist in `logs/.project_seq.json`, so archiving or deleting old threads never renumbers existing conversations.
* **Retroactive Sync Utility**: Run `title_sync.py --sync-all` to dry-run and `--sync-all --apply` to number existing unnumbered sessions (automatically backs up original titles to `logs/.title_backup_*.json` first).

---

### 4. `Context Mode` Dynamic Sandboxing Router (`PreInvocation`)

* Auto-detects whether the standalone [Context Mode](https://github.com/mksglu/context-mode) MCP plugin is installed and enabled alongside this plugin (`../context-mode/mcp_config.json`); **zero overhead when absent** (keeps `decision-guardian` 100% pure Python).
* When installed and Decision 2 detects heavy logs, full test/build outputs, bulk multi-file scans, large JSON/CSV/SQL data, or long documents/web pages (`>= 85%`), it nudges the main model to filter via `ctx_execute` / `ctx_batch` / `ctx_index` / `ctx_search` in a local sandbox — keeping raw noise out of the context window (max once per session).

---

### 5. High-Frequency Skill Router & Hint Throttling (`PreInvocation`)

* Automatically detects 9 specialized domains (Feishu/Lark/Miaoda, multimedia generation, Google Ultra/Supergravity, Gemini API/SDK, restricted web reading/browser automation, 3D printing, deep business strategy, plugin/app full-lifecycle dev, Gmail) and prompts the main model to read the matching installed Skill first.
* Also advises delegating heavy read-only scans to `flash`/`flash_lite` subagents, proposing a plan before high-impact refactors, and verifying fast-changing facts live.
* **Anti-Bloat Throttling**: Caps injected hints at 2 on Turn 1 and 1 from Turn 2 onward, with per-session deduplication for Skill, self-critique, and Context Mode hints.

---

### 6. Agent Retry-Loop Breaker (`PreInvocation`, `invocationNum >= 3`)

* Monitors current-turn tool traces once a turn reaches depth `>= 3` with `>= 2` errors. If Decision 2 confirms the agent is spinning in circles (`>= 82%`), it immediately halts blind retries.
* Distinguishes **missing permissions/credentials/ambiguous specs** (escalate to user) from **technical dead-ends** (step back and run read-only root-cause diagnostics).
* Built-in **no-new-error cooldown** (`cooldown_invocations: 6`) and **per-turn check cap** (`max_checks_per_turn: 3`) prevent wasteful API calls during long runs.

---

### 7. Optional Narrow Disaster Tool Guard (`PreToolUse`, Off by Default — 0ms Overhead)

* **Disabled by default in `v2.7.0`**: `PreToolUse` is isolated into its own hook block `decision-guardian-tool-guard` (`"enabled": false` in `hooks.json` and `tool_guard.enabled: false` in `config.json`), delegating all approvals to Antigravity's native UI with **0 subprocess overhead and 0 extra popups**.
* **Opt-In Ultra-Narrow Disaster Mode**: Set both flags to `true` if you want a semantic disaster net:
  * Normal dev/test/build commands, single-file cleanups (`rm -f`), and regular source edits pass at **0ms** with zero API calls;
  * Only recursive non-temp deletion (`rm -r` / `rm -rf` / `--recursive`), system/credential paths (`/etc/`, `~/.ssh`), wildcard wipes (`rm -f *`), `git push --force` / `git reset --hard`, `DROP TABLE`, credential exfiltration, and hardcoding real plaintext secrets into non-`.env` code trigger `force_ask`.

---

### 8. Trellis Compatibility, Proxy Immunity & Observability

* **Zero-Conflict `Trellis` (`mindfold-ai/Trellis`) Support**: Automatically activates when `.trellis/` exists in the workspace — 0ms allowlist for Trellis helper scripts, skips duplicate plan-first/dev Skill hints, protects `/dev next` and `task.py` loops from forced session handoffs, and excludes `.trellis/`, `.agents/project-memory/`, and `docs/PROJECT-STATE.md` from scope-creep and code forensics.
* **Localhost Proxy Bypass + 404 Negative Cache**: Explicitly bypasses system HTTP proxies (`ProxyHandler({})`) for local Antigravity `ConversationService` requests (eliminating 404s and latency spikes when Clash/Surge/v2ray proxies are active) and caches ephemeral subagent 404s for 30 minutes.
* **High-Value Learning Hints**: Detects turns that solved tricky root causes and nudges `/learn` on the next turn (5-turn cooldown).
* **Analytics & Reusable Pattern Skill**: Includes `scripts/guardian_report.py` for latency, cost, rejection breakdown, and implicit correction stats, plus `skills/decision-patterns/SKILL.md` for adopting Gemini Decision 2 inside your own AI apps.

---

## Quick Start

### Prerequisites

* **Antigravity** installed
* **Python 3.9+** (standard library only — no `pip install` needed)
* A **Google AI Studio API Key** (create one at [Google AI Studio](https://aistudio.google.com/api-keys))

### 1. Clone & Install

```bash
git clone https://github.com/gangtiexia007/decision-guardian.git
cd decision-guardian

# Global install (recommended — active across all projects)
./install.sh

# Or single-workspace install (great for shared team repos)
./install.sh --workspace /path/to/your-project
```

> Upgrades preserve your existing `.env` credentials and `logs/` directory automatically.

### 2. Add Your API Key

Open `~/.gemini/config/plugins/decision-guardian/.env` (or `<project>/.agents/plugins/decision-guardian/.env` for workspace installs) and set:

```env
GEMINI_API_KEY=your_google_ai_studio_api_key
```

No restart required — **Antigravity hot-discovers the plugin on your very next turn (including existing conversations)**.

---

## Configuration & Hot Toggles (`config.json`)

Changes to `config.json` take effect immediately on the next turn:

| Key | Default | Purpose |
| :--- | :--- | :--- |
| `session_guard.mode` | `"auto"` | `auto` (auto-spawn fresh session) / `assist` (remind only) / `shadow` (log only) |
| `session_guard.compact_alert_ratios` | `[0.475, 0.675]` | Model-window adaptive alert tiers (512K ≈ `240K`/`350K`; 200K ≈ `100K`/`140K`) |
| `session_guard.enable_context_mode_hint` | `true` | Route heavy logs/data/docs to sibling `context-mode` MCP plugin when installed |
| `session_guard.enable_deep_craft_gate` | `true` | Pre-response self-critique gate (max once per session) |
| `session_guard.enable_skill_router` | `true` | Domain Skill auto-routing |
| `quality_judge.mode` | `"auto_bar"` | `auto_bar` (zero-prefix tiered rejection) / `shadow` (score & log only) |
| `quality_judge.enable_code_forensics` | `true` | On-disk `TODO`/`pass`/ellipsis/dummy-data scanner |
| `quality_judge.enable_checklist_forensics` | `true` | Unfinished `update_steps` gate |
| `quality_judge.enable_frontend_verify_check` | `true` | Unverified frontend/UI edit check |
| `quality_judge.enable_prior_constraints` | `true` | Earlier-turn constraint pinboard |
| `quality_judge.enable_scope_creep_check` | `true` | Unrequested file-edit detector |
| `loop_breaker.enabled` | `true` | Agent retry-loop circuit breaker |
| `tool_guard.enabled` | `false` | Optional disaster tool guard (also enable `decision-guardian-tool-guard` in `hooks.json` to activate) |

---

## Maintenance Commands

```bash
# 7-day report: call volume, latency, rejection reasons, Skill hits & estimated cost
python3 ~/.gemini/config/plugins/decision-guardian/scripts/guardian_report.py --days 7

# Dry-run sequential numbering across existing unnumbered conversations
python3 ~/.gemini/config/plugins/decision-guardian/scripts/title_sync.py --sync-all

# Apply sequential numbering (automatically backs up original titles to logs/.title_backup_*.json)
python3 ~/.gemini/config/plugins/decision-guardian/scripts/title_sync.py --sync-all --apply
```

---

## Security, Privacy & Cost

* **Strict Fail-Open**: Missing API key, network timeout (default 2.5s), rate limits, or upstream outages never block your main conversation.
* **End-to-End Outbound Redaction**: Every payload sent to Gemini Decision 2 and every local log line passes through secret redaction stripping `Bearer`, `sk-*`, `ghp_*`, `AKIA*`, `AIza*`, `AQ.*`, `xox*`, JWTs, PEM private keys, and `api_key`/`token`/`secret`/`password` assignments.
* **Credential Isolation**: `.env` is created with `0600` permissions; both `.env` and `logs/` are excluded via `.gitignore`.
* **Ultra-Low Cost**: `gemini-decision-2` bills input tokens only (~**$0.10 / 1M input tokens**, 0 output tokens) — roughly a few cents per 1,000 guardian checks.

---

## Directory Structure

```text
decision-guardian/
├── plugin.json                    # Antigravity plugin manifest (v2.7.1)
├── hooks.json                     # Lifecycle hooks (with optional tool-guard disabled by default)
├── config.json                    # Thresholds, tiers & hot toggles
├── install.sh                     # One-click macOS / Linux installer & lossless upgrader
├── LICENSE                        # MIT License
├── README.md                      # English documentation (default)
├── README.zh-CN.md                # Simplified Chinese documentation
├── README.zh-TW.md                # Traditional Chinese documentation
├── .env.example                   # API key template
├── rules/
│   └── AGENTS.md                  # ~220-char lean delivery bottom-line rules
├── scripts/
│   ├── run_guardian.sh            # Portable Python launcher (Fail-Open)
│   ├── guardian.py                # Core decision & lifecycle hook engine
│   ├── title_sync.py              # Per-project sequential title sync & backup CLI
│   └── guardian_report.py         # Latency, quality & cost analytics CLI
└── skills/
    └── decision-patterns/
        └── SKILL.md               # Reusable Gemini Decision 2 architecture skill
```

---

## Changelog

### `v2.7.1`
* **Fixed Long-Reply False Truncation Rejections in `Stop` Audit**: Raised `quality_judge.max_draft_chars` from `4,500` to `16,000` (and `USER_REQUEST` excerpt to `3,000`) and switched over-limit clipping to head+tail preservation (`clip_preserve_ends` with an explicit `[HARNESS_EXCERPT_OMITTED_MIDDLE]` marker), eliminating false `truncated_logic` rejections on thorough >4,500-char responses while keeping genuine mid-sentence cut-offs caught at ~99%.
* **Dynamic Report Version**: `guardian_report.py` now reads the active version from `plugin.json` automatically.

### `v2.7.0`
* **Added `Context Mode` Dynamic Routing**: Auto-detects sibling `context-mode` MCP plugin and nudges sandboxed filtering (`ctx_execute`/`ctx_search`) on heavy logs, bulk scans, large JSON/CSV, or long docs (once per session, 0 overhead when absent).
* **Upgraded Model-Window Adaptive Context Alerts**: Automatically scales two-tier alerts for 512K (`240K` gentle / `350K` high) vs 200K (`100K` / `140K`) windows, removes premature 120K alerts, resets tiers after `/compact`, and raises `new_session_handoff` floors while excluding plan-approval turns.
* **Isolated & Disabled `PreToolUse` Guard by Default**: Zero subprocess latency and zero popup fatigue (native Antigravity approval handles commands); also narrowed the optional `rm` regex so single-file `rm -f` passes at 0ms.
* **Hardened Local RPC & Loop-Breaker Stability**: Bypasses system HTTP proxies for local `ConversationService` calls, adds 30-min negative caching for ephemeral subagent 404s, and adds no-new-error cooldown + per-turn check caps to the loop breaker.
* **Full Trilingual Documentation**: Detailed guides in English (`README.md`), Simplified Chinese (`README.zh-CN.md`), and Traditional Chinese (`README.zh-TW.md`), plus MIT license.
