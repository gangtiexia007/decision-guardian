#!/usr/bin/env python3
"""
Antigravity 按项目递增编号（01 / 02 / 03...）+ 中文目标标题管理工具。

子命令模式：
  1. --next-number [--project-id PID]
     计算并输出该项目下一个递增编号（如 01, 02, 12）。
  2. --current --title "<简洁中文目标>" [--skip-if-numbered]
     为当前会话（$ANTIGRAVITY_CONVERSATION_ID）自动分配所属项目的下一个编号，写入 "<NN> <中文标题>"。
     若当前会话已有 "<NN> ..." 编号，则保留原编号，绝不打乱顺序。
  3. --sync-all [--dry-run | --apply]
     按 projectId 分组、按 createTime 从早到晚排序，为所有未归档会话一次性补齐按项目独立的 01/02/03 递增编号，
     并将英文标题自动转为中文。--apply 执行前会自动备份所有原标题到 logs/.title_backup_*.json。
"""

from __future__ import annotations

import argparse
from collections import defaultdict
import json
import os
from pathlib import Path
import re
import sys
import time
import urllib.parse
import urllib.request
from typing import Any

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
LOGS_DIR = PLUGIN_ROOT / "logs"
SEQ_STATE_PATH = LOGS_DIR / ".project_seq.json"

CJK_RE = re.compile(r"[\u4e00-\u9fff]")
NUM_PREFIX_RE = re.compile(r"^\s*(\d{2,4})[\s\-._:：]+(.*)$")
URL_RE = re.compile(r"https?://[^\s<>\"')]+")
MD_RE = re.compile(r"[`*_~#>\[\]()]")
PREFIX_FILLER_RE = re.compile(
    r"^(?:/[a-zA-Z0-9_-]+\s+|请你?|麻烦你?|帮我|你帮我|请帮我|能不能|可以|我想|我要|查一下|看一下|检查一下|问一下|请问|讨论一个话题)[，,、：:\s]*"
)

KEEP_TERMS = sorted(
    [
        "Antigravity", "Supergravity", "NotebookLM", "Decision 2", "Gemini",
        "ChatGPT", "OpenAI", "OpenBot", "GalaxyERP", "Claude", "Codex", "GitHub",
        "Docker", "Python", "TypeScript", "JavaScript", "React", "Next.js",
        "SQLite", "Trellis", "Feishu", "Lark", "Colab", "Gmail", "Skill", "Skills",
        "Plugin", "Hook", "Hooks", "MCP", "API", "CLI", "SSH", "DNS", "VPN",
        "Wi-Fi", "WiFi", "POD", "ERP", "KPI", "SOP", "PDF", "SVG", "AI", "XGO",
        "Bambu", "P3C", "AMS", "3MF", "HR", "OAuth", "JWT", "Redis", "FastAPI",
    ],
    key=len,
    reverse=True,
)


