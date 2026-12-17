---
name: decision-patterns
description: 在开发 AI 应用、多模型网关、Agent 工作流或 RAG 管道时，使用 Gemini Decision 2 (`gemini-decision-2`, `v1beta/decisions`) 实现低延迟、0 输出 token 的流量路由、工具裁剪、多维并发护栏与检索精排。
---

# Gemini Decision 2 高 ROI 工程复用模式

当你开发自己的 AI 工具、后端服务或 Agent 系统时，不要再用生成式大模型（Structured Output JSON）去做分类、路由、规则校验和打分。用 `gemini-decision-2`（`$0.10 / 1M` 输入 tokens，`$0` 输出，约 `120–170ms`，单次请求可并行问最多 1,000 个独立问题）作为系统的**控制平面**。

## 关键接入约束

1. **必须启用 `v1beta`**：`google-genai >= 3.8.0` 默认走 `v1`，调用 Decisions API 必须显式传 `http_options={"api_version": "v1beta"}`（JS/TS：`{ apiVersion: "v1beta" }`）。
2. **数据隐私**：生产/内部业务务必使用 **Paid Tier API Key**（不用于训练）；Free Tier 数据可能用于改进产品。
3. **Decision 2 校准规则**：
   - `noul` 覆盖完整 `[0, 1]`（不要断言 Decision 1 的 `[0.01, 0.99]`）。
   - `score.confidence` 表示概率在期望值周围的聚类紧密度；需要最高档概率时读取 `max(answer.probabilities.values())`。
   - `choice` 会把总概率 1 全部分配到各选项，务必加 `"other"` 兜底（不要叫 `"none_of_the_above"`，API 按字母序排 key）并结合 `confidence` 阈值拦截。
   - `resolution="ultra_high"` 仅支持图片，视频和 PDF 只能用 `low`/`medium`/`high`。

## 模式 1：多模型级联路由网关（降本 50%–80%）

```python
from google import genai

client = genai.Client(http_options={"api_version": "v1beta"})

def route_model(user_prompt: str) -> str:
    res = client.decisions.create(
        model="gemini-decision-2",
        input=user_prompt,
        questions={
            "tier": {
                "type": "choice",
                "instructions": "Which model tier is needed to answer this request accurately?",
                "criteria": {
                    "lite": "Simple FAQ, formatting, extraction, or translation.",
                    "standard": "Everyday coding, analysis, or multimodal Q&A.",
                    "frontier": "Complex architecture, math/proofs, security audit, or deep multi-step reasoning.",
                    "other": "Ambiguous request.",
                },
            },
            "high_stakes": {
                "type": "noul",
                "instructions": "Would a mistake on this request cause financial, legal, or production damage?",
            },
        },
    )
    tier = res.answers["tier"]
    high_stakes = res.answers["high_stakes"].noul
    if tier.confidence < 0.78 or high_stakes > 0.70 or tier.choice == "frontier":
        return "gemini-4-carbon"
    if tier.choice == "lite":
        return "gemini-3.5-flash-lite"
    return "gemini-4-hydrogen"
```

## 模式 2：Agent 工具集动态裁剪（提准 + 降输入 Token）

当 Agent 挂载 30+ 个工具/MCP 时，在调用主模型前用 1 次 `decisions.create` 并行问每个工具组是否需要（共享输入只算一次钱），只把命中的 3–5 个工具 schema 传给主模型。

## 模式 3：RAG 精排 + 幻觉裁判（低成本拔高交付上限）

1. **精排**：用 `score`（0–3 线性档位）批量给检索切片或 PDF 页打证据相关性分，筛掉低分噪声。
2. **闭环验收**：先用 `gemini-4-hydrogen` 生成初稿，再用 Decision 2 对照参考资料并行跑 `overall_quality` (`score`) + `grounded_in_sources` / `missed_points` (`noul`)；未达标才重试或升级 `gemini-4-carbon`。
