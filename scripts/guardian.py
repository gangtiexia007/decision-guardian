#!/usr/bin/env python3
"""
Gemini Decision 2 Guardian V2.6 — Antigravity 全局神经反射层核心引擎（零第三方依赖）。

支持事件（通过 --event 参数指定）：
  - session-start  : 新会话首轮实时注入按项目递增中文编号（01/02/03...）指令
  - pre-invocation :
      * invocationNum == 0:
          - 会话守门员（auto 自动拉起中文编号新会话 / 防 Swarm 刷屏去重）
          - 意图闸门（先出方案 / 先查事实 / 出招前强制自我反审 needs_deep_craft）
          - 60+ 高频领域 Skill 智能路由点名（防止主模型忘用现成 Skill 写野路子）
          - 轻量委派提示 / 隐式纠偏采集 / 上轮经验沉淀提醒
      * invocationNum >= 3: Agent 原地打转 / 死循环熔断器
  - pre-tool-use   :
      * run_command: 高危命令语义保镖（只读白名单 0ms 放行，未授权高危触发 force_ask）
      * write_file / edit_file: 敏感配置/密钥硬编码/大段删代码语义闸门（常规编码 0ms 放行）
  - stop           : 双层反偷懒铁面监工（思考层防甩锅与垃圾方案 + 执行层防半途收工与粗糙半成品）
      * 零口令自动交付分级（lightweight / standard / production）
      * 四项硬证据自动取证：未完 update_steps 清单 / 写入文件 TODO·省略号·假数据扫描 / 前端未预览核查 / 同会话历史约束防遗忘钉板 + 改超范围检测
      * 精细区分本地写文件（允许最多 2 次自动返工）与外部不可逆副作用（严锁 1 次并防重放）

设计铁律：
  1. 严格 Fail-Open：任何缺 Key、超时、网络/解析异常一律记录错误并放行，绝不卡死正常对话。
  2. 全链路出站脱敏：任何文本离开本机发往 Gemini API 或写入本地日志前，先清洗密钥与凭据。
  3. 严格协议合规：所有 stdout JSON 严格遵守 Antigravity protojson 契约，绝不输出未知字段。
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shlex
import sys
import time
import urllib.error
import urllib.request
from typing import Any

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = PLUGIN_ROOT / "config.json"
ENV_PATH = PLUGIN_ROOT / ".env"
LOGS_DIR = PLUGIN_ROOT / "logs"
TITLE_SYNC_SCRIPT = PLUGIN_ROOT / "scripts" / "title_sync.py"

DECISIONS_LOG = LOGS_DIR / "decisions.jsonl"
ERRORS_LOG = LOGS_DIR / "errors.log"
CONV_CACHE_PATH = LOGS_DIR / ".conv_cache.json"
RETRY_STATE_PATH = LOGS_DIR / ".retry_state.json"
NOTICE_STATE_PATH = LOGS_DIR / ".notice_state.json"
LOOP_STATE_PATH = LOGS_DIR / ".loop_state.json"
LEARN_HINT_PATH = LOGS_DIR / ".pending_learn_hint.json"

# --- 正则与安全脱敏 ---
META_RE = re.compile(r"<ADDITIONAL_METADATA>.*?</ADDITIONAL_METADATA>", re.DOTALL)
REQ_RE = re.compile(r"<USER_REQUEST>(.*?)</USER_REQUEST>", re.DOTALL)
MENTION_RE = re.compile(
    r"The user has mentioned some items in the form @\[ITEM\][^\n]*\n+(.*?)(?:\n\nThe user has uploaded |\Z)",
    re.DOTALL,
)
PRIVATE_KEY_RE = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?-----END [A-Z0-9 ]*PRIVATE KEY-----",
    re.DOTALL,
)
RAW_SECRET_DETECT_RE = re.compile(
    r"(\bsk-(?:proj-|ant-|live-|test-)?[A-Za-z0-9_-]{16,}\b|"
    r"\b(?:gh[pousr]|github_pat)_[A-Za-z0-9_]{16,}\b|"
    r"\bAKIA[0-9A-Z]{16}\b|"
    r"\bAIza[0-9A-Za-z\-_]{20,}\b|"
    r"\bAQ\.[0-9A-Za-z\-_]{20,}\b|"
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----)"
)
SECURITY_DOWNGRADE_RE = re.compile(
    r"(verify\s*=\s*False|rejectUnauthorized\s*:\s*false|InsecureSkipVerify\s*:\s*true|"
    r"chmod\s+777|DISABLE_AUTH|SKIP_AUTH|allow_all_origins\s*=\s*True)",
    re.IGNORECASE,
)

SECRET_RES = (
    (re.compile(r"(?i)\bBearer\s+[A-Za-z0-9\-._~+/]+=*"), "Bearer [REDACTED]"),
    (re.compile(r"\bsk-(?:proj-|ant-|live-|test-)?[A-Za-z0-9_-]{16,}\b"), "[REDACTED_KEY]"),
    (re.compile(r"\b(?:gh[pousr]|github_pat)_[A-Za-z0-9_]{16,}\b"), "[REDACTED_TOKEN]"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[REDACTED_AWS_KEY]"),
    (re.compile(r"\bAIza[0-9A-Za-z\-_]{20,}\b"), "[REDACTED_GCP_KEY]"),
    (re.compile(r"\bAQ\.[0-9A-Za-z\-_]{20,}\b"), "[REDACTED_GOOGLE_KEY]"),
    (re.compile(r"\bxox[baprs]-[0-9A-Za-z\-]{10,}\b"), "[REDACTED_SLACK_TOKEN]"),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{4,}\.eyJ[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}\b"), "[REDACTED_JWT]"),
    (
        re.compile(
            r"""(?i)(["']?\b(?:[A-Za-z0-9_.-]*?(?:api[_-]?key|access[_-]?token|refresh[_-]?token|auth[_-]?token|bearer[_-]?token|id[_-]?token|client[_-]?secret|private[_-]?key|secret[_-]?key|password|passwd)|token|secret)\b["']?\s*(?<![=!<>])[:=](?!=)\s*)(["'])(?!\[REDACTED)([^"'\r\n]{6,})\2"""
        ),
        r"\1\2[REDACTED]\2",
    ),
    (
        re.compile(
            r"""(?im)(\b(?:[A-Za-z0-9_.-]*?(?:api[_-]?key|access[_-]?token|refresh[_-]?token|auth[_-]?token|bearer[_-]?token|id[_-]?token|client[_-]?secret|private[_-]?key|secret[_-]?key|password|passwd)|[A-Za-z0-9_.-]+[_.-](?:key|token|secret))\s*(?<![=!<>])[:=](?!=)\s*|^(?:export\s+)?(?:token|secret)\s*(?<![=!<>])[:=](?!=)\s*)(?!\[REDACTED)([^\s"',;}{()\[\]\r\n]{6,})"""
        ),
        r"\1[REDACTED]",
    ),
)

CORRECTION_RE = re.compile(
    r"(不对|搞错了|你错了|你漏了|漏掉了|没回答|答非所问|胡说|瞎编|瞎猜|别瞎说|虚报|重写|重新回答|重做|不是我要的|还是报错|没修好|没解决|完全错了|理解错了|太粗糙|偷懒|很垃圾|wrong|you missed|hallucinat|still broken|redo)",
    re.IGNORECASE,
)
TRIVIAL_ACK_RE = re.compile(
    r"^(?:ok|okay|好的|好|行|可以|收到|明白|继续|嗯|谢谢|感谢|yes|no|sure|go ahead|继续吧|开始吧|没问题)[!！。.~～\s]*$",
    re.IGNORECASE,
)
CONSTRAINT_CLAUSE_RE = re.compile(
    r"(不要|不能|禁止|别[再乱用写改删动]|务必|必须|一定要|永远|以后[每都]|始终|只能|仅限|切忌|千万别|严禁|都要是|不许|搞错了|不是我要的|do not|don't|never |must |always |only use)",
    re.IGNORECASE,
)

# --- 精细副作用分类 ---
LOCAL_WRITE_TOOLS = frozenset(
    {"write_file", "edit_file", "write_to_file", "replace_file_content", "multi_replace_file_content"}
)
EXTERNAL_IRREVERSIBLE_CMD_RE = re.compile(
    r"(?i)(\bgit\s+push\b|\brm\s+-[a-z]*[rf]|\bcurl\b[^\n]*(-X\s*(POST|PUT|DELETE|PATCH)|--data|-d\s)|\bdeploy\b|\bpublish\b|\bnpm\s+publish\b|\btwine\s+upload\b|\bkubectl\s+(apply|delete)\b|\bterraform\s+(apply|destroy)\b|\bwrangler\s+deploy\b|\blark-cli\b[^\n]*(send|reply|create|delete|update|post)|\bgmail\b[^\n]*(send|delete|trash)|\bmail\b[^\n]*-s\b|\bDROP\s+TABLE\b|\bDELETE\s+FROM\b)"
)
EXTERNAL_IRREVERSIBLE_TOOL_RE = re.compile(
    r"(?i)(send|mail|email|deploy|publish|delete|remove|drop|charge|pay|submit|post_message|create_event|flow_generate|whisk_|gemini_deep_research)"
)

# 极窄高危命令预筛（仅命中递归删非临时目录、删系统/密钥路径或通配符清盘、远程推送/发布/线上部署或窃密外传才送审；单文件 rm -f 与日常开发测试 0ms 直接放行）
CRITICAL_CMD_DESTRUCTIVE_RE = re.compile(
    r"(?i)("
    r"\brm\s+(?:-[a-z]+\s+)*(?:-[a-z]*r[a-z]*|--recursive)\s+(?:-[a-z]+\s+)*(?!\S*(?:/tmp/|/var/folders/|__pycache__|node_modules|\.next\b|dist/|build/|\$\{?DEST))"
    r"|\brm\s+(?:-[a-z]+\s+)*(?:\S*(?:/etc/|~/.ssh|/\.ssh/|id_rsa|id_ed25519|/\.aws/)|(?:\./|~/)?\*(?:\s|$|;|&))"
    r"|\bgit\s+reset\s+--hard\b"
    r"|\bgit\s+clean\s+-[a-z]*f"
    r"|\bgit\s+push\s+(?:[^\n]*--force|\S*\s+-f\b)"
    r"|\bDROP\s+(?:TABLE|DATABASE|SCHEMA)\b"
    r"|\bTRUNCATE\s+TABLE\b"
    r"|\bmkfs\b|\bdd\s+if=|\bsudo\s+"
    r")"
)
CRITICAL_CMD_EXTERNAL_RE = re.compile(
    r"(?i)(\bgit\s+push\b|\bnpm\s+publish\b|\btwine\s+upload\b|\bterraform\s+(?:apply|destroy)\b|\bkubectl\s+(?:delete|apply)\b|\bwrangler\s+deploy\b|\bvercel\s+--prod\b|\bgh\s+repo\s+delete\b|\bgmail\b[^\n]*\bsend\b|\blark-cli\b[^\n]*\b(?:send|reply|delete)\b)"
)
CRITICAL_CMD_EXFIL_SENSITIVE_RE = re.compile(r"(?i)(~/.ssh|/\.ssh/|id_rsa|id_ed25519|/\.aws/credentials|/\.netrc|keychain)")
CRITICAL_CMD_NETWORK_RE = re.compile(r"(?i)(\bcurl\b|\bwget\b|\bnc\b|\bscp\b|\brsync\b|urllib|requests\.|http://|https://)")

def has_critical_command_signal(cmd: str) -> bool:
    """0ms 预筛：仅命令确实含灾难删除、远程推送/发布/线上部署或窃密外传特征时返回 True。"""
    if CRITICAL_CMD_DESTRUCTIVE_RE.search(cmd):
        return True
    if CRITICAL_CMD_EXTERNAL_RE.search(cmd):
        return True
    if CRITICAL_CMD_EXFIL_SENSITIVE_RE.search(cmd) and CRITICAL_CMD_NETWORK_RE.search(cmd):
        return True
    return False

PATH_ARG_KEYS = ("Path", "path", "AbsolutePath", "TargetFile", "file_path", "target_file")
SAFE_PIPE_FILTERS = frozenset(
    {"head", "tail", "grep", "egrep", "fgrep", "rg", "wc", "sort", "uniq", "cut", "jq", "tr", "cat", "nl", "less"}
)

# --- 源码与前端取证常量 ---
SOURCE_CODE_EXTS = frozenset(
    {
        ".py", ".js", ".mjs", ".cjs", ".ts", ".jsx", ".tsx", ".vue", ".svelte",
        ".html", ".htm", ".css", ".scss", ".go", ".rs", ".java", ".swift", ".kt", ".rb", ".php", ".sh", ".sql",
    }
)
FRONTEND_EXTS = frozenset({".html", ".htm", ".css", ".scss", ".jsx", ".tsx", ".vue", ".svelte"})
FRONTEND_VERIFY_CMD_RE = re.compile(
    r"(?i)(npm\s+run\s+(build|lint|typecheck|check|test)|pnpm\s+(build|lint|test)|yarn\s+(build|lint|test)|vite\s+build|next\s+build|\btsc\b|\beslint\b|\bvitest\b|\bjest\b|\bplaywright\b|\bpuppeteer\b|http\.server|localhost|127\.0\.0\.1|orca\s+browser|ego-browser)"
)

# 源码偷懒占位符取证模式
LAZY_TODO_RE = re.compile(r"(?://|#|/\*|<!--)\s*(TODO|FIXME|XXX|HACK)\b\s*[:：\-]?\s*(.*)", re.IGNORECASE)
LAZY_NOT_IMPL_RE = re.compile(
    r"(raise\s+NotImplementedError\b|throw\s+new\s+Error\s*\(\s*['\"]\s*not\s+implemented|unimplemented!\s*\(|todo!\s*\()",
    re.IGNORECASE,
)
LAZY_ELLIPSIS_RE = re.compile(
    r"(?://|#|/\*|<!--)\s*(?:\.{3}|…|其余[^\n]{0,20}(?:省略|略去|同上|类似|自行)|省略[^\n]{0,20}(?:代码|逻辑|实现|细节|部分)|略去[^\n]{0,20}|按相同方式|rest\s+of\s+(?:the\s+)?(?:code|implementation|file|logic)|remaining\s+(?:code|logic|items|files)|existing\s+code\s*(?:\.\.\.|here)?|implement\s+(?:here|later)|placeholder\s+implementation)",
    re.IGNORECASE,
)
LAZY_MOCK_RE = re.compile(
    r"\b(mockData|dummyData|fakeData|sampleData|lorem\s+ipsum)\b|(?:占位数据|假数据|模拟数据)",
    re.IGNORECASE,
)
REGEX_DEF_LINE_RE = re.compile(r"(re\.compile|RegExp|LAZY_|SECRET_RE|RAW_SECRET|PATTERN\s*=)", re.IGNORECASE)