_LOCAL_LS_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def call_ls(method: str, payload: dict[str, Any], timeout: float = 5.0) -> dict[str, Any]:
    addr = os.environ.get("ANTIGRAVITY_LS_ADDRESS", "").strip()
    csrf = os.environ.get("ANTIGRAVITY_CSRF_TOKEN", "").strip()
    if not addr or not csrf:
        raise RuntimeError("Missing ANTIGRAVITY_LS_ADDRESS or ANTIGRAVITY_CSRF_TOKEN in environment")
    req = urllib.request.Request(
        f"http://{addr}/product.v1.ConversationService/{method}",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Connect-Protocol-Version": "1",
            "x-antigravity-csrf-token": csrf,
        },
        method="POST",
    )
    with _LOCAL_LS_OPENER.open(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def list_all_conversations(project_id: str | None = None, include_archived: bool = False) -> list[dict[str, Any]]:
    all_convs: list[dict[str, Any]] = []
    token = ""
    for _ in range(20):
        payload: dict[str, Any] = {"pageSize": 100, "includeArchived": include_archived}
        if project_id is not None:
            payload["projectId"] = project_id
        if token:
            payload["pageToken"] = token
        res = call_ls("ListConversations", payload)
        convs = res.get("conversations") or []
        all_convs.extend(convs)
        token = str(res.get("nextPageToken") or "")
        if not token:
            break
    return all_convs


def load_seq_state() -> dict[str, int]:
    try:
        if SEQ_STATE_PATH.exists():
            data = json.loads(SEQ_STATE_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return {str(k): int(v) for k, v in data.items() if isinstance(v, int)}
    except Exception:
        pass
    return {}


def save_seq_state(state: dict[str, int]) -> None:
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    tmp = SEQ_STATE_PATH.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(SEQ_STATE_PATH)


def extract_number_and_body(title: str) -> tuple[int | None, str]:
    t = (title or "").strip()
    m = NUM_PREFIX_RE.match(t)
    if not m:
        return None, t
    num_str, body = m.group(1), m.group(2).strip()
    # 排除类似 "2026 ..." 年份或 "3D ..." 误匹配（只认 01..999 范围且非四位年份）
    num = int(num_str)
    if num <= 0 or num >= 1000:
        return None, t
    if not body:
        return None, t
    return num, body


def fmt_num(n: int) -> str:
    return f"{n:02d}"


def translate_en_to_zh(en_text: str) -> str | None:
    text = (en_text or "").strip()
    if not text:
        return None
    placeholders: dict[str, str] = {}
    masked = text
    for idx, term in enumerate(KEEP_TERMS):
        pat = re.compile(rf"(?<![A-Za-z0-9]){re.escape(term)}(?![A-Za-z0-9])", re.IGNORECASE)
        if pat.search(masked):
            tok = f"ZXTERM{idx}XZ"
            placeholders[tok] = term
            masked = pat.sub(tok, masked)
    try:
        url = "https://translate.googleapis.com/translate_a/single?" + urllib.parse.urlencode(
            {"client": "gtx", "sl": "en", "tl": "zh-CN", "dt": "t", "q": masked}
        )
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        translated = "".join(seg[0] for seg in data[0] if seg and seg[0]).strip()
    except Exception:
        return None

    for tok, term in placeholders.items():
        translated = re.sub(re.escape(tok), term, translated, flags=re.IGNORECASE)
    translated = re.sub(r"\s+", " ", translated).strip(" .。，,：:;；!！?？")
    if not translated or not CJK_RE.search(translated):
        return None
    if len(translated) > 26:
        translated = translated[:26].rstrip(" ，,、-—")
    return translated


def fallback_zh_from_summary(summary: str) -> str | None:
    if not summary or not CJK_RE.search(summary):
        return None
    text = URL_RE.sub("", summary)
    text = MD_RE.sub(" ", text)
    text = re.sub(r"\s+", " ", text).strip()
    first = re.split(r"[。！？!?；;\n]", text)[0].strip()
    first = PREFIX_FILLER_RE.sub("", first).strip(" ，,：:")
    if not first or not CJK_RE.search(first):
        return None
    if len(first) > 18:
        first = first[:18].rstrip(" ，,、的了呢吗")
    return first or None


def ensure_zh_body(body: str, summary: str) -> str:
    b = (body or "").strip()
    if b and CJK_RE.search(b):
        return b
    zh = translate_en_to_zh(b) or fallback_zh_from_summary(summary)
    return zh or b or "未命名中文会话"


def compute_project_max_num(project_id: str, convs: list[dict[str, Any]], seq_state: dict[str, int]) -> int:
    max_num = seq_state.get(project_id, 0)
    for c in convs:
        title = ((c.get("annotations") or {}).get("title") or "").strip()
        num, _ = extract_number_and_body(title)
        if num is not None and num > max_num:
            max_num = num
    return max_num


def cmd_next_number(project_id: str) -> None:
    pid = project_id or os.environ.get("ANTIGRAVITY_PROJECT_ID", "").strip()
    convs = list_all_conversations(project_id=pid if pid else None, include_archived=False)
    if not pid:
        convs = [c for c in convs if not (c.get("metadata") or {}).get("projectId")]
    key = pid or "__no_project__"
    seq_state = load_seq_state()
    nxt = compute_project_max_num(key, convs, seq_state) + 1
    print(fmt_num(nxt))


def cmd_current(raw_title: str, skip_if_numbered: bool) -> None:
    cid = os.environ.get("ANTIGRAVITY_CONVERSATION_ID", "").strip()
    if not cid:
        raise RuntimeError("Missing ANTIGRAVITY_CONVERSATION_ID")
    res = call_ls("GetConversation", {"conversationId": cid})
    conv = res.get("conversation", res)
    meta = conv.get("metadata") or {}
    if meta.get("parentConversationId"):
        print(json.dumps({"skipped": "subagent"}, ensure_ascii=False))
        return

    cur_title = ((conv.get("annotations") or {}).get("title") or "").strip()
    cur_num, cur_body = extract_number_and_body(cur_title)
    if skip_if_numbered and cur_num is not None and CJK_RE.search(cur_body):
        print(json.dumps({"skipped": "already_numbered", "title": cur_title}, ensure_ascii=False))
        return

    # 剥离调用方可能误带的编号
    _, clean_body = extract_number_and_body(raw_title)
    clean_body = clean_body.strip()
    if not clean_body:
        summary = ((conv.get("state") or {}).get("summary") or "").strip()
        clean_body = ensure_zh_body(cur_body, summary)
    if len(clean_body) > 22:
        clean_body = clean_body[:22].rstrip(" ，,、-—")

    pid = str(meta.get("projectId") or os.environ.get("ANTIGRAVITY_PROJECT_ID", "")).strip()
    key = pid or "__no_project__"
    seq_state = load_seq_state()

    if cur_num is not None:
        assigned = cur_num
    else:
        convs = list_all_conversations(project_id=pid if pid else None, include_archived=False)
        if not pid:
            convs = [c for c in convs if not (c.get("metadata") or {}).get("projectId")]
        assigned = compute_project_max_num(key, convs, seq_state) + 1

    final_title = f"{fmt_num(assigned)} {clean_body}"
    call_ls("UpdateConversation", {"conversationId": cid, "annotations": {"title": final_title}})
    if assigned > seq_state.get(key, 0):
        seq_state[key] = assigned
        save_seq_state(seq_state)
    print(json.dumps({"conversationId": cid, "projectId": pid, "number": fmt_num(assigned), "title": final_title}, ensure_ascii=False))


def cmd_sync_all(apply_changes: bool) -> None:
    convs = list_all_conversations(project_id=None, include_archived=False)
    by_proj: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for c in convs:
        meta = c.get("metadata") or {}
        if meta.get("parentConversationId"):
            continue
        pid = str(meta.get("projectId") or "__no_project__")
        by_proj[pid].append(c)

    seq_state = load_seq_state()
    plan: list[dict[str, Any]] = []
    backup: list[dict[str, Any]] = []

    for pid, items in sorted(by_proj.items(), key=lambda kv: -len(kv[1])):
        items.sort(key=lambda c: str((c.get("metadata") or {}).get("createTime") or ""))
        used_nums: set[int] = set()
        max_num = seq_state.get(pid, 0)
        for c in items:
            t = ((c.get("annotations") or {}).get("title") or "").strip()
            num, _ = extract_number_and_body(t)
            if num is not None:
                used_nums.add(num)
                if num > max_num:
                    max_num = num

        next_num = max_num + 1
        # 若该项目目前完全没有任何编号会话，则从 01 开始按创建时间顺排
        if not used_nums and seq_state.get(pid, 0) == 0:
            next_num = 1

        for c in items:
            cid = str(c.get("id") or "")
            old_title = ((c.get("annotations") or {}).get("title") or "").strip()
            summary = ((c.get("state") or {}).get("summary") or "").strip()
            backup.append({"id": cid, "projectId": pid, "old_title": old_title})

            cur_num, body = extract_number_and_body(old_title)
            zh_body = ensure_zh_body(body or old_title, summary)

            if cur_num is not None:
                assigned = cur_num
            else:
                while next_num in used_nums:
                    next_num += 1
                assigned = next_num
                used_nums.add(assigned)
                next_num += 1

            if assigned > max_num:
                max_num = assigned

            new_title = f"{fmt_num(assigned)} {zh_body}"
            if new_title != old_title:
                plan.append(
                    {
                        "id": cid,
                        "projectId": pid,
                        "old_title": old_title,
                        "new_title": new_title,
                        "assigned": assigned,
                    }
                )
        seq_state[pid] = max_num

    if not apply_changes:
        print(f"[DRY-RUN] 共 {len(by_proj)} 个项目，待更新 {len(plan)}/{len(backup)} 条会话标题：")
        for row in plan:
            print(f"  [{row['projectId'][:8]}] {row['id'][:8]} | {row['old_title']!r} -> {row['new_title']!r}")
        return

    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    bk_path = LOGS_DIR / f".title_backup_{time.strftime('%Y%m%d_%H%M%S')}.json"
    bk_path.write_text(json.dumps(backup, ensure_ascii=False, indent=2), encoding="utf-8")

    updated = 0
    for row in plan:
        call_ls("UpdateConversation", {"conversationId": row["id"], "annotations": {"title": row["new_title"]}})
        updated += 1
    save_seq_state(seq_state)
    print(f"[APPLIED] 已备份至 {bk_path.name}，成功更新 {updated} 条会话标题，共 {len(by_proj)} 个项目已记录最新序列号。")


def main() -> None:
    parser = argparse.ArgumentParser(description="Antigravity 按项目递增中文编号标题工具")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--next-number", action="store_true", help="输出当前项目下一个编号")
    group.add_argument("--current", action="store_true", help="给当前会话写入编号+中文标题")
    group.add_argument("--sync-all", action="store_true", help="按项目批量补齐所有未归档会话编号并中文化")

    parser.add_argument("--project-id", default="", help="指定 projectId（默认取 ANTIGRAVITY_PROJECT_ID）")
    parser.add_argument("--title", default="", help="简洁中文目标标题（用于 --current）")
    parser.add_argument("--skip-if-numbered", action="store_true", help="若当前会话已有中文编号标题则跳过")
    parser.add_argument("--apply", action="store_true", help="实际执行 --sync-all 修改（否则为 --dry-run）")

    args = parser.parse_args()
    if args.next_number:
        cmd_next_number(args.project_id)
    elif args.current:
        cmd_current(args.title, args.skip_if_numbered)
    else:
        cmd_sync_all(apply_changes=args.apply)


if __name__ == "__main__":
    main()
