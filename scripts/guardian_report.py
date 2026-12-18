#!/usr/bin/env python3
"""
Gemini Decision 2 Guardian V2.6 — 一键复盘与阈值校准报告工具。

用法：
  python3 ~/.gemini/config/plugins/decision-guardian/scripts/guardian_report.py [--days 7]
"""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from statistics import mean
from typing import Any

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
PLUGIN_JSON = PLUGIN_ROOT / "plugin.json"
CONFIG_PATH = PLUGIN_ROOT / "config.json"
DECISIONS_LOG = PLUGIN_ROOT / "logs" / "decisions.jsonl"
ERRORS_LOG = PLUGIN_ROOT / "logs" / "errors.log"


def parse_ts(ts: str) -> datetime | None:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except Exception:
        return None


def percentile(vals: list[float], p: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    idx = min(len(s) - 1, max(0, int(round((len(s) - 1) * p))))
    return s[idx]


def main() -> None:
    parser = argparse.ArgumentParser(description="Decision Guardian V2.6 复盘与阈值校准报告")
    parser.add_argument("--days", type=int, default=7, help="统计最近 N 天的数据（默认 7 天）")
    args = parser.parse_args()

    cfg: dict[str, Any] = {}
    if CONFIG_PATH.exists():
        cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    price_per_m = float((cfg.get("api") or {}).get("price_per_million_input_usd", 0.1))

    if not DECISIONS_LOG.exists():
        print("暂无判定记录（logs/decisions.jsonl 尚未生成）。")
        return

    cutoff = datetime.now(timezone.utc) - timedelta(days=args.days)
    records: list[dict[str, Any]] = []
    for line in DECISIONS_LOG.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except Exception:
            continue
        dt = parse_ts(str(rec.get("ts") or ""))
        if dt and dt < cutoff:
            continue
        records.append(rec)

    if not records:
        print(f"最近 {args.days} 天暂无判定记录。")
        return

    pre_recs = [r for r in records if r.get("event") == "pre_invocation"]
    loop_recs = [r for r in records if r.get("event") == "loop_breaker"]
    tool_recs = [r for r in records if r.get("event") == "pre_tool_use"]
    file_recs = [r for r in records if r.get("event") == "pre_file_write"]
    stop_recs = [r for r in records if r.get("event") == "stop"]

    missed_stop_samples: list[tuple[dict[str, Any], dict[str, Any]]] = []
    stops_by_conv: dict[str, list[dict[str, Any]]] = {}
    for r in records:
        ev = r.get("event")
        cid = str(r.get("conversation_id") or "")
        if ev == "stop":
            stops_by_conv.setdefault(cid, []).append(r)
        elif ev == "implicit_feedback" and r.get("user_corrected"):
            prev_list = stops_by_conv.get(cid) or []
            if prev_list and not prev_list[-1].get("rejected"):
                missed_stop_samples.append((prev_list[-1], r))

    all_api_recs = pre_recs + loop_recs + tool_recs + file_recs + stop_recs
    total_input_tokens = sum(int(r.get("api_input_tokens") or 0) for r in all_api_recs)
    est_cost_usd = (total_input_tokens / 1_000_000.0) * price_per_m
    latencies = [float(r.get("latency_ms") or 0) for r in all_api_recs if r.get("latency_ms") is not None]

    ver = "2.7"
    if PLUGIN_JSON.exists():
        try:
            ver = str(json.loads(PLUGIN_JSON.read_text(encoding="utf-8")).get("version") or ver)
        except Exception:
            pass
    print(f"=== Gemini Decision 2 Guardian v{ver} 复盘报告（最近 {args.days} 天） ===")
    print(
        f"总 API 调用次数 : {len(all_api_recs)}"
        f"（会话/意图/路由 {len(pre_recs)} | 死循环 {len(loop_recs)} | 命令 {len(tool_recs)} | 写文件 {len(file_recs)} | 质检 {len(stop_recs)}）"
    )
    print(f"总输入 Tokens   : {total_input_tokens:,}（输出 Tokens: 0）")
    print(f"估算总费用      : ${est_cost_usd:.4f} USD（约 ¥{est_cost_usd * 7.2:.2f}）")
    if latencies:
        print(f"端到端延迟      : 平均 {mean(latencies):.0f}ms | P50 {percentile(latencies, 0.5):.0f}ms | P95 {percentile(latencies, 0.95):.0f}ms")

    print("\n--- 1. 会话守门员 / 出招自审 / Skill 路由 (PreInvocation) ---")
    if pre_recs:
        actions = Counter(r.get("action", "unknown") for r in pre_recs)
        taken = Counter(r.get("taken_action", "none") for r in pre_recs)
        skills = Counter(r.get("skill_domain") for r in pre_recs if r.get("skill_domain"))
        craft_hits = sum(1 for r in pre_recs if float(r.get("deep_craft_prob") or 0) >= 0.84)
        print(f"判定分布   : {dict(actions)}")
        print(f"实际动作   : {dict(taken)}")
        print(f"出招自审触发: {craft_hits} 次 | Skill 精准路由命中: {dict(skills) if skills else '无'}")
    else:
        print("暂无数据。")

    print("\n--- 2. 死循环熔断器 (Loop Breaker) ---")
    if loop_recs:
        trig = sum(1 for r in loop_recs if r.get("triggered"))
        print(f"检测次数: {len(loop_recs)} | 触发熔断: {trig} 次")
    else:
        print("暂无触发（近期无连续报错打转）。")

    print("\n--- 3. 安全保镖：命令 + 文件写入 (PreToolUse) ---")
    if tool_recs or file_recs:
        cmd_ask = [r for r in tool_recs if r.get("decision") == "force_ask"]
        file_ask = [r for r in file_recs if r.get("decision") == "force_ask"]
        print(f"命令安检: {len(tool_recs)} 次（拦截弹窗 {len(cmd_ask)} 次）| 敏感文件写入安检: {len(file_recs)} 次（拦截弹窗 {len(file_ask)} 次）")
        for r in (cmd_ask + file_ask)[-5:]:
            target = r.get("cmd_snippet") or r.get("target_path")
            print(f"  - [{r.get('ts')}] ({r.get('event')}) {target}")
    else:
        print("暂无数据（只读白名单与常规编码 0ms 放行）。")

    print("\n--- 4. 双层反偷懒质检监工 & 自动交付分级 (Stop) ---")
    if stop_recs:
        scores = [float(r.get("score") or 0) for r in stop_recs]
        rejected = [r for r in stop_recs if r.get("rejected")]
        full_reads = sum(1 for r in stop_recs if r.get("used_full_transcript"))
        learn_hits = sum(1 for r in stop_recs if r.get("learn_queued"))
        bars = Counter(r.get("delivery_bar", "legacy") for r in stop_recs)
        task_types = Counter(r.get("task_type", "unknown") for r in stop_recs)
        cat_counts: Counter[str] = Counter()
        for r in rejected:
            for c in r.get("triggered_categories") or []:
                cat_counts[c] += 1
        forensic_steps = sum(1 for r in stop_recs if int(r.get("unfinished_steps_count") or 0) > 0)
        forensic_code = sum(1 for r in stop_recs if int(r.get("code_forensic_hits") or 0) > 0)
        forensic_fe = sum(1 for r in stop_recs if r.get("frontend_unverified"))
        rej_rate = len(rejected) / len(stop_recs)

        print(f"质检总数: {len(stop_recs)} | 打回返工: {len(rejected)} ({rej_rate:.1%}) | 回查完整日志: {full_reads} 次 | 经验沉淀提示: {learn_hits} 次")
        print(f"自动交付分级分布: {dict(bars)}")
        print(f"任务场景分布    : {dict(task_types)}")
        print(f"打回维度统计    : {dict(cat_counts) if cat_counts else '无'} | 硬取证命中(未完清单={forensic_steps}, 占位符={forensic_code}, 前端未验={forensic_fe})")
        print(f"评分分布        : 平均 {mean(scores):.2f} | P10 {percentile(scores, 0.1):.2f} | P50 {percentile(scores, 0.5):.2f} | P90 {percentile(scores, 0.9):.2f}")
        print(f"捕捉到用户事后纠偏（潜在漏拦样本）: {len(missed_stop_samples)} 条")

        print("\n[自动阈值校准建议]")
        if rej_rate > 0.20:
            print(f"  * 当前打回率偏高 ({rej_rate:.1%} > 20%)，可适当放宽 production/standard 的 min_score 或将 redline_prob 上调 0.03。")
        elif rej_rate < 0.03 and len(missed_stop_samples) >= 2:
            miss_scores = [float(s.get("score") or 0) for s, _ in missed_stop_samples]
            suggested = min(2.0, round(mean(miss_scores) + 0.1, 2))
            print(f"  * 打回偏宽松且检测到 {len(missed_stop_samples)} 次漏拦（漏拦均分 {mean(miss_scores):.2f}）。建议将 standard/production 的 min_score 调高至约 {suggested:.2f}。")
        else:
            print("  * 当前打回率处于健康区间，可继续累计样本后微调。")

        if missed_stop_samples:
            print("  * 最近漏拦样本：")
            for st, fb in missed_stop_samples[-5:]:
                top_chk = sorted((st.get("checks") or {}).items(), key=lambda kv: kv[1], reverse=True)[:2]
                print(f"    - 会话 {str(st.get('conversation_id'))[:8]} | 档位 {st.get('delivery_bar', '-')} | 评分 {st.get('score')} | 最高风险 {top_chk} | 反馈: {fb.get('snippet')}")
    else:
        print("暂无数据。")

    if ERRORS_LOG.exists():
        err_lines = [ln for ln in ERRORS_LOG.read_text(encoding="utf-8", errors="ignore").splitlines() if ln.strip()]
        if err_lines:
            print(f"\n--- 近期错误日志 ({len(err_lines)} 条，均已 Fail-Open 放行) ---")
            for ln in err_lines[-5:]:
                print(f"  {ln}")


if __name__ == "__main__":
    main()