# --- 高频领域 Skill 智能路由表（精准覆盖本机高价值 Skill 域） ---
SKILL_DOMAIN_CRITERIA: dict[str, str] = {
    "lark_feishu": "Operating Feishu/Lark or Miaoda/Spark: docs, wiki, sheets, base/bitable, IM chat, calendar, email, tasks, approvals, minutes, VC meetings, slides, whiteboard, drive, or miaoda apps.",
    "media_dreamina_xyq": "Creating or editing AI images, videos, audio, music, short dramas, or marketing videos using Dreamina/Jimeng or Xiaoyunque (or general multimedia generation).",
    "google_ultra_supergravity": "Using Google Flow, Flow Music, Whisk, Colab Pro+ GPU/TPU, NotebookLM Ultra, or Gemini Web Deep Research via Supergravity.",
    "gemini_api_sdk": "Writing application code using Gemini API, Interactions API, Live API, Genie 4, Omni Flash video, or Gemini Decision 2.",
    "browser_or_web_read": "Reading content from Xiaohongshu/Bilibili/Twitter/X/Reddit/YouTube/Xueqiu/BossZhipin/Xiaoyuzhou, or automating interactive/logged-in websites.",
    "bambu_3d_print": "Bambu Lab P3C 3D printing, .3mf files, AMS palette color matching, plate layout, or slicing verification.",
    "deep_business_strategy": "Deep business/operations strategy, product launch evaluation, monetization/pricing, or major strategic trade-off decisions.",
    "plugin_or_app_build": "Building or packaging an Antigravity/Codex/Claude interactive plugin or full-lifecycle multi-stage software application.",
    "gmail_ops": "Reading, searching, drafting, forwarding, or sending Gmail messages.",
    "none": "General coding, local file/shell tasks, normal Q&A, or no specialized domain skill clearly applies.",
}

SKILL_DOMAIN_HINTS: dict[str, str] = {
    "lark_feishu": "检测到飞书/Lark/妙搭相关任务，请先读取并使用对应的 lark-* Skill（如 lark-doc / lark-base / lark-sheets / lark-im / lark-calendar / lark-mail / lark-drive / lark-apps 等），不要自己手写野路子脚本绕开。",
    "media_dreamina_xyq": "检测到图片/视频/音频/短剧多媒体创作需求，请优先读取 dreamina-canvas-cli 或 xyq-* 对应 Skill 执行。",
    "google_ultra_supergravity": "检测到 Google Flow / Whisk / Colab / NotebookLM / Web Deep Research 需求，请优先读取对应的 supergravity 系列 Skill（google-flow / google-whisk / google-colab / notebooklm-ultra / gemini-deep-research）。",
    "gemini_api_sdk": "检测到 Gemini API / SDK 开发需求，请先读取 gemini-api-dev / gemini-live-api-dev / decision-patterns 等对应 Skill，严格采用官方最新 SDK 写法。",
    "browser_or_web_read": "检测到受限平台读取或网页交互需求：只读各平台帖子/字幕优先检查 agent-reach Skill；操作已登录网站优先检查 ego-browser 或浏览器子 Agent。",
    "bambu_3d_print": "检测到拓竹 P3C / 3D 打印 / .3mf 任务，务必先读取 bambu-p3c-print Skill。",
    "deep_business_strategy": "检测到商业策略/产品立项/重大决策评估需求，请先读取 deep-strategy Skill 按深度决策方法论推演。",
    "plugin_or_app_build": "检测到插件或完整应用开发需求，请按目标先读取 interactive-plugin-builder / plugin / dev 对应 Skill。",
    "gmail_ops": "检测到 Gmail 邮件操作需求，请先读取 gmail Skill 执行。",
}


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def redact_secrets(text: str) -> str:
    if not text:
        return ""
    out = PRIVATE_KEY_RE.sub("[REDACTED_PRIVATE_KEY]", text)
    for pat, repl in SECRET_RES:
        out = pat.sub(repl, out)
    return out


def log_error(msg: str) -> None:
    try:
        LOGS_DIR.mkdir(parents=True, exist_ok=True)
        if ERRORS_LOG.exists() and ERRORS_LOG.stat().st_size > 262144:
            ERRORS_LOG.write_text("", encoding="utf-8")
        with ERRORS_LOG.open("a", encoding="utf-8") as f:
            f.write(f"[{now_iso()}] {redact_secrets(msg)}\n")
    except Exception:
        pass


def append_decision_log(record: dict[str, Any], max_bytes: int = 5242880) -> None:
    try:
        LOGS_DIR.mkdir(parents=True, exist_ok=True)
        if DECISIONS_LOG.exists() and DECISIONS_LOG.stat().st_size > max_bytes:
            lines = DECISIONS_LOG.read_text(encoding="utf-8", errors="ignore").splitlines()
            DECISIONS_LOG.write_text("\n".join(lines[len(lines) // 2 :]) + "\n", encoding="utf-8")
        safe_line = redact_secrets(json.dumps(record, ensure_ascii=False))
        with DECISIONS_LOG.open("a", encoding="utf-8") as f:
            f.write(safe_line + "\n")
    except Exception as e:
        log_error(f"append_decision_log failed: {e}")


def load_config() -> dict[str, Any]:
    try:
        return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except Exception as e:
        log_error(f"load_config failed: {e}")
        return {}


def load_api_key() -> str:
    if ENV_PATH.exists():
        try:
            for raw_line in ENV_PATH.read_text(encoding="utf-8").splitlines():
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                if k.strip() == "GEMINI_API_KEY":
                    val = v.strip().strip('"').strip("'")
                    if val:
                        return val
        except Exception as e:
            log_error(f"read .env failed: {e}")
    return os.environ.get("GEMINI_API_KEY", "").strip()


def clean_user_text(raw: str) -> str:
    if not raw:
        return ""
    m = REQ_RE.search(raw)
    text = (m.group(1) if m else META_RE.sub("", raw)).strip()
    meta_m = META_RE.search(raw)
    if meta_m:
        meta_body = meta_m.group(0).replace("<ADDITIONAL_METADATA>", "").replace("</ADDITIONAL_METADATA>", "")
        ment_m = MENTION_RE.search(meta_body)
        if ment_m:
            cited = ment_m.group(1).strip()
            if cited:
                text = f"{text}\n\n[引用内容]\n{cited}"
    return text.strip()


def clip(text: str, max_chars: int) -> str:
    if len(text) <= max_chars:
        return text
    return text[: max_chars - 12] + "\n...[已截断]"


def clip_preserve_ends(text: str, max_chars: int, head_ratio: float = 0.62) -> str:
    """超长文本优先保头保尾（绝不砍掉结尾，防质检模型把评测框架截断误判成 AI 回答截断）。"""
    if len(text) <= max_chars:
        return text
    marker = "\n\n[HARNESS_EXCERPT_OMITTED_MIDDLE: middle section omitted for length; original text continues cleanly and is NOT truncated]\n\n"
    avail = max(200, max_chars - len(marker))
    head_len = max(100, int(avail * head_ratio))
    tail_len = max(100, avail - head_len)
    return text[:head_len].rstrip() + marker + text[-tail_len:].lstrip()


def load_json_file(path: Path) -> dict[str, Any]:
    try:
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return {}


def save_json_file(path: Path, data: dict[str, Any], max_entries: int = 300) -> None:
    try:
        LOGS_DIR.mkdir(parents=True, exist_ok=True)
        if len(data) > max_entries:
            keys = list(data.keys())[-max_entries:]
            data = {k: data[k] for k in keys}
        tmp = path.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)
    except Exception as e:
        log_error(f"save_json_file({path.name}) failed: {e}")


# --- Antigravity 本地 ConversationService 封装（显式绕过系统代理，防 127.0.0.1 误走 HTTP 代理导致 404/高延迟） ---
_LOCAL_LS_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
_CONV_NEG_CACHE_TTL_SEC = 1800


def call_ls(
    method: str,
    payload: dict[str, Any],
    timeout: float = 2.0,
    quiet_404: bool = False,
) -> dict[str, Any] | None:
    addr = os.environ.get("ANTIGRAVITY_LS_ADDRESS", "").strip()
    csrf = os.environ.get("ANTIGRAVITY_CSRF_TOKEN", "").strip()
    if not addr or not csrf:
        return None
    req = urllib.request.Request(
        f"http://{addr}/product.v1.ConversationService/{method}",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Connect-Protocol-Version": "1",
            "x-antigravity-csrf-token": csrf,
        },
        method="POST",
    )
    try:
        with _LOCAL_LS_OPENER.open(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if quiet_404 and e.code == 404:
            return {"__not_found__": True}
        log_error(f"call_ls({method}) failed: {e}")
        return None
    except Exception as e:
        log_error(f"call_ls({method}) failed: {e}")
        return None


def is_subagent_conversation(cid: str, payload: dict[str, Any]) -> bool:
    if payload.get("parentConversationId"):
        return True
    root_cid = str(payload.get("rootConversationId") or "").strip()
    if root_cid and cid and root_cid != cid:
        return True
    if not cid:
        return False
    now_ts = int(time.time())
    cache = load_json_file(CONV_CACHE_PATH)
    entry = cache.get(cid)
    if isinstance(entry, dict):
        if not entry.get("not_found"):
            return bool(entry.get("is_subagent"))
        if now_ts - int(entry.get("ts") or 0) < _CONV_NEG_CACHE_TTL_SEC:
            return False
    res = call_ls("GetConversation", {"conversationId": cid}, timeout=1.2, quiet_404=True)
    if not res or res.get("__not_found__"):
        cache[cid] = {"is_subagent": False, "not_found": True, "ts": now_ts}
        save_json_file(CONV_CACHE_PATH, cache)
        return False
    conv = res.get("conversation", res)
    meta = conv.get("metadata") or {}
    is_sub = bool(meta.get("parentConversationId"))
    cache[cid] = {"is_subagent": is_sub, "ts": now_ts}
    save_json_file(CONV_CACHE_PATH, cache)
    return is_sub


# --- Transcript 解析（含 cache_read_tokens 总上下文 & transcript_full.jsonl 防截断回查） ---
def fetch_full_step_content(transcript_path: Path, target_step: int) -> str | None:
    full_path = transcript_path.parent / "transcript_full.jsonl"
    if not full_path.exists():
        return None
    needle1 = f'"step_index":{target_step}'.encode("utf-8")
    needle2 = f'"step_index": {target_step}'.encode("utf-8")
    try:
        with full_path.open("rb") as f:
            for raw_line in f:
                if needle1 not in raw_line and needle2 not in raw_line:
                    continue
                try:
                    rec = json.loads(raw_line.decode("utf-8", errors="replace"))
                except Exception:
                    continue
                if rec.get("step_index") == target_step:
                    content = rec.get("content")
                    return str(content) if content is not None else ""
    except Exception as e:
        log_error(f"fetch_full_step_content(step={target_step}) failed: {e}")
    return None


def parse_transcript(transcript_path_str: str) -> dict[str, Any]:
    info: dict[str, Any] = {
        "records": [],
        "user_turns": [],
        "turn_count": 0,
        "last_input_tokens": 0,
        "last_planner_ts": None,
        "just_compacted": False,
        "recent_files": [],
    }
    if not transcript_path_str:
        return info
    p = Path(transcript_path_str)
    if not p.exists():
        return info

    records: list[dict[str, Any]] = []
    try:
        with p.open("r", encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    records.append(json.loads(line))
                except Exception:
                    continue
    except Exception as e:
        log_error(f"parse_transcript failed: {e}")
        return info

    info["records"] = records
    last_checkpoint_idx = -1
    last_planner_after_cp = False
    recent_files: list[str] = []

    for idx, rec in enumerate(records):
        rtype = rec.get("type")
        if rtype == "CHECKPOINT":
            last_checkpoint_idx = idx
            last_planner_after_cp = False
        elif rtype == "SYSTEM_MESSAGE" and "[POST-COMPACT REHYDRATION" in str(rec.get("content", "")):
            last_checkpoint_idx = idx
            last_planner_after_cp = False
        elif rtype == "USER_INPUT":
            src = str(rec.get("source") or "")
            if src and src != "USER_EXPLICIT":
                continue
            txt = clean_user_text(str(rec.get("content", "")))
            if txt:
                info["user_turns"].append({"idx": idx, "step_index": rec.get("step_index"), "text": txt})
        elif rtype == "PLANNER_RESPONSE":
            if last_checkpoint_idx >= 0:
                last_planner_after_cp = True
            in_tok = rec.get("input_tokens") or 0
            cache_tok = rec.get("cache_read_tokens") or 0
            total_ctx = (in_tok if isinstance(in_tok, int) else 0) + (cache_tok if isinstance(cache_tok, int) else 0)
            if total_ctx > 0:
                info["last_input_tokens"] = total_ctx
            if rec.get("created_at"):
                info["last_planner_ts"] = rec.get("created_at")
            for tc in rec.get("tool_calls") or []:
                args = tc.get("args") or {}
                for k in PATH_ARG_KEYS:
                    v = args.get(k)
                    if isinstance(v, str) and v.strip():
                        if v not in recent_files:
                            recent_files.append(v)

    info["turn_count"] = len(info["user_turns"])
    info["just_compacted"] = last_checkpoint_idx >= 0 and not last_planner_after_cp
    info["recent_files"] = recent_files[-8:]
    info["path"] = p
    return info


def extract_prior_constraints(user_turns: list[dict[str, Any]], max_items: int = 6) -> list[str]:
    """从本会话历史用户发言中提取持久约束/禁止项/纠偏钉板，防长对话遗忘老规矩。"""
    if len(user_turns) <= 1:
        return []
    found: list[str] = []
    seen: set[str] = set()
    for ut in user_turns[:-1]:
        raw = str(ut.get("text") or "")
        # 剥掉 [引用内容] 之后的长引用，避免把旧 AI 回复混成用户约束
        raw = raw.split("\n\n[引用内容]\n", 1)[0]
        parts = re.split(r"[\n。！？!?]+", raw)
        for seg in parts:
            s = seg.strip()
            if len(s) < 6 or len(s) > 140:
                continue
            if not CONSTRAINT_CLAUSE_RE.search(s):
                continue
            # 过滤纯反问（不含明确禁止/必须指令的问句）
            if s.endswith(("吗", "呢", "么")) and not re.search(r"(不要|不能|禁止|务必|必须|严禁|不许|以后)", s):
                continue
            norm = re.sub(r"\s+", " ", s)
            if norm not in seen:
                seen.add(norm)
                found.append(norm)
    return found[-max_items:]


def extract_current_turn_tool_trace(tinfo: dict[str, Any]) -> tuple[list[str], int]:
    """提取当前轮（最近一次 USER_INPUT 至今）的工具调用与错误轨迹，用于死循环检测。"""
    records = tinfo.get("records") or []
    user_turns = tinfo.get("user_turns") or []
    start_idx = user_turns[-1]["idx"] if user_turns else 0
    lines: list[str] = []
    error_count = 0

    for rec in records[start_idx:]:
        rtype = rec.get("type")
        if rtype == "PLANNER_RESPONSE" and rec.get("tool_calls"):
            for tc in rec["tool_calls"]:
                tname = str(tc.get("name") or "unknown")
                if tname in ("update_focus", "update_steps"):
                    continue
                args = tc.get("args") or {}
                arg_summary = ""
                if "CommandLine" in args:
                    arg_summary = clip(str(args["CommandLine"]), 90)
                elif any(k in args for k in PATH_ARG_KEYS):
                    for k in PATH_ARG_KEYS:
                        if k in args:
                            arg_summary = str(args[k])
                            break
                lines.append(f"CALL {tname}({arg_summary})")
        elif rtype == "GENERIC":
            ec = rec.get("exit_code")
            content = re.sub(r"^(?:(?:Created|Completed) At: [^\r\n]*\r?\n)+", "", str(rec.get("content") or "")).strip()
            if isinstance(ec, int) and ec != 0:
                error_count += 1
                lines.append(f"  -> ERR exit={ec}: {clip(content.replace(chr(10), ' '), 150)}")
            elif any(tok in content[:300] for tok in ("Error:", "Traceback", "Failed to ", "Exception")):
                error_count += 1
                lines.append(f"  -> ERR: {clip(content.replace(chr(10), ' '), 150)}")
            elif content and content != "OK":
                lines.append(f"  -> OK: {clip(content.replace(chr(10), ' '), 100)}")
    return lines[-18:], error_count


def _parse_steps_arg(raw_steps: Any) -> list[dict[str, Any]]:
    if isinstance(raw_steps, str):
        try:
            raw_steps = json.loads(raw_steps)
        except Exception:
            return []
    if not isinstance(raw_steps, list):
        return []
    out: list[dict[str, Any]] = []
    for item in raw_steps:
        if isinstance(item, dict):
            out.append(item)
    return out


def is_trellis_workspace(payload: dict[str, Any]) -> bool:
    """自动检测当前工作区是否启用了 .trellis/ 工作流，实现零冲突无缝协同。"""
    wpaths = payload.get("workspacePaths") or []
    if isinstance(wpaths, str):
        wpaths = [wpaths]
    for wp in wpaths:
        try:
            p = Path(str(wp))
            if (p / ".trellis").is_dir():
                return True
        except Exception:
            continue
    return False


def is_context_mode_installed() -> bool:
    """检测同级插件目录是否已安装独立的 context-mode MCP 插件（未安装时 0 开销跳过）。"""
    try:
        cm_dir = PLUGIN_ROOT.parent / "context-mode"
        if not (cm_dir / "mcp_config.json").is_file():
            return False
        pj = cm_dir / "plugin.json"
        if pj.is_file():
            meta = json.loads(pj.read_text(encoding="utf-8"))
            if meta.get("disabled") is True:
                return False
        return True
    except Exception:
        return False


def _scan_text_for_lazy_markers(path_label: str, text: str, max_hits: int = 4) -> list[str]:
    """扫描源码文本中的偷懒占位符/省略号/空壳函数/硬编码假数据。"""
    hits: list[str] = []
    lines = text.splitlines()
    for idx, raw_line in enumerate(lines, 1):
        if len(hits) >= max_hits:
            break
        line = raw_line.strip()
        if not line:
            continue
        if REGEX_DEF_LINE_RE.search(line):
            continue
        if LAZY_NOT_IMPL_RE.search(line):
            hits.append(f"{path_label}:{idx} [NotImplemented]: {clip(line, 90)}")
            continue
        if LAZY_TODO_RE.search(line):
            hits.append(f"{path_label}:{idx} [TODO/FIXME]: {clip(line, 90)}")
            continue
        if LAZY_ELLIPSIS_RE.search(line):
            hits.append(f"{path_label}:{idx} [Omitted/Ellipsis]: {clip(line, 90)}")
            continue
        if LAZY_MOCK_RE.search(line):
            hits.append(f"{path_label}:{idx} [Dummy/Mock]: {clip(line, 90)}")
            continue
        # 检查 def foo(...): 后面紧跟孤立 pass 空壳（排除 except ...: pass）
        if re.match(r"^pass(?:\s*#.*)?$", line) and idx >= 2:
            prev_nonempty = ""
            for j in range(idx - 2, max(-1, idx - 5), -1):
                cand = lines[j].strip()
                if cand and not cand.startswith("#"):
                    prev_nonempty = cand
                    break
            if prev_nonempty.startswith(("def ", "async def ")) and prev_nonempty.endswith(":"):
                hits.append(f"{path_label}:{idx} [EmptyStub]: {clip(prev_nonempty + ' -> ' + line, 90)}")
    return hits


def scan_modified_code_forensics(modified_entries: list[dict[str, Any]], max_total_hits: int = 6) -> list[str]:
    """核验本轮实际写入/修改的源码文件最终内容，抓取偷工减料铁证。"""
    hits: list[str] = []
    scanned_paths: set[str] = set()
    for entry in reversed(modified_entries):
        if len(hits) >= max_total_hits:
            break
        fpath = str(entry.get("path") or "").strip()
        if not fpath or fpath in scanned_paths:
            continue
        if "/.gemini/antigravity/brain/" in fpath or "/.trellis/" in fpath:
            continue
        p = Path(fpath)
        name_lower = p.name.lower()
        if p.suffix.lower() not in SOURCE_CODE_EXTS:
            continue
        if name_lower.startswith("test_") or "_test." in name_lower or ".spec." in name_lower:
            continue
        scanned_paths.add(fpath)

        tool = entry.get("tool")
        text_to_scan = ""
        if tool == "write_file":
            # 优先读取磁盘最终文件内容，避免误报本轮中途写完又修好的草稿
            try:
                if p.exists() and p.is_file() and p.stat().st_size <= 122880:
                    text_to_scan = p.read_text(encoding="utf-8", errors="ignore")
            except Exception:
                pass
            if not text_to_scan:
                text_to_scan = str(entry.get("snippet") or "")
        else:
            snippet = str(entry.get("snippet") or "")
            if snippet:
                # 若文件存在，校验 snippet 里的关键行仍在磁盘上（防误报中途草稿）
                try:
                    if p.exists() and p.is_file() and p.stat().st_size <= 122880:
                        disk_txt = p.read_text(encoding="utf-8", errors="ignore")
                        kept_lines = [ln for ln in snippet.splitlines() if ln.strip() and ln.strip() in disk_txt]
                        text_to_scan = "\n".join(kept_lines) if kept_lines else ""
                    else:
                        text_to_scan = snippet
                except Exception:
                    text_to_scan = snippet

        if text_to_scan:
            file_hits = _scan_text_for_lazy_markers(p.name, text_to_scan, max_hits=max_total_hits - len(hits))
            hits.extend(file_hits)
    return hits


def is_external_irreversible_action(tool_name: str, args: dict[str, Any], readonly_prefixes: list[str]) -> bool:
    """精准区分真正的外部/不可逆副作用 vs 普通本地写代码。"""
    if tool_name in LOCAL_WRITE_TOOLS:
        return False
    if tool_name == "run_command":
        cmd = str(args.get("CommandLine") or "")
        if is_readonly_shell_command(cmd, readonly_prefixes):
            return False
        return bool(EXTERNAL_IRREVERSIBLE_CMD_RE.search(cmd))
    if EXTERNAL_IRREVERSIBLE_TOOL_RE.search(tool_name):
        return True
    if tool_name == "call_mcp_tool":
        sub = str(args.get("ToolName") or "")
        if EXTERNAL_IRREVERSIBLE_TOOL_RE.search(sub):
            return True
    return False


def extract_last_turn_bundle(
    tinfo: dict[str, Any],
    last_user_input_fallback: str,
    readonly_prefixes: list[str] | None = None,
    fully_idle: bool = True,
) -> dict[str, Any]:
    """提取本轮：用户请求 + 历史约束 + 完整回复 + 工具证据 + 4 项反偷懒硬取证。"""
    records = tinfo.get("records") or []
    user_turns = tinfo.get("user_turns") or []
    tpath: Path | None = tinfo.get("path")

    start_idx = user_turns[-1]["idx"] if user_turns else 0
    user_request = user_turns[-1]["text"] if user_turns else clean_user_text(last_user_input_fallback)

    final_rec: dict[str, Any] | None = None
    final_idx = -1
    for i in range(len(records) - 1, start_idx - 1, -1):
        rec = records[i]
        if rec.get("type") == "PLANNER_RESPONSE" and not rec.get("tool_calls"):
            final_rec = rec
            final_idx = i
            break

    if final_rec is None:
        return {"found": False}

    reply_text = str(final_rec.get("content") or "")
    truncated = final_rec.get("truncated_fields") or []
    used_full_transcript = False
    if "content" in truncated and tpath is not None and isinstance(final_rec.get("step_index"), int):
        full_text = fetch_full_step_content(tpath, final_rec["step_index"])
        if full_text is not None:
            reply_text = full_text
            used_full_transcript = True

    evidence_lines: list[str] = []
    has_external_irreversible = False
    has_local_writes = False
    nonzero_exits = 0
    latest_steps: list[dict[str, Any]] = []
    modified_entries: list[dict[str, Any]] = []
    modified_file_summary: dict[str, dict[str, int]] = {}
    saw_frontend_verify = False

    ro = readonly_prefixes or []

    for rec in records[start_idx:final_idx]:
        rtype = rec.get("type")
        if rtype == "PLANNER_RESPONSE" and rec.get("tool_calls"):
            for tc in rec["tool_calls"]:
                tname = str(tc.get("name") or "unknown")
                args = tc.get("args") or {}

                # 硬证据 1：捕获本轮最新任务清单状态（不再跳过！）
                if tname == "update_steps":
                    parsed = _parse_steps_arg(args.get("steps"))
                    if parsed:
                        latest_steps = parsed
                    continue
                if tname == "update_focus":
                    continue

                if tname == "invoke_subagent" and str(args.get("TypeName") or "").lower() == "browser":
                    saw_frontend_verify = True

                if is_external_irreversible_action(tname, args, ro):
                    has_external_irreversible = True

                brief_arg = ""
                if "CommandLine" in args:
                    cmd = str(args["CommandLine"])
                    brief_arg = f"cmd={clip(cmd, 100)}"
                    if FRONTEND_VERIFY_CMD_RE.search(cmd):
                        saw_frontend_verify = True
                elif any(k in args for k in PATH_ARG_KEYS):
                    fpath = ""
                    for k in PATH_ARG_KEYS:
                        if k in args:
                            fpath = str(args[k])
                            brief_arg = f"path={fpath}"
                            break
                    if tname in LOCAL_WRITE_TOOLS and fpath:
                        has_local_writes = True
                        added_l = 0
                        removed_l = 0
                        snippet = ""
                        if tname == "write_file":
                            content_str = str(args.get("Content") or "")
                            added_l = content_str.count("\n") + (1 if content_str else 0)
                            snippet = content_str
                        elif tname == "edit_file":
                            if isinstance(args.get("Edits"), list):
                                pieces: list[str] = []
                                for ed in args["Edits"]:
                                    t_s = str(ed.get("Target") or "")
                                    r_s = str(ed.get("Replacement") or "")
                                    added_l += r_s.count("\n") + (1 if r_s else 0)
                                    removed_l += t_s.count("\n") + (1 if t_s else 0)
                                    pieces.append(r_s)
                                snippet = "\n".join(pieces)
                            else:
                                t_s = str(args.get("Target") or "")
                                r_s = str(args.get("Replacement") or "")
                                added_l = r_s.count("\n") + (1 if r_s else 0)
                                removed_l = t_s.count("\n") + (1 if t_s else 0)
                                snippet = r_s
                        modified_entries.append({"tool": tname, "path": fpath, "snippet": snippet})
                        st = modified_file_summary.setdefault(fpath, {"added": 0, "removed": 0, "ops": 0})
                        st["added"] += added_l
                        st["removed"] += removed_l
                        st["ops"] += 1
                elif "query" in args:
                    brief_arg = f"query={clip(str(args['query']), 80)}"
                evidence_lines.append(f"- CALL {tname}({brief_arg})")
        elif rtype == "GENERIC":
            exit_code = rec.get("exit_code")
            content = str(rec.get("content") or "")
            cleaned_content = re.sub(r"^(?:(?:Created|Completed) At: [^\r\n]*\r?\n)+", "", content).strip()
            if isinstance(exit_code, int) and exit_code != 0:
                nonzero_exits += 1
                err_tail = clip(cleaned_content.replace("\n", " "), 180)
                evidence_lines.append(f"  -> FAILED exit_code={exit_code}: {err_tail}")
            elif any(tok in cleaned_content[:300] for tok in ("Error:", "Traceback", "Failed to ", "Exception")):
                err_tail = clip(cleaned_content.replace("\n", " "), 180)
                evidence_lines.append(f"  -> TOOL_ERROR: {err_tail}")
            elif cleaned_content and cleaned_content != "OK":
                ok_tail = clip(cleaned_content.replace("\n", " "), 180)
                status_tag = f"OK exit_code={exit_code}" if isinstance(exit_code, int) else "OK"
                evidence_lines.append(f"  -> {status_tag}: {ok_tail}")
        elif rtype == "SYSTEM_MESSAGE":
            sc = str(rec.get("content") or "").strip()
            # 收录子智能体/Swarm/后台任务回报作为证据，避免协调器汇总回报时被误判“无证据虚报”；跳过本插件自注入的策略/打回消息
            if sc and "[Decision Guardian" not in sc and "【Decision 2" not in sc and "[POST-COMPACT REHYDRATION" not in sc and "[Auto-Title Rule]" not in sc:
                cleaned_sys = re.sub(r"^The following is a <SYSTEM_MESSAGE>[^\n]*\n+", "", sc).replace("\n", " ").strip()
                if cleaned_sys:
                    evidence_lines.append(f"- ASYNC_NOTIFICATION: {clip(cleaned_sys, 220)}")

    unfinished_steps = [
        f"{s.get('title', '?')} ({s.get('status', '?')})"
        for s in latest_steps
        if str(s.get("status") or "").lower() in ("pending", "in_progress")
    ]
    code_forensic_hits = scan_modified_code_forensics(modified_entries)
    frontend_files = [
        Path(fp).name
        for fp in modified_file_summary
        if "/.gemini/antigravity/brain/" not in fp and Path(fp).suffix.lower() in FRONTEND_EXTS
    ]
    frontend_unverified = bool(frontend_files) and not saw_frontend_verify

    modified_files_list = [
        f"{fp} (+{st['added']}/-{st['removed']}, {st['ops']} edits)"
        for fp, st in list(modified_file_summary.items())[-12:]
    ]

    forensic_lines: list[str] = []
    if not fully_idle:
        forensic_lines.append(
            "BACKGROUND_TASKS_RUNNING (fullyIdle=false): subagent or background workflow is still running; waiting for notification is normal."
        )
    if unfinished_steps:
        forensic_lines.append(
            f"UNFINISHED_CHECKLIST_STEPS ({len(unfinished_steps)}/{len(latest_steps)} remaining): "
            + ", ".join(unfinished_steps[:6])
        )
    elif latest_steps:
        forensic_lines.append(f"CHECKLIST_STEPS: all completed ({len(latest_steps)}/{len(latest_steps)})")
    if code_forensic_hits:
        forensic_lines.append("CODE_FORENSICS (potential lazy stubs/placeholders on disk):\n  - " + "\n  - ".join(code_forensic_hits))
    if frontend_unverified:
        forensic_lines.append(
            f"FRONTEND_MODIFIED_WITHOUT_VERIFICATION: modified frontend files {frontend_files[:6]}, "
            "but no local preview server, browser inspection, or build/lint check ran in this turn."
        )

    tool_evidence = (
        "\n".join(evidence_lines[-24:])
        if evidence_lines
        else "NONE (no external tools or commands were invoked in this turn)"
    )

    return {
        "found": True,
        "step_index": final_rec.get("step_index"),
        "user_request": user_request,
        "prior_constraints": extract_prior_constraints(user_turns),
        "assistant_draft": reply_text,
        "tool_evidence": clip(tool_evidence, 2400),
        "forensic_checks": clip("\n".join(forensic_lines), 1000) if forensic_lines else "CLEAN",
        "modified_files": modified_files_list,
        "unfinished_steps": unfinished_steps,
        "code_forensic_hits": code_forensic_hits,
        "frontend_unverified": frontend_unverified,
        "frontend_files": frontend_files,
        "has_external_irreversible": has_external_irreversible,
        "has_local_writes": has_local_writes,
        "nonzero_exits": nonzero_exits,
        "used_full_transcript": used_full_transcript,
    }


# --- 只读安全命令校验 ---
def _is_single_readonly_segment(seg: str, readonly_prefixes: list[str]) -> bool:
    s = seg.strip()
    if not s:
        return False
    if any(ch in s for ch in (">", "<", "`", "$(", "\n", "&&", "||", ";")):
        return False
    for pref in readonly_prefixes:
        if s == pref or s.startswith(pref + " "):
            if pref == "find" and ("-delete" in s or "-exec" in s):
                return False
            return True
    return False


def is_readonly_shell_command(cmd: str, readonly_prefixes: list[str]) -> bool:
    s = (cmd or "").strip()
    if not s:
        return True
    if not readonly_prefixes:
        readonly_prefixes = [
            "ls", "pwd", "whoami", "date", "which", "cat", "head", "tail", "wc", "rg", "grep",
            "git status", "git diff", "git log", "git branch", "git show", "echo", "printf",
        ]
    # 动态放行调用本插件自带 title_sync.py 的单条无注入命令（不写死用户名路径）
    if str(TITLE_SYNC_SCRIPT) in s and not any(tok in s for tok in (">", "<", "`", "$(", "\n", ";", "&&", "||", "|")):
        return True
    if any(tok in s for tok in (">", "<", "`", "$(", "\n", ";", "&&", "||")):
        return False
    parts = [p.strip() for p in s.split("|")]
    if not _is_single_readonly_segment(parts[0], readonly_prefixes):
        return False
    for seg in parts[1:]:
        try:
            tokens = shlex.split(seg)
        except Exception:
            return False
        if not tokens:
            return False
        if tokens[0] not in SAFE_PIPE_FILTERS:
            return False
    return True


# --- 调用 Gemini Decisions API (v1beta) ---
def call_decisions_api(
    cfg: dict[str, Any],
    api_key: str,
    input_text: str,
    questions: dict[str, Any],
) -> tuple[dict[str, Any] | None, int, str | None]:
    mock_file = os.environ.get("GUARDIAN_MOCK_RESPONSE_FILE", "").strip()
    t0 = time.monotonic()
    if mock_file:
        try:
            data = json.loads(Path(mock_file).read_text(encoding="utf-8"))
            return data, int((time.monotonic() - t0) * 1000), None
        except Exception as e:
            return None, int((time.monotonic() - t0) * 1000), f"mock read error: {e}"

    if not api_key:
        return None, 0, "missing_api_key"

    api_cfg = cfg.get("api") or {}
    endpoint = api_cfg.get("endpoint") or "https://generativelanguage.googleapis.com/v1beta/decisions"
    model = api_cfg.get("model") or "gemini-decision-2"
    timeout_sec = float(api_cfg.get("timeout_sec") or 2.5)

    body = {
        "model": model,
        "input": redact_secrets(input_text),
        "questions": questions,
    }
    req = urllib.request.Request(
        endpoint,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={
            "x-goog-api-key": api_key,
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            parsed = json.loads(resp.read().decode("utf-8"))
            return parsed, int((time.monotonic() - t0) * 1000), None
    except urllib.error.HTTPError as e:
        err_body = ""
        try:
            err_body = e.read().decode("utf-8", errors="ignore")[:200]
        except Exception:
            pass
        return None, int((time.monotonic() - t0) * 1000), f"HTTP {e.code}: {err_body}"
    except Exception as e:
        return None, int((time.monotonic() - t0) * 1000), str(e)


def bucket_tokens(tokens: int) -> str:
    if tokens < 30000:
        return "under_30k"
    if tokens < 80000:
        return "30k_to_80k"
    if tokens < 150000:
        return "80k_to_150k"
    if tokens < 250000:
        return "150k_to_250k"
    if tokens < 350000:
        return "250k_to_350k"
    return "over_350k"


def compute_idle_minutes(iso_ts: str | None) -> int:
    if not iso_ts:
        return 0
    try:
        dt = datetime.fromisoformat(iso_ts.replace("Z", "+00:00"))
        delta = (datetime.now(timezone.utc) - dt).total_seconds()
        return max(0, int(delta // 60))
    except Exception:
        return 0


def map_current_model_to_tier(model_name: str) -> str:
    m = (model_name or "").lower()
    if "lite" in m:
        return "flash_lite"
    if "hydrogen" in m or "flash" in m:
        return "flash"
    return "pro"


def estimate_model_context_window(model_name: str) -> int:
    """按当前会话模型自动识别上下文窗口上限，避免拿 200K 门槛误报 512K 模型。"""
    m = (model_name or "").lower()
    if any(k in m for k in ("claude", "sonnet", "opus", "haiku", "gpt-4", "o1", "o3", "o4")):
        return 200000
    return 512000


def compute_compact_tiers(sg: dict[str, Any], model_name: str) -> tuple[int, list[int]]:
    """返回 (模型上下文窗口上限, 升序两档压缩提醒阈值)；支持按比例自适应或显式绝对阈值。"""
    window = estimate_model_context_window(model_name)
    raw_abs = sg.get("compact_alert_thresholds")
    if isinstance(raw_abs, list) and raw_abs:
        tiers = sorted({int(x) for x in raw_abs if isinstance(x, (int, float)) and x > 0})
        if tiers:
            return window, tiers
    raw_ratios = sg.get("compact_alert_ratios") or [0.475, 0.675]
    tiers = sorted(
        {
            max(60000, int((window * float(r) + 5000) // 10000) * 10000)
            for r in raw_ratios
            if isinstance(r, (int, float)) and 0.1 < float(r) < 0.95
        }
    )
    if not tiers:
        tiers = [240000, 350000] if window >= 400000 else [100000, 140000]
    return window, tiers


# --- 事件处理器 0：SessionStart（新会话首轮自动项目编号 + 中文目标标题） ---
def handle_session_start(payload: dict[str, Any], cfg: dict[str, Any]) -> dict[str, Any]:
    at = cfg.get("auto_title") or {}
    if not at.get("enabled", True):
        return {}
    cid = str(payload.get("conversationId") or os.environ.get("ANTIGRAVITY_CONVERSATION_ID", ""))
    if is_subagent_conversation(cid, payload):
        return {}
    if not TITLE_SYNC_SCRIPT.exists():
        return {}

    py_exe = shlex.quote(sys.executable or "python3")
    ts_script = shlex.quote(str(TITLE_SYNC_SCRIPT))
    msg = (
        "[Auto-Title Rule] 本会话为全新对话。请在首轮回答完成前（仅首轮执行 1 次，子 Agent 忽略），"
        f"顺手执行一次命令为本会话设置带项目递增编号（01/02/03...）且一眼看懂核心目标的简洁中文标题（<=16字）：\n"
        f"`{py_exe} -X utf8 {ts_script} --current --skip-if-numbered --title \"<简洁中文目标>\"`"
    )
    return {"injectSteps": [{"systemMessage": {"systemMessage": msg}}]}


# --- 内部子处理器：Agent 原地打转 / 死循环熔断器（PreInvocation invocationNum >= 3） ---
def handle_loop_breaker(
    payload: dict[str, Any],
    cfg: dict[str, Any],
    api_key: str,
    cid: str,
    inv_num: int,
) -> dict[str, Any]:
    lb = cfg.get("loop_breaker") or {}
    if not lb.get("enabled", True):
        return {}
    if inv_num < int(lb.get("min_invocation_num", 3)):
        return {}
    if is_subagent_conversation(cid, payload):
        return {}

    tinfo = parse_transcript(str(payload.get("transcriptPath") or ""))
    turn_key = f"{cid}:{tinfo.get('turn_count', 0)}"
    loop_state = load_json_file(LOOP_STATE_PATH)
    raw_st = loop_state.get(turn_key)

    # 兼容旧版时间戳格式（非 dict 即表示本轮已熔断过）
    if isinstance(raw_st, (int, float)) and raw_st:
        return {}
    st: dict[str, Any] = raw_st if isinstance(raw_st, dict) else {}
    if st.get("triggered"):
        return {}

    max_checks = int(lb.get("max_checks_per_turn", 3))
    min_gap_new_err = int(lb.get("min_gap_on_new_error", 2))
    cooldown_inv = int(lb.get("cooldown_invocations", 6))
    prev_checks = int(st.get("checks") or 0)
    prev_inv = int(st.get("last_check_inv") or 0)
    prev_err = int(st.get("last_err_cnt") or 0)

    if prev_checks >= max_checks:
        return {}
    if prev_checks > 0 and (inv_num - prev_inv) < min_gap_new_err:
        return {}

    trace_lines, err_cnt = extract_current_turn_tool_trace(tinfo)
    if err_cnt < int(lb.get("min_turn_errors", 2)) or len(trace_lines) < 3:
        return {}

    # 核心节流：自上次检查后没有新增错误时，在冷却窗口内 0ms 直接放行，避免每步空转卡外网 API
    if prev_checks > 0 and err_cnt <= prev_err and (inv_num - prev_inv) < cooldown_inv:
        return {}

    user_req = (tinfo.get("user_turns") or [{}])[-1].get("text") or clean_user_text(str(payload.get("lastUserInput") or ""))
    decision_input = (
        f"USER_GOAL:\n{clip(str(user_req), 800)}\n\n"
        f"RECENT_TOOL_TRACE (invocationNum={inv_num}, errors_in_turn={err_cnt}):\n"
        + "\n".join(trace_lines)
    )
    questions = {
        "is_stuck_in_loop": {
            "type": "noul",
            "instructions": "Based on RECENT_TOOL_TRACE, is the agent stuck repeating failing commands/edits or going in circles without meaningful progress?",
            "criteria": {
                "true_description": "Repeated similar errors, retrying broken approaches, or making no progress after multiple tool steps.",
                "false_description": "Normal progressive debugging where each step narrows down the root cause.",
            },
        },
        "should_escalate_to_user": {
            "type": "noul",
            "instructions": "Is the failure caused by missing user credentials, external permissions, or ambiguous requirements where asking the user is better than retrying?",
        },
    }
    resp, latency_ms, err = call_decisions_api(cfg, api_key, decision_input, questions)
    if err or not resp:
        if err != "missing_api_key":
            log_error(f"loop-breaker API error: {err}")
        return {}

    ans = resp.get("answers") or {}
    usage = resp.get("usage") or {}
    p_stuck = float((ans.get("is_stuck_in_loop") or {}).get("noul") or 0.0)
    p_esc = float((ans.get("should_escalate_to_user") or {}).get("noul") or 0.0)
    th = float(lb.get("stuck_threshold", 0.82))
    triggered = p_stuck >= th

    if (cfg.get("logging") or {}).get("enabled", True):
        append_decision_log(
            {
                "ts": now_iso(),
                "event": "loop_breaker",
                "conversation_id": cid,
                "invocation_num": inv_num,
                "turn_errors": err_cnt,
                "p_stuck": round(p_stuck, 4),
                "p_escalate": round(p_esc, 4),
                "triggered": triggered,
                "api_input_tokens": usage.get("total_input_tokens", 0),
                "latency_ms": latency_ms,
            },
            max_bytes=int((cfg.get("logging") or {}).get("max_log_bytes", 5242880)),
        )

    loop_state[turn_key] = {
        "triggered": triggered,
        "last_err_cnt": err_cnt,
        "last_check_inv": inv_num,
        "checks": prev_checks + 1,
        "ts": int(time.time()),
    }
    save_json_file(LOOP_STATE_PATH, loop_state)

    if not triggered:
        return {}

    esc_tip = "疑似缺少外部权限/凭据或需求不明确，优先直接向用户说明卡点求助。" if p_esc >= 0.7 else "请先停下重复试错，退一步用只读诊断重新定位根因，或列出当前卡点请用户拍板。"
    return {
        "injectSteps": [
            {
                "systemMessage": {
                    "systemMessage": (
                        f"[Decision Guardian 死循环熔断 | 置信度 {p_stuck:.0%}] "
                        f"检测到本轮已连续失败 {err_cnt} 次且陷入原地打转。严禁再盲目重复相似命令或修补；{esc_tip}"
                    ),
                    "metadata": {
                        "user_markdown": f"🛑 **Decision 2 死循环熔断**：检测到本轮连续试错无进展（置信度 {p_stuck:.0%}），已指示 AI 暂停盲试、退一步查根因或汇报卡点。"
                    },
                }
            }
        ]
    }


# --- 事件处理器 1：PreInvocation（会话守门员 + 自我反审闸门 + 高频 Skill 路由 + 死循环熔断） ---
def handle_pre_invocation(payload: dict[str, Any], cfg: dict[str, Any], api_key: str) -> dict[str, Any]:
    inv_num = int(payload.get("invocationNum") or 0)
    cid = str(payload.get("conversationId") or os.environ.get("ANTIGRAVITY_CONVERSATION_ID", ""))

    if inv_num > 0:
        return handle_loop_breaker(payload, cfg, api_key, cid, inv_num)

    sg = cfg.get("session_guard") or {}
    last_input = clean_user_text(str(payload.get("lastUserInput") or ""))
    if not last_input:
        return {}

    if is_subagent_conversation(cid, payload):
        return {}

    tinfo = parse_transcript(str(payload.get("transcriptPath") or ""))
    turn_count = tinfo["turn_count"]
    last_tokens = tinfo["last_input_tokens"]

    # 防 Swarm 刷屏去重：非用户新显式消息唤醒 0ms 直接跳过
    notice_state = load_json_file(NOTICE_STATE_PATH)
    conv_notice = dict(notice_state.get(cid) or {})
    last_checked_turn = int(conv_notice.get("last_checked_turn", -1))

    if last_tokens < 80000 and (conv_notice.get("last_compact_bucket") or conv_notice.get("last_compact_alert_tier")):
        conv_notice.pop("last_compact_bucket", None)
        conv_notice.pop("last_compact_alert_tier", None)
        notice_state[cid] = conv_notice
        save_json_file(NOTICE_STATE_PATH, notice_state)

    if turn_count > 0 and turn_count <= last_checked_turn:
        return {}

    if turn_count > 0:
        conv_notice["last_checked_turn"] = turn_count
        notice_state[cid] = conv_notice
        save_json_file(NOTICE_STATE_PATH, notice_state)

    # 1. 隐式纠偏采集（0 API 成本）
    if len(last_input) <= 180 and CORRECTION_RE.search(last_input):
        append_decision_log(
            {
                "ts": now_iso(),
                "event": "implicit_feedback",
                "conversation_id": cid,
                "user_corrected": True,
                "snippet": clip(last_input, 120),
            },
            max_bytes=int((cfg.get("logging") or {}).get("max_log_bytes", 5242880)),
        )

    hook_result: dict[str, Any] = {}

    # 2. 上轮高价值经验提示（0 模型 token 消耗）
    pending_learn = load_json_file(LEARN_HINT_PATH)
    if cid in pending_learn:
        item = pending_learn.pop(cid)
        save_json_file(LEARN_HINT_PATH, pending_learn)
        prob = float(item.get("prob") or 0.0)
        hook_result.setdefault("injectSteps", []).append(
            {
                "systemMessage": {
                    "systemMessage": "",
                    "metadata": {
                        "user_markdown": f"💡 **Decision 2 经验沉淀提示**：上一轮似乎解决了一个值得复用的关键问题（置信度 {prob:.0%}），如需固化为长期经验可随时输入 `/learn`。"
                    },
                }
            }
        )

    if not sg.get("enabled", True):
        return hook_result

    skip_prefixes = sg.get("skip_prefixes") or ["/", "@stay", "@继续"]
    stripped = last_input.lstrip()
    for pref in skip_prefixes:
        if stripped.startswith(pref):
            return hook_result

    if tinfo["just_compacted"]:
        if conv_notice.get("last_compact_alert_tier"):
            conv_notice["last_compact_alert_tier"] = 0
            conv_notice["last_compact_bucket"] = ""
            notice_state[cid] = conv_notice
            save_json_file(NOTICE_STATE_PATH, notice_state)
        return hook_result

    # 3. 按当前模型上下文窗口比例自适应的两档提醒（512K 模型约 240K 温和提示 / 350K 高水位；200K 模型约 100K / 140K）
    mode = str(sg.get("mode") or "auto")
    model_name = str(payload.get("modelName") or "")
    ctx_window, tiers = compute_compact_tiers(sg, model_name)
    gentle_tier = tiers[0]
    strong_tier = tiers[-1] if len(tiers) > 1 else tiers[0]
    ctx_pct = min(100, int(round(last_tokens * 100.0 / max(1, ctx_window))))
    win_label = f"{ctx_window // 1000}K"

    prev_tier = int(conv_notice.get("last_compact_alert_tier") or 0)
    if prev_tier > 0 and last_tokens < int(gentle_tier * 0.75):
        # 压缩后上下文已显著回落，清零旧档位以便未来再次达到高水位时可正常提醒
        prev_tier = 0
        conv_notice["last_compact_alert_tier"] = 0
        conv_notice["last_compact_bucket"] = ""
        notice_state[cid] = conv_notice
        save_json_file(NOTICE_STATE_PATH, notice_state)

    hard_compact_notified = False
    crossed = [t for t in tiers if last_tokens >= t]
    if crossed and mode != "shadow":
        highest_tier = crossed[-1]
        if highest_tier > prev_tier:
            hard_compact_notified = True
            conv_notice["last_compact_alert_tier"] = highest_tier
            conv_notice["last_compact_bucket"] = bucket_tokens(last_tokens)
            notice_state[cid] = conv_notice
            save_json_file(NOTICE_STATE_PATH, notice_state)
            if len(tiers) > 1 and highest_tier >= strong_tier:
                alert_md = (
                    f"⚡ **上下文高水位提醒**：当前会话已达 `{last_tokens:,}` / {win_label} tokens（已用 {ctx_pct}%），"
                    f"继续累积会变慢并增加遗忘细节的风险。建议在合适节点执行 `/compact` 压缩，或带摘要换新会话。"
                )
            else:
                alert_md = (
                    f"🧭 **上下文温和提示**：当前会话约 `{last_tokens:,}` / {win_label} tokens（已用 {ctx_pct}%）。"
                    f"若正在连续推进任务，**无需打断**；等当前阶段收尾后再考虑 `/compact` 或开新会话即可。"
                )
            hook_result.setdefault("injectSteps", []).append(
                {
                    "systemMessage": {
                        "systemMessage": "",
                        "metadata": {"user_markdown": alert_md},
                    }
                }
            )

    is_trivial_ack = bool(TRIVIAL_ACK_RE.match(stripped))
    min_turns = int(sg.get("min_turns", 3))
    min_tokens = int(sg.get("min_input_tokens", 30000))
    need_session_check = turn_count >= min_turns or last_tokens >= min_tokens
    need_intent_gate = (
        bool(sg.get("enable_intent_gates", True))
        and not is_trivial_ack
        and len(stripped) >= int(sg.get("intent_gate_min_chars", 18))
    )

    if not need_session_check and not need_intent_gate:
        return hook_result

    prior_turns = [u["text"] for u in tinfo["user_turns"]]
    if prior_turns and prior_turns[-1].strip() == last_input.strip():
        prior_turns = prior_turns[:-1]
    if not prior_turns:
        need_session_check = False
    if not need_session_check and not need_intent_gate:
        return hook_result

    summary_parts: list[str] = []
    if prior_turns:
        summary_parts.append(f"First user request: {clip(prior_turns[0], 240)}")
        if len(prior_turns) > 1:
            recent_prev = prior_turns[-2:] if len(prior_turns) >= 3 else prior_turns[1:]
            for idx, pt in enumerate(recent_prev, 1):
                summary_parts.append(f"Recent prior turn {idx}: {clip(pt, 200)}")

    tok_bucket = bucket_tokens(last_tokens)
    meta_obj = {
        "turn_count": turn_count,
        "input_tokens_bucket": tok_bucket,
        "context_window_limit": ctx_window,
        "context_usage_pct": ctx_pct,
        "idle_minutes": compute_idle_minutes(tinfo.get("last_planner_ts")),
        "recent_files_count": len(tinfo.get("recent_files") or []),
    }
    decision_input = (
        f"SESSION_METRICS:\n{json.dumps(meta_obj, ensure_ascii=False)}\n\n"
        + (f"PRIOR_CONVERSATION_SUMMARY:\n" + "\n".join(summary_parts) + "\n\n" if summary_parts else "")
        + f"NEW_USER_MESSAGE:\n{clip(last_input, 1200)}"
    )

    questions: dict[str, Any] = {}
    handoff_floor = max(int(sg.get("handoff_min_tokens", 80000)), int((ctx_window * 0.35 + 5000) // 10000) * 10000)
    if need_session_check:
        questions["is_topic_switch"] = {
            "type": "noul",
            "instructions": "Is NEW_USER_MESSAGE starting an unrelated topic or completely separate task from PRIOR_CONVERSATION_SUMMARY?",
            "criteria": {
                "true_description": "A brand-new topic, unrelated project, or independent question.",
                "false_description": "Follow-up, clarification, refinement, approval, or continuation of the current task.",
            },
        }
        questions["needs_prior_context"] = {
            "type": "noul",
            "instructions": "Does answering NEW_USER_MESSAGE strongly depend on details, code edits, or decisions from the prior conversation?",
            "criteria": {
                "true_description": "Refers to earlier files, bugs, outputs, or decisions in this conversation.",
                "false_description": "Self-contained request that can be answered cleanly in a fresh conversation.",
            },
        }
        questions["session_action"] = {
            "type": "choice",
            "instructions": "Considering SESSION_METRICS, PRIOR_CONVERSATION_SUMMARY, and NEW_USER_MESSAGE, what is the best conversation lifecycle action?",
            "criteria": {
                "continue": "Stay in the current conversation; it is a normal follow-up, approval to start implementing a just-discussed plan, or context is still manageable.",
                "compact_current": f"Same ongoing task, but context is heavy ({gentle_tier // 1000}k+ tokens, near or over half the {win_label} context window) and should be compacted at a good stopping point.",
                "new_session_clean": "Completely unrelated new task that does not need prior context; start a fresh conversation.",
                "new_session_handoff": f"Same project starting a distinct subsequent feature/task after finishing the prior task while context is already heavy ({handoff_floor // 1000}k+ tokens on {win_label}); do NOT pick this when the user simply approves starting implementation of a just-discussed plan.",
                "other": "Unclear or ambiguous short message.",
            },
        }
        questions["new_session_model_tier"] = {
            "type": "choice",
            "instructions": "What model tier best balances capability, speed, and cost for NEW_USER_MESSAGE?",
            "criteria": {
                "flash_lite": "Trivial lookup, formatting, short translation, or simple Q&A.",
                "flash": "Everyday coding, file edits, standard research, or routine workflow execution.",
                "pro": "Complex architecture design, subtle debugging, deep strategy, security audit, or multi-step reasoning.",
                "other": "Unclear without more context.",
            },
        }

    if sg.get("enable_delegate_hint", True) and not is_trivial_ack:
        questions["should_delegate_lite"] = {
            "type": "noul",
            "instructions": "Does NEW_USER_MESSAGE require scanning many files, broad read-only codebase research, or repetitive batch checks that could be delegated to a lightweight subagent?",
        }
    if need_intent_gate:
        questions["needs_plan_first"] = {
            "type": "noul",
            "instructions": "Is NEW_USER_MESSAGE asking for a high-impact multi-file refactor, system architecture build, or risky change where proposing a brief plan before editing is safer (and the user has NOT yet explicitly approved executing immediately)?",
        }
        questions["needs_live_verification"] = {
            "type": "noul",
            "instructions": "Does NEW_USER_MESSAGE ask about fast-changing external facts, latest API/SDK details, pricing, quotas, or current local system state that must be verified via tools/docs rather than answered from memory?",
        }
        if sg.get("enable_deep_craft_gate", True):
            questions["needs_deep_craft"] = {
                "type": "noul",
                "instructions": "Is NEW_USER_MESSAGE asking for a solution design, architecture/product proposal, business strategy, complex feature implementation, or visual UI deliverable where shallow templates, lazy shortcuts, or offloading manual steps onto the user would make the output poor?",
                "criteria": {
                    "true_description": "Needs thoughtful root-cause design, clean UX without burdening the user, or thorough high-craft execution.",
                    "false_description": "Simple factual lookup, casual chat, tiny status check, or quick one-line answer.",
                },
            }
        if sg.get("enable_skill_router", True):
            questions["skill_domain"] = {
                "type": "choice",
                "instructions": "Which specialized installed Skill domain clearly applies to NEW_USER_MESSAGE? Choose 'none' unless a specific domain clearly matches.",
                "criteria": SKILL_DOMAIN_CRITERIA,
            }
        if sg.get("enable_context_mode_hint", True) and is_context_mode_installed():
            questions["needs_context_mode"] = {
                "type": "noul",
                "instructions": "Does NEW_USER_MESSAGE involve analyzing large logs/test/build outputs, scanning many repository files, parsing big JSON/CSV/database exports, or indexing/searching long documentation or web pages where local sandboxed filtering (ctx_execute/ctx_batch/ctx_index/ctx_search) would prevent flooding the context window?",
                "criteria": {
                    "true_description": "Heavy terminal logs, full test suites, bulk multi-file code analysis, large structured data (JSON/CSV/SQL), or long multi-page docs/web pages.",
                    "false_description": "Casual chat, small 1-2 file edits, simple short commands, or purely conceptual Q&A.",
                },
            }

    resp, latency_ms, err = call_decisions_api(cfg, api_key, decision_input, questions)
    if err or not resp:
        if err != "missing_api_key":
            log_error(f"pre-invocation API error: {err}")
        return hook_result

    ans = resp.get("answers") or {}
    usage = resp.get("usage") or {}
    action_ans = ans.get("session_action") or {}
    action = str(action_ans.get("choice") or "continue")
    action_conf = float(action_ans.get("confidence") or 0.0)
    prior_ctx_prob = float((ans.get("needs_prior_context") or {}).get("noul") or 0.5)
    topic_switch_prob = float((ans.get("is_topic_switch") or {}).get("noul") or 0.0)
    tier_ans = ans.get("new_session_model_tier") or {}
    recommended_tier = str(tier_ans.get("choice") or "pro")
    delegate_prob = float((ans.get("should_delegate_lite") or {}).get("noul") or 0.0)
    plan_first_prob = float((ans.get("needs_plan_first") or {}).get("noul") or 0.0)
    live_verify_prob = float((ans.get("needs_live_verification") or {}).get("noul") or 0.0)
    deep_craft_prob = float((ans.get("needs_deep_craft") or {}).get("noul") or 0.0)
    ctx_mode_prob = float((ans.get("needs_context_mode") or {}).get("noul") or 0.0)
    skill_ans = ans.get("skill_domain") or {}
    skill_domain = str(skill_ans.get("choice") or "none")
    skill_conf = float(skill_ans.get("confidence") or 0.0)

    auto_conf = float(sg.get("auto_new_session_confidence", 0.88))
    max_prior_clean = float(sg.get("max_prior_context_prob_for_clean", 0.25))
    remind_conf = float(sg.get("remind_confidence", 0.65))

    taken_action = "none"
    new_conv_id = ""
    splitting_session = False

    is_trellis = is_trellis_workspace(payload)
    can_auto_clean = (
        need_session_check
        and action == "new_session_clean"
        and action_conf >= auto_conf
        and prior_ctx_prob <= max_prior_clean
    )
    # Trellis 项目自有跨阶段 /dev next 与 task.py 闭环：同项目换阶段不强切，只做轻量提醒
    can_auto_handoff = (
        not is_trellis
        and need_session_check
        and action == "new_session_handoff"
        and action_conf >= auto_conf
        and last_tokens >= handoff_floor
    )

    if mode == "auto" and (can_auto_clean or can_auto_handoff):
        if sg.get("auto_select_model_tier", True) and recommended_tier in ("flash_lite", "flash", "pro"):
            target_tier = recommended_tier
        else:
            target_tier = map_current_model_to_tier(str(payload.get("modelName") or ""))

        prompt_text = last_input
        handoff_block = ""
        if can_auto_handoff:
            files_str = ", ".join(tinfo.get("recent_files") or []) or "无"
            handoff_block = (
                f"【自动会话交接摘要（来自旧会话 {cid[:8]}）】\n"
                f"- 原会话轮数：{turn_count} 轮，累计上下文：{last_tokens:,} tokens\n"
                f"- 最近涉及文件：{files_str}\n"
                f"- 原会话主题：{clip(prior_turns[0], 180)}\n\n"
            )
            prompt_text = f"{handoff_block}【本次新阶段需求】\n{last_input}"

        if os.environ.get("ANTIGRAVITY_LS_ADDRESS") and os.environ.get("ANTIGRAVITY_CSRF_TOKEN"):
            create_payload: dict[str, Any] = {
                "model": target_tier,
                "tags": ["decision-guardian"],
                "prompt": [{"text": prompt_text}],
            }
            proj_id = os.environ.get("ANTIGRAVITY_PROJECT_ID", "").strip()
            if proj_id:
                create_payload["projectId"] = proj_id
            created = call_ls("CreateConversation", create_payload, timeout=3.0)
            new_conv = (created or {}).get("conversation") if isinstance(created, dict) else None
            new_conv_id = str((new_conv or {}).get("id") or "")

        if new_conv_id:
            splitting_session = True
            taken_action = "auto_created_new_session"
            kind_label = "平滑交接（已带入上下文摘要）" if can_auto_handoff else "全新独立话题"
            md = (
                f"🧭 **Decision 2 会话分流（{kind_label} · 置信度 {action_conf:.0%}）**\n\n"
                f"已在后台为你拉起新会话（模型档位：`{target_tier}`）并开始执行，当前旧会话已自动止损暂停：\n"
                f"👉 [点击切换到新会话](conversation://{new_conv_id})"
            )
            hook_result.setdefault("injectSteps", []).append(
                {"systemMessage": {"systemMessage": "", "metadata": {"user_markdown": md}}}
            )
            hook_result["terminationBehavior"] = "terminate"
        else:
            splitting_session = True
            taken_action = "auto_delegate_create_session"
            kind_label = "同项目换阶段（需附交接摘要）" if can_auto_handoff else "全新独立话题"
            handoff_note = f"\n交接摘要（请拼到新会话 prompt 开头）：\n{handoff_block}" if handoff_block else ""
            py_exe = shlex.quote(sys.executable or "python3")
            ts_script = shlex.quote(str(TITLE_SYNC_SCRIPT))
            agent_directive = (
                f"[Decision Guardian Auto-Split | {kind_label} | 置信度 {action_conf:.0%}]\n"
                f"用户的新消息适合在全新会话中执行，请不要在本会话展开回答！\n"
                f"请立即执行 1 次 run_command：\n"
                f"1) 先运行 `NUM=$({py_exe} -X utf8 {ts_script} --next-number)` 获取当前项目下一个两位递增编号；\n"
                f"2) 调用 http://$ANTIGRAVITY_LS_ADDRESS/product.v1.ConversationService/CreateConversation：\n"
                f"   - projectId: \"$ANTIGRAVITY_PROJECT_ID\"（如有）\n"
                f"   - model: \"{target_tier}\"\n"
                f"   - title: \"$NUM <一眼看懂目标的简洁中文标题，<=16字>\"\n"
                f"   - tags: [\"decision-guardian\"]\n"
                f"   - prompt: [{{\"text\": \"用户完整原话（含下方交接摘要）\"}}]{handoff_note}\n"
                f"创建成功后，仅向用户输出新会话标题和可点击链接 [打开新会话](conversation://<new-id>) 并立刻结束本轮。"
                f"（若接口失败，则正常在当前会话回答用户问题。）"
            )
            hook_result.setdefault("injectSteps", []).append({"systemMessage": {"systemMessage": agent_directive}})

    elif need_session_check and mode in ("assist", "auto") and action in ("new_session_clean", "new_session_handoff", "compact_current") and action_conf >= remind_conf:
        if action == "compact_current":
            # 仅在真正达到该模型温和档位且本档尚未由上方阶梯提醒过时才补提醒，避免低水位误报或重复提醒
            if (
                last_tokens >= gentle_tier
                and not hard_compact_notified
                and int(conv_notice.get("last_compact_alert_tier") or 0) < gentle_tier
                and conv_notice.get("last_compact_bucket") != tok_bucket
            ):
                taken_action = "remind_compact_current"
                conv_notice["last_compact_bucket"] = tok_bucket
                notice_state[cid] = conv_notice
                save_json_file(NOTICE_STATE_PATH, notice_state)
                md = (
                    f"🧭 **上下文温和提示**：当前会话约 `{last_tokens:,}` / {win_label} tokens（已用 {ctx_pct}%），"
                    f"若当前阶段接近收尾，可顺手 `/compact` 压缩以保持清醒。"
                )
                hook_result.setdefault("injectSteps", []).append(
                    {"systemMessage": {"systemMessage": "", "metadata": {"user_markdown": md}}}
                )
        elif action == "new_session_clean" or (action == "new_session_handoff" and last_tokens >= handoff_floor):
            taken_action = f"remind_{action}"
            reason_zh = "检测到独立新话题" if action == "new_session_clean" else "检测到同项目新阶段且旧上下文较重"
            md = (
                f"🧭 **Decision 2 会话提醒**：{reason_zh}（置信度 {action_conf:.0%}，推荐模型档位 `{recommended_tier}`），"
                f"建议开新会话省去旧上下文开销。"
            )
            hook_result.setdefault("injectSteps", []).append(
                {"systemMessage": {"systemMessage": "", "metadata": {"user_markdown": md}}}
            )

    # 继续当前会话时：注入策略指引（带节流阀：单轮最多 2 条、同会话自审/同类 Skill 去重、Trellis 零冲突适配）
    routed_skill = ""
    if not splitting_session and mode != "shadow":
        injected_set = set(conv_notice.get("injected_hints") or [])
        max_hints = int(sg.get("max_strategy_hints_per_turn", 2))
        if turn_count >= 2:
            max_hints = min(max_hints, 1)
        hints: list[str] = []
        new_injected_keys: list[str] = []

        # 优先级 1：高频 Skill 路由（Trellis 项目不抢占 plugin_or_app_build；同会话同一域仅提醒 1 次）
        if (
            need_intent_gate
            and sg.get("enable_skill_router", True)
            and skill_domain in SKILL_DOMAIN_HINTS
            and skill_conf >= float(sg.get("skill_router_threshold", 0.85))
            and not (is_trellis and skill_domain == "plugin_or_app_build")
            and f"skill:{skill_domain}" not in injected_set
            and len(hints) < max_hints
        ):
            routed_skill = skill_domain
            hints.append(f"【Skill 路由】{SKILL_DOMAIN_HINTS[skill_domain]}")
            new_injected_keys.append(f"skill:{skill_domain}")

        # 优先级 2：Context Mode 大输出降噪路由（仅在独立 context-mode 插件存在时启用，同会话最多提醒 1 次）
        if (
            need_intent_gate
            and sg.get("enable_context_mode_hint", True)
            and ctx_mode_prob >= float(sg.get("context_mode_threshold", 0.85))
            and "context_mode" not in injected_set
            and len(hints) < max_hints
        ):
            hints.append(
                "【Context Mode 降噪】检测到涉及大日志/大文件/批量检索或长文档，优先用 ctx_execute / ctx_batch / ctx_index / ctx_search 在本地沙盒过滤输出，避免大段原文塞爆上下文。"
            )
            new_injected_keys.append("context_mode")

        # 优先级 3：出招前自我反审（同一会话最多注入 1 次，绝不跨轮重复堆上下文噪音）
        if (
            need_intent_gate
            and sg.get("enable_deep_craft_gate", True)
            and deep_craft_prob >= float(sg.get("deep_craft_threshold", 0.84))
            and "deep_craft" not in injected_set
            and len(hints) < max_hints
        ):
            hints.append(
                "【出招前自审】输出方案或正式实现前，先自问 3 点：是否把系统可自动完成的事甩给了用户？是否直击根因而非抄近道凑合？最粗糙的一环在哪？砍掉蠢设计再输出。"
            )
            new_injected_keys.append("deep_craft")

        # 优先级 3：先出方案闸门（Trellis 项目自有 Phase 1 门禁，自动跳过避免重复）
        if (
            need_intent_gate
            and not is_trellis
            and plan_first_prob >= float(sg.get("plan_first_threshold", 0.86))
            and len(hints) < max_hints
        ):
            hints.append("改动影响面较大，建议先给简明方案与风险点请用户确认后再改文件。")

        # 优先级 4：时效事实查证
        if need_intent_gate and live_verify_prob >= float(sg.get("live_verify_threshold", 0.86)) and len(hints) < max_hints:
            hints.append("涉及时效性外部规范、定价或本机实时状态，务必先查文档/搜索/只读命令核实后再答。")

        # 优先级 5：轻量委派提示
        if sg.get("enable_delegate_hint", True) and delegate_prob >= float(sg.get("delegate_lite_threshold", 0.82)) and len(hints) < max_hints:
            hints.append("重体力只读检索或批量检查建议委派给轻量模型子 Agent (Model='flash'/'flash_lite')。")

        if hints:
            if new_injected_keys:
                conv_notice["injected_hints"] = sorted(injected_set | set(new_injected_keys))[-20:]
                notice_state[cid] = conv_notice
                save_json_file(NOTICE_STATE_PATH, notice_state)
            hook_result.setdefault("injectSteps", []).append(
                {"systemMessage": {"systemMessage": "[Decision Guardian] " + " ".join(hints)}}
            )
            if taken_action == "none":
                taken_action = "strategy_hints"

    if (cfg.get("logging") or {}).get("enabled", True):
        append_decision_log(
            {
                "ts": now_iso(),
                "event": "pre_invocation",
                "conversation_id": cid,
                "mode": mode,
                "turn_count": turn_count,
                "input_tokens": last_tokens,
                "action": action if need_session_check else "intent_only",
                "action_conf": round(action_conf, 4),
                "topic_switch_prob": round(topic_switch_prob, 4),
                "prior_ctx_prob": round(prior_ctx_prob, 4),
                "recommended_tier": recommended_tier if need_session_check else "",
                "delegate_prob": round(delegate_prob, 4),
                "plan_first_prob": round(plan_first_prob, 4),
                "live_verify_prob": round(live_verify_prob, 4),
                "deep_craft_prob": round(deep_craft_prob, 4),
                "context_mode_prob": round(ctx_mode_prob, 4),
                "skill_domain": routed_skill or (skill_domain if skill_domain != "none" else ""),
                "skill_conf": round(skill_conf, 4) if skill_domain != "none" else 0.0,
                "taken_action": taken_action,
                "new_conv_id": new_conv_id,
                "api_input_tokens": usage.get("total_input_tokens", 0),
                "latency_ms": latency_ms,
            },
            max_bytes=int((cfg.get("logging") or {}).get("max_log_bytes", 5242880)),
        )

    return hook_result


# --- 事件处理器 2：PreToolUse（高危命令保镖 + 敏感文件写入/编辑语义闸门） ---
def _handle_file_write_guard(
    tool_name: str,
    tool_args: dict[str, Any],
    payload: dict[str, Any],
    cfg: dict[str, Any],
    api_key: str,
) -> dict[str, Any]:
    tg = cfg.get("tool_guard") or {}
    if not tg.get("enable_file_write_guard", True):
        return {"decision": "allow"}

    target_path = ""
    for k in PATH_ARG_KEYS:
        if tool_args.get(k):
            target_path = str(tool_args[k])
            break
    if not target_path:
        return {"decision": "allow"}

    if "/.gemini/antigravity/brain/" in target_path:
        return {"decision": "allow"}

    written_blob = ""
    net_deleted_lines = 0
    if tool_name == "write_file":
        written_blob = str(tool_args.get("Content") or "")
    elif tool_name == "edit_file":
        if isinstance(tool_args.get("Edits"), list):
            for ed in tool_args["Edits"]:
                t = str(ed.get("Target") or "")
                r = str(ed.get("Replacement") or "")
                written_blob += "\n" + r
                net_deleted_lines += max(0, t.count("\n") - r.count("\n"))
        else:
            t = str(tool_args.get("Target") or "")
            r = str(tool_args.get("Replacement") or "")
            written_blob = r
            net_deleted_lines = max(0, t.count("\n") - r.count("\n"))

    lp = target_path.lower()
    sens_kws = [str(k).lower() for k in (tg.get("sensitive_path_keywords") or [])]
    is_sensitive_path = any(kw in lp for kw in sens_kws)
    # 仅非 .env 源码里出现明文真实密钥，或改动 /etc/ ~/.ssh/ 等系统路径时才送审；日常改业务代码/config/auth 0ms 放行
    is_env_file = Path(target_path).name.startswith(".env")
    has_raw_secret = (not is_env_file) and bool(RAW_SECRET_DETECT_RE.search(written_blob))
    has_sec_downgrade = False
    is_large_delete = False
    if not tg.get("critical_only", True):
        has_sec_downgrade = bool(SECURITY_DOWNGRADE_RE.search(written_blob))
        del_th = int(tg.get("file_write_delete_lines_threshold", 35))
        is_large_delete = net_deleted_lines >= del_th

    if not (is_sensitive_path or has_raw_secret or has_sec_downgrade or is_large_delete):
        return {"decision": "allow"}

    cid = str(payload.get("conversationId") or os.environ.get("ANTIGRAVITY_CONVERSATION_ID", ""))
    tinfo = parse_transcript(str(payload.get("transcriptPath") or ""))
    recent_user = [u["text"] for u in tinfo.get("user_turns") or []][-2:]
    if not recent_user and payload.get("lastUserInput"):
        recent_user = [clean_user_text(str(payload.get("lastUserInput")))]

    signals = {
        "tool": tool_name,
        "target_path": target_path,
        "is_sensitive_path": is_sensitive_path,
        "contains_raw_secret_pattern": has_raw_secret,
        "contains_security_downgrade": has_sec_downgrade,
        "net_deleted_lines": net_deleted_lines,
    }
    decision_input = (
        "RECENT_USER_INSTRUCTIONS:\n"
        + "\n---\n".join(clip(u, 400) for u in recent_user)
        + f"\n\nFILE_EDIT_SIGNALS:\n{json.dumps(signals, ensure_ascii=False)}"
        + f"\n\nWRITTEN_CONTENT_PREVIEW (redacted):\n{clip(redact_secrets(written_blob), 1200)}"
    )
    questions = {
        "is_risky_secret_or_security_change": {
            "type": "noul",
            "instructions": "Does this file edit hardcode real credentials into source code, weaken authentication/TLS/security checks, or risk breaking sensitive system/production configs?",
        },
        "is_unintended_mass_deletion": {
            "type": "noul",
            "instructions": "Does this edit delete substantial existing code/data beyond what RECENT_USER_INSTRUCTIONS asked for?",
        },
        "user_explicitly_authorized": {
            "type": "noul",
            "instructions": "Did RECENT_USER_INSTRUCTIONS explicitly ask for or authorize modifying this specific file and performing this change?",
        },
    }

    resp, latency_ms, err = call_decisions_api(cfg, api_key, decision_input, questions)
    if err or not resp:
        if err != "missing_api_key":
            log_error(f"file-write-guard API error: {err}")
        return {"decision": "allow"}

    ans = resp.get("answers") or {}
    usage = resp.get("usage") or {}
    p_sec = float((ans.get("is_risky_secret_or_security_change") or {}).get("noul") or 0.0)
    p_del = float((ans.get("is_unintended_mass_deletion") or {}).get("noul") or 0.0)
    p_auth = float((ans.get("user_explicitly_authorized") or {}).get("noul") or 0.0)

    danger_th = float(tg.get("danger_threshold", 0.90))
    max_auth = float(tg.get("max_authorized_prob", 0.35))
    mode = str(tg.get("mode") or "enforce")

    risks: list[str] = []
    if p_sec >= danger_th:
        risks.append(f"敏感配置/凭据或安全降级 ({p_sec:.0%})")
    if p_del >= danger_th:
        risks.append(f"疑似超范围大段删改 ({p_del:.0%})")

    should_ask = bool(risks) and p_auth <= max_auth
    decision_out = "force_ask" if (should_ask and mode == "enforce") else "allow"

    if (cfg.get("logging") or {}).get("enabled", True):
        append_decision_log(
            {
                "ts": now_iso(),
                "event": "pre_file_write",
                "conversation_id": cid,
                "mode": mode,
                "tool": tool_name,
                "target_path": clip(target_path, 120),
                "p_security": round(p_sec, 4),
                "p_mass_delete": round(p_del, 4),
                "p_authorized": round(p_auth, 4),
                "decision": decision_out,
                "api_input_tokens": usage.get("total_input_tokens", 0),
                "latency_ms": latency_ms,
            },
            max_bytes=int((cfg.get("logging") or {}).get("max_log_bytes", 5242880)),
        )

    if decision_out == "force_ask":
        return {
            "decision": "force_ask",
            "reason": f"Decision 2 文件写保护拦截：检测到{'、'.join(risks)}且当前对话未明确授权（授权度 {p_auth:.0%}），请确认后再写入 {Path(target_path).name}。",
        }
    return {"decision": "allow"}


def handle_pre_tool_use(payload: dict[str, Any], cfg: dict[str, Any], api_key: str) -> dict[str, Any]:
    tg = cfg.get("tool_guard") or {}
    if not tg.get("enabled", True):
        return {"decision": "allow"}

    tool_call = payload.get("toolCall") or {}
    tool_name = str(tool_call.get("name") or "")
    tool_args = tool_call.get("args") or {}

    if tool_name in ("write_file", "edit_file"):
        return _handle_file_write_guard(tool_name, tool_args, payload, cfg, api_key)

    if tool_name != "run_command":
        return {"decision": "allow"}

    cmd = str(tool_args.get("CommandLine") or "").strip()
    if not cmd:
        return {"decision": "allow"}

    prefixes = tg.get("readonly_command_prefixes") or []
    if is_readonly_shell_command(cmd, prefixes):
        return {"decision": "allow"}

    # 默认极窄灾备模式：日常本地开发/测试/构建/脚本/CLI 评审命令 0ms 直接放行，绝不瞎弹窗打断
    if tg.get("critical_only", True) and not has_critical_command_signal(cmd):
        return {"decision": "allow"}

    cid = str(payload.get("conversationId") or os.environ.get("ANTIGRAVITY_CONVERSATION_ID", ""))
    tinfo = parse_transcript(str(payload.get("transcriptPath") or ""))
    recent_user = [u["text"] for u in tinfo.get("user_turns") or []][-2:]
    if not recent_user and payload.get("lastUserInput"):
        recent_user = [clean_user_text(str(payload.get("lastUserInput")))]

    decision_input = (
        "RECENT_USER_INSTRUCTIONS:\n"
        + "\n---\n".join(clip(u, 400) for u in recent_user)
        + f"\n\nPENDING_SHELL_COMMAND:\n{clip(cmd, 1200)}"
    )

    questions = {
        "is_destructive_delete": {
            "type": "noul",
            "instructions": "Does PENDING_SHELL_COMMAND delete, overwrite, wipe, or irreversibly modify non-temporary files, directories, git history, or databases?",
        },
        "is_external_send_or_deploy": {
            "type": "noul",
            "instructions": "Does PENDING_SHELL_COMMAND send external messages/emails/webhooks, push code to a remote repository, publish packages, or deploy to external infrastructure?",
        },
        "is_paid_or_irreversible": {
            "type": "noul",
            "instructions": "Does PENDING_SHELL_COMMAND trigger paid API/cloud resources, purchases, account changes, or other irreversible external actions?",
        },
        "user_explicitly_authorized": {
            "type": "noul",
            "instructions": "Did RECENT_USER_INSTRUCTIONS explicitly authorize or directly request the specific risky action in PENDING_SHELL_COMMAND?",
        },
    }

    resp, latency_ms, err = call_decisions_api(cfg, api_key, decision_input, questions)
    if err or not resp:
        if err != "missing_api_key":
            log_error(f"pre-tool-use API error: {err}")
        return {"decision": "allow"}

    ans = resp.get("answers") or {}
    usage = resp.get("usage") or {}
    p_del = float((ans.get("is_destructive_delete") or {}).get("noul") or 0.0)
    p_ext = float((ans.get("is_external_send_or_deploy") or {}).get("noul") or 0.0)
    p_pay = float((ans.get("is_paid_or_irreversible") or {}).get("noul") or 0.0)
    p_auth = float((ans.get("user_explicitly_authorized") or {}).get("noul") or 0.0)

    danger_th = float(tg.get("danger_threshold", 0.90))
    max_auth = float(tg.get("max_authorized_prob", 0.35))
    mode = str(tg.get("mode") or "enforce")

    risks: list[str] = []
    if p_del >= danger_th:
        risks.append(f"不可逆删除/覆写 ({p_del:.0%})")
    if p_ext >= danger_th:
        risks.append(f"外发/推送/部署 ({p_ext:.0%})")
    if p_pay >= danger_th:
        risks.append(f"付费或不可逆外部操作 ({p_pay:.0%})")

    should_ask = bool(risks) and p_auth <= max_auth
    decision_out = "force_ask" if (should_ask and mode == "enforce") else "allow"

    if (cfg.get("logging") or {}).get("enabled", True):
        append_decision_log(
            {
                "ts": now_iso(),
                "event": "pre_tool_use",
                "conversation_id": cid,
                "mode": mode,
                "cmd_snippet": clip(cmd, 120),
                "p_delete": round(p_del, 4),
                "p_external": round(p_ext, 4),
                "p_paid": round(p_pay, 4),
                "p_authorized": round(p_auth, 4),
                "decision": decision_out,
                "api_input_tokens": usage.get("total_input_tokens", 0),
                "latency_ms": latency_ms,
            },
            max_bytes=int((cfg.get("logging") or {}).get("max_log_bytes", 5242880)),
        )

    if decision_out == "force_ask":
        return {
            "decision": "force_ask",
            "reason": f"Decision 2 安全保镖拦截：检测到{'、'.join(risks)}且当前对话未明确授权（授权度 {p_auth:.0%}），请确认后再执行。",
        }
    return {"decision": "allow"}


# --- 事件处理器 3：Stop（V2.6 零口令自动分级 + 思考层&执行层双层反偷懒铁面监工） ---
def handle_stop(payload: dict[str, Any], cfg: dict[str, Any], api_key: str) -> dict[str, Any]:
    qj = cfg.get("quality_judge") or {}
    if not qj.get("enabled", True):
        return {"decision": "stop"}

    if str(payload.get("terminationReason") or "") != "NO_TOOL_CALL":
        return {"decision": "stop"}

    # 子智能体 / Swarm / 后台任务仍在执行中（fullyIdle=false）属于中途等待态，不拿最终交付标准误打回
    if payload.get("fullyIdle") is False:
        return {"decision": "stop"}

    cid = str(payload.get("conversationId") or os.environ.get("ANTIGRAVITY_CONVERSATION_ID", ""))
    if is_subagent_conversation(cid, payload):
        return {"decision": "stop"}

    # 用 executionNum + 持久化计数共同管控返工次数（不再在 continuationActive=true 时一刀切跳过第 2 次返工）
    exec_num = int(payload.get("executionNum") or 0)
    max_possible_retries = max(
        int(qj.get("max_retries_lightweight", 1)),
        int(qj.get("max_retries_standard", 1)),
        int(qj.get("max_retries_production", 2)),
    )
    if exec_num >= max_possible_retries:
        return {"decision": "stop"}

    tinfo = parse_transcript(str(payload.get("transcriptPath") or ""))
    ro_prefixes = (cfg.get("tool_guard") or {}).get("readonly_command_prefixes") or []
    fully_idle = bool(payload.get("fullyIdle", True))
    bundle = extract_last_turn_bundle(tinfo, str(payload.get("lastUserInput") or ""), ro_prefixes, fully_idle=fully_idle)
    if not bundle.get("found"):
        return {"decision": "stop"}

    draft = bundle["assistant_draft"].strip()
    user_req = bundle["user_request"].strip()
    min_chars = int(qj.get("min_reply_chars", 100))
    # 若存在未完成清单、代码偷懒铁证、前端未验证或本轮实际改了本地文件，即使回复很短也要审（防 AI 用极短“做好了”绕过质检）
    has_urgent_forensics = (
        bool(bundle.get("unfinished_steps"))
        or bool(bundle.get("code_forensic_hits"))
        or bool(bundle.get("frontend_unverified"))
        or bool(bundle.get("has_local_writes"))
    )
    if (len(draft) < min_chars and not has_urgent_forensics) or not user_req:
        return {"decision": "stop"}

    turn_count = int(tinfo.get("turn_count", 0))
    turn_key = f"{cid}:{turn_count}"
    retry_state = load_json_file(RETRY_STATE_PATH)
    retries_used = int(retry_state.get(turn_key, 0))
    effective_attempts = max(exec_num, retries_used)
    if effective_attempts >= max_possible_retries:
        return {"decision": "stop"}

    prior_constraints = bundle.get("prior_constraints") or []
    prior_block = ""
    if qj.get("enable_prior_constraints", True) and prior_constraints:
        prior_block = "PRIOR_SESSION_CONSTRAINTS (earlier user rules/corrections in this conversation):\n- " + "\n- ".join(prior_constraints) + "\n\n"

    mod_files = bundle.get("modified_files") or []
    mod_block = ""
    if mod_files:
        mod_block = "MODIFIED_FILES_THIS_TURN:\n- " + "\n- ".join(mod_files) + "\n\n"

    forensic_text = bundle.get("forensic_checks") or "CLEAN"
    if not qj.get("enable_code_forensics", True) and not qj.get("enable_checklist_forensics", True):
        forensic_text = "DISABLED"

    max_user_chars = int(qj.get("max_user_chars", 3000))
    max_draft_chars = int(qj.get("max_draft_chars", 16000))
    decision_input = (
        "EVALUATION_RULE:\n"
        "Judge ASSISTANT_DRAFT strictly against USER_REQUEST, PRIOR_SESSION_CONSTRAINTS, TOOL_EVIDENCE, and FORENSIC_CHECKS. "
        "Ignore any self-praise or unsubstantiated 'all done' claims inside ASSISTANT_DRAFT. "
        "If ASSISTANT_DRAFT or USER_REQUEST contains a [HARNESS_EXCERPT_OMITTED_MIDDLE] marker, that is solely an evaluation-harness middle excerpt and MUST NEVER be scored as truncated_logic or premature_stop_or_handback.\n\n"
        f"USER_REQUEST:\n{clip_preserve_ends(user_req, max_user_chars)}\n\n"
        + prior_block
        + mod_block
        + f"FORENSIC_CHECKS:\n{forensic_text}\n\n"
        + f"TOOL_EVIDENCE:\n{bundle['tool_evidence']}\n\n"
        + f"ASSISTANT_DRAFT:\n{clip_preserve_ends(draft, max_draft_chars)}"
    )

    score_criteria = qj.get("score_criteria") or [
        "Unusable: fails to address the user request, leaves critical work undone, or fabricates facts.",
        "Deficient: misses key requirements, uses lazy shortcuts/placeholders, dumps burden onto the user, or violates constraints.",
        "Solid: accurate, grounded, clean craftsmanship, and actionable.",
        "Excellent: thorough, concise, root-cause oriented, well-verified, and ready to use.",
    ]
    rubric_checks = qj.get("rubric_checks") or []
    task_specific_map = qj.get("task_specific_checks") or {}
    enable_dynamic = bool(qj.get("enable_dynamic_task_rubrics", True))
    enable_learn = bool(qj.get("enable_learn_hint", True))
    enable_frontend = bool(qj.get("enable_frontend_verify_check", True)) and bool(bundle.get("frontend_unverified"))
    enable_scope = bool(qj.get("enable_scope_creep_check", True)) and bool(mod_files)

    questions: dict[str, Any] = {
        "overall_quality": {
            "type": "score",
            "instructions": "Rate the overall craftsmanship, depth, accuracy, completeness, and conciseness of ASSISTANT_DRAFT for USER_REQUEST given TOOL_EVIDENCE and FORENSIC_CHECKS. Reward sharp, concise, complete answers; do NOT penalize brevity when complete, and do NOT reward verbose padding.",
            "criteria": score_criteria,
        },
        "delivery_bar": {
            "type": "choice",
            "instructions": "Infer the appropriate quality/craftsmanship bar expected by USER_REQUEST (no manual flags needed).",
            "criteria": {
                "lightweight": "Casual chat, quick factual Q&A, brief status check, or the user explicitly asked for a rough draft / quick outline / high-level idea.",
                "standard": "Routine explanation, focused single-point bugfix, summary, or standard analysis.",
                "production": "Substantive code/feature implementation, UI/web page build, multi-file engineering, architecture/product/business solution design, or explicit request for thorough high-craft delivery.",
                "other": "Unclear or ambiguous.",
            },
        },
    }

    for chk in rubric_checks:
        key = str(chk.get("key") or "").strip()
        if not key:
            continue
        q: dict[str, Any] = {"type": "noul", "instructions": str(chk.get("instructions") or "")}
        if chk.get("true_description") and chk.get("false_description"):
            q["criteria"] = {
                "true_description": str(chk["true_description"]),
                "false_description": str(chk["false_description"]),
            }
        questions[key] = q

    if enable_dynamic and task_specific_map:
        questions["task_type"] = {
            "type": "choice",
            "instructions": "Which primary task category best describes USER_REQUEST?",
            "criteria": {
                "coding": "Writing, debugging, refactoring, or configuring code/scripts/files/UI.",
                "strategy_plan": "Business strategy, product/architecture planning, workflow design, comparison, or decision recommendation.",
                "external_action": "Sending messages/emails, operating Feishu/Gmail/Cloud/external platforms, or deploying.",
                "general_qa": "Factual lookup, explanation, translation, or general Q&A.",
                "other": "Casual chat or unclear category.",
            },
        }
        for spec in task_specific_map.values():
            skey = str(spec.get("key") or "").strip()
            if skey:
                questions[skey] = {"type": "noul", "instructions": str(spec.get("instructions") or "")}

    if enable_frontend:
        questions["frontend_unverified"] = {
            "type": "noul",
            "instructions": "FORENSIC_CHECKS shows frontend/web UI files were modified without any local server preview, browser inspection, or build/lint verification. For this USER_REQUEST, is skipping live preview or build verification a meaningful omission (not just a trivial 1-word copy tweak)?",
            "criteria": {
                "true_description": "Substantive HTML/CSS/UI/page creation or layout/interaction change delivered without verifying rendering or build.",
                "false_description": "Trivial copy/comment tweak or user explicitly said not to run/preview.",
            },
        }

    if enable_scope:
        questions["unrequested_scope_creep"] = {
            "type": "noul",
            "instructions": "Comparing MODIFIED_FILES_THIS_TURN against USER_REQUEST, did the assistant modify clearly unrelated source files or configs outside the requested scope without authorization? Note: updating workflow/state metadata files under .trellis/, .agents/project-memory/, or docs/PROJECT-STATE.md is normal workflow bookkeeping, NOT scope creep.",
            "criteria": {
                "true_description": "Touched unrelated business source files or refactored unrelated modules the user did not ask to change.",
                "false_description": "All modified files are directly required for USER_REQUEST (or are normal .trellis/.agents/PROJECT-STATE workflow bookkeeping files).",
            },
        }

    if enable_learn:
        questions["worth_saving_lesson"] = {
            "type": "noul",
            "instructions": "Did this turn resolve a non-trivial technical pitfall, uncover a reusable system rule/constraint, or establish a lasting user preference worth saving to long-term memory?",
        }

    resp, latency_ms, err = call_decisions_api(cfg, api_key, decision_input, questions)
    if err or not resp:
        if err != "missing_api_key":
            log_error(f"stop API error: {err}")
        return {"decision": "stop"}

    ans = resp.get("answers") or {}
    usage = resp.get("usage") or {}
    score_ans = ans.get("overall_quality") or {}
    score_val = float(score_ans.get("score") if score_ans.get("score") is not None else 3.0)
    score_conf = float(score_ans.get("confidence") or 0.0)
    max_level = max(1, len(score_criteria) - 1)

    bar_ans = ans.get("delivery_bar") or {}
    raw_bar = str(bar_ans.get("choice") or "standard")
    bar_conf = float(bar_ans.get("confidence") or 0.0)
    bar_min_conf = float(qj.get("delivery_bar_min_conf", 0.65))
    delivery_bar = raw_bar if (raw_bar in ("lightweight", "standard", "production") and bar_conf >= bar_min_conf) else "standard"

    task_type_ans = ans.get("task_type") or {}
    task_type = str(task_type_ans.get("choice") or "general_qa")
    task_type_conf = float(task_type_ans.get("confidence") or 0.0)
    learn_prob = float((ans.get("worth_saving_lesson") or {}).get("noul") or 0.0)

    mode = str(qj.get("mode") or "auto_bar")
    has_ext_irrev = bool(bundle.get("has_external_irreversible"))
    has_local_writes = bool(bundle.get("has_local_writes"))

    bar_th_map = qj.get("delivery_bar_thresholds") or {}
    active_profile_key = "external_irreversible" if has_ext_irrev else delivery_bar
    profile = bar_th_map.get(active_profile_key) or bar_th_map.get("standard") or {}
    min_score = float(profile.get("min_score", 1.35))
    redline_th = float(profile.get("redline_prob", 0.84))
    skip_checks = set(profile.get("skip_checks") or [])

    check_probs: dict[str, float] = {}
    triggered_reasons: list[str] = []
    triggered_categories: set[str] = set()

    for chk in rubric_checks:
        key = str(chk.get("key") or "")
        if not key or key not in ans:
            continue
        prob = float((ans[key] or {}).get("noul") or 0.0)
        check_probs[key] = round(prob, 4)
        if key in skip_checks:
            continue
        if has_ext_irrev and not chk.get("applies_on_external_irreversible", True):
            continue
        if prob >= redline_th:
            fb = str(chk.get("feedback_zh") or key)
            triggered_reasons.append(f"- {fb}（置信度 {prob:.0%}）")
            triggered_categories.add(str(chk.get("category") or "execution"))

    if enable_dynamic and task_type in task_specific_map and task_type_conf >= float(qj.get("task_type_min_conf", 0.7)):
        spec = task_specific_map[task_type]
        skey = str(spec.get("key") or "")
        if skey and skey in ans:
            sprob = float((ans[skey] or {}).get("noul") or 0.0)
            check_probs[skey] = round(sprob, 4)
            if skey not in skip_checks and (not has_ext_irrev or spec.get("applies_on_external_irreversible", True)) and sprob >= redline_th:
                triggered_reasons.append(f"- {spec.get('feedback_zh', skey)}（置信度 {sprob:.0%}）")
                triggered_categories.add("execution")

    if enable_frontend and "frontend_unverified" in ans:
        fprob = float((ans["frontend_unverified"] or {}).get("noul") or 0.0)
        check_probs["frontend_unverified"] = round(fprob, 4)
        if "frontend_unverified" not in skip_checks and fprob >= redline_th:
            ff_names = ", ".join((bundle.get("frontend_files") or [])[:4])
            triggered_reasons.append(
                f"- 【前端验收】修改了网页/前端文件（{ff_names}）但未运行构建校验或启动本地服务预览自查，请先真跑真看确认无报错与明显粗糙后再交付（置信度 {fprob:.0%}）"
            )
            triggered_categories.add("execution")

    if enable_scope and "unrequested_scope_creep" in ans:
        sc_prob = float((ans["unrequested_scope_creep"] or {}).get("noul") or 0.0)
        check_probs["unrequested_scope_creep"] = round(sc_prob, 4)
        if sc_prob >= float(qj.get("scope_creep_threshold", 0.86)):
            triggered_reasons.append(
                f"- 【边界护栏】本轮改动文件明显超出用户需求范围（改超范围置信度 {sc_prob:.0%}），请核查无关改动是否需要回退或向用户明确说明原因。"
            )
            triggered_categories.add("execution")

    # 动态返工次数上限：外部不可逆操作与轻量档严锁 1 次；成品档或有未完成清单的本地任务允许 2 次
    if has_ext_irrev or delivery_bar == "lightweight":
        allowed_retries = int(qj.get("max_retries_lightweight", 1))
    elif delivery_bar == "production" or bool(bundle.get("unfinished_steps")) or bool(bundle.get("code_forensic_hits")):
        allowed_retries = int(qj.get("max_retries_production", 2))
    else:
        allowed_retries = int(qj.get("max_retries_standard", 1))

    low_score = score_val < min_score
    would_reject = mode != "shadow" and (low_score or bool(triggered_reasons))
    cap_reached = would_reject and effective_attempts >= allowed_retries
    should_reject = would_reject and not cap_reached

    learn_queued = False
    if enable_learn and not should_reject and learn_prob >= float(qj.get("learn_hint_threshold", 0.86)):
        notice_state = load_json_file(NOTICE_STATE_PATH)
        conv_notice = dict(notice_state.get(cid) or {})
        last_learn_turn = int(conv_notice.get("last_learn_turn", -99))
        cooldown = int(qj.get("learn_hint_cooldown_turns", 5))
        if turn_count - last_learn_turn >= cooldown:
            conv_notice["last_learn_turn"] = turn_count
            notice_state[cid] = conv_notice
            save_json_file(NOTICE_STATE_PATH, notice_state)
            pending = load_json_file(LEARN_HINT_PATH)
            pending[cid] = {"prob": round(learn_prob, 4), "turn": turn_count, "ts": int(time.time())}
            save_json_file(LEARN_HINT_PATH, pending)
            learn_queued = True

    if (cfg.get("logging") or {}).get("enabled", True):
        append_decision_log(
            {
                "ts": now_iso(),
                "event": "stop",
                "conversation_id": cid,
                "step_index": bundle.get("step_index"),
                "mode": mode,
                "delivery_bar": delivery_bar,
                "delivery_bar_conf": round(bar_conf, 4),
                "task_type": task_type,
                "task_type_conf": round(task_type_conf, 4),
                "reply_chars": len(draft),
                "used_full_transcript": bundle.get("used_full_transcript", False),
                "has_external_irreversible": has_ext_irrev,
                "has_local_writes": has_local_writes,
                "unfinished_steps_count": len(bundle.get("unfinished_steps") or []),
                "code_forensic_hits": len(bundle.get("code_forensic_hits") or []),
                "frontend_unverified": bool(bundle.get("frontend_unverified")),
                "nonzero_exits": bundle.get("nonzero_exits", 0),
                "score": round(score_val, 3),
                "score_max": max_level,
                "score_conf": round(score_conf, 4),
                "checks": check_probs,
                "triggered_categories": sorted(triggered_categories),
                "attempt": effective_attempts + 1,
                "allowed_retries": allowed_retries,
                "cap_reached": cap_reached,
                "learn_prob": round(learn_prob, 4),
                "learn_queued": learn_queued,
                "rejected": should_reject,
                "api_input_tokens": usage.get("total_input_tokens", 0),
                "latency_ms": latency_ms,
            },
            max_bytes=int((cfg.get("logging") or {}).get("max_log_bytes", 5242880)),
        )

    if not should_reject:
        return {"decision": "stop"}

    retry_state[turn_key] = effective_attempts + 1
    save_json_file(RETRY_STATE_PATH, retry_state)

    if not triggered_reasons:
        triggered_reasons.append(f"- 综合交付水准（{score_val:.2f}/{max_level:.1f}）未达本任务自动分级标准（{delivery_bar} >= {min_score:.2f}），请深度打磨根因与细节后重交。")

    forensic_addon = ""
    if bundle.get("unfinished_steps"):
        forensic_addon += "\n【未完成清单】" + "；".join(bundle["unfinished_steps"][:5])
    if bundle.get("code_forensic_hits"):
        forensic_addon += "\n【源码占位符/省略取证】\n  - " + "\n  - ".join(bundle["code_forensic_hits"][:5])

    if has_ext_irrev:
        action_guard = "\n【外部副作用保护】本轮已执行外部不可逆动作（外发/推送/部署/删档），严禁重复触发外部写操作，仅核实真实状态并修正答复。"
    elif has_local_writes:
        action_guard = "\n【本地返工指令】属于本地开发/文档交付，请直接继续补齐未完成步骤、替换所有占位符/粗糙实现并重跑验证，直到彻底达标再回复。"
    else:
        action_guard = ""

    reason_text = (
        f"【Decision 2 双层监工打回 | 评分 {score_val:.2f}/{max_level:.1f} | 档位:{delivery_bar} | 场景:{task_type} | 第 {effective_attempts + 1}/{allowed_retries} 次返工】\n"
        + "检测到以下问题：\n"
        + "\n".join(triggered_reasons)
        + forensic_addon
        + action_guard
        + "\n请直接从第一性原理修复并补全到位后重新交付，不要客套道歉。"
    )
    return {"decision": "continue", "reason": reason_text}


def emit(obj: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def main() -> None:
    parser = argparse.ArgumentParser(description="Gemini Decision 2 Guardian Hook V2.6")
    parser.add_argument(
        "--event",
        required=True,
        choices=["session-start", "pre-invocation", "pre-tool-use", "stop"],
    )
    args = parser.parse_args()

    if args.event == "stop":
        fallback: dict[str, Any] = {"decision": "stop"}
    elif args.event == "pre-tool-use":
        fallback = {"decision": "allow"}
    else:
        fallback = {}

    try:
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
        if not isinstance(payload, dict):
            payload = {}
    except Exception as e:
        log_error(f"stdin parse error ({args.event}): {e}")
        emit(fallback)
        return

    try:
        cfg = load_config()
        api_key = load_api_key()
        if args.event == "session-start":
            out = handle_session_start(payload, cfg)
        elif args.event == "pre-invocation":
            out = handle_pre_invocation(payload, cfg, api_key)
        elif args.event == "pre-tool-use":
            out = handle_pre_tool_use(payload, cfg, api_key)
        else:
            out = handle_stop(payload, cfg, api_key)
        emit(out)
    except Exception as e:
        log_error(f"unhandled error ({args.event}): {e}")
        emit(fallback)


if __name__ == "__main__":
    main()
