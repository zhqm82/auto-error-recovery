# -*- coding: utf-8 -*-
"""路线图：A-1 标记完成 + 登记派生的两条真缺陷（LF；精确锚点 + 净变化校验）。"""
import io

P = "_non_release/TODO_ROADMAP_2026-10-08.md"
with io.open(P, "r", encoding="utf-8", newline="") as f:
    s = f.read()
assert "\r\n" not in s, "应为 LF"
before = len(s.encode("utf-8"))

# ① A-1 标题 + 内容整段替换为「已完成」版
OLD = ("### A-1 ｜复核对方 v1.7.8 的 8 条实锤\n"
       "\n"
       "- 上轮分析**只聚焦「与我们重叠」的部分**，其 F2（知识库兜底读三处漂移）、\n"
       "  F6（归档计数 `-1` 一名两义）、F8（点名文案重复）等**未逐条复核**。\n"
       "- **完成标准**：逐条在我们代码上构造复现；可复现的进缺陷清单，不可复现的标「不适用」。\n"
       "- **价值**：中等——F6「`-1` 同时表达『确实没有』与『这次不能当真』」这类语义折叠\n"
       "  可能同样存在于我们的 `stats.archived_total`。\n")

NEW = ("### A-1 ｜复核对方 v1.7.8 的 8 条实锤 —— ✅ **已完成**（2026-10-10）\n"
       "\n"
       "**报告**：`_non_release/A1_QODER_178_8FINDINGS_2026-10-10.md`（零改动验证：`A1_ZERO_CHANGE_2026-10-10.txt`）。\n"
       "**逐条结论**：\n"
       "\n"
       "| 编号 | 内容 | 结论 |\n"
       "|---|---|---|\n"
       "| F1 | 路径判据两份实现 | ✅ 已修复（v1.9.4 `extract_file_path` 单一出口） |\n"
       "| F9 | 聚合键污染 | ✅ 不适用（键干净；实测 3 种写法聚成 1 个热点） |\n"
       "| **F2** | 知识库兜底读三处漂移 | ⚠️ **实质可复现（机制不同）→ 见 A-2** |\n"
       "| F4 | 报告龄期 mtime | ✅ 已修复（v1.9.4 三档排序 / v1.9.8 补 `kept`） |\n"
       "| F5 | 盘点逐项吞「读不了」 | ✅ 已实现（v1.10.0 reclaim 三档 + 命名闸前置） |\n"
       "| F6 | 归档计数 `-1` 一名两义 | ✅ 已分离（`0`＝确实没有 / `-1`＝不可信） |\n"
       "| F7 | 回滚失败却报 `rolled_back:true` | ✅ 已修复（v1.9.4） |\n"
       "| **F8** | 点名文案重复 | ⚠️ **可复现（md 正文拼两遍）→ 见 A-2** |\n"
       "| F10 | 转发正文不作证 | ✅ 已实现（v1.9.5 报告三格式正文自证） |\n"
       "\n"
       "**附带发现**：`common.read_failure_note()` 的 docstring 称「尚未接到任何命令的 payload 上」，\n"
       "实际已有 **13 处**接线（v1.9.5 完成）→ **文档漂移**。\n")

n = s.count(OLD)
assert n == 1, "A-1 锚点命中 %d（应 1）" % n
s = s.replace(OLD, NEW, 1)

# ② 在 A-1 段之后、`## 6.` 之前插入 A-2
OLD2 = ("\n---\n\n## 6. 建议的先后顺序与依据\n")
NEW2 = ("\n---\n\n"
        "### A-2 ｜A-1 派生的两条真缺陷（**待修**）\n"
        "\n"
        "> 来源：A-1 复核（见 `A1_QODER_178_8FINDINGS_2026-10-10.md`）。两条均已**实证复现**。\n"
        "\n"
        "- **① BOM 使读路径失明**（对方 F2 的实质，机制不同）：\n"
        "  · `knowledge_base.load_kb` 用 `utf-8`（非 `utf-8-sig`）→ **BOM 库整库不可见**\n"
        "    （实测：BOM 的 1 条库 → `entries=0` 且生成 `.corrupt` 留证）；\n"
        "  · `common.read_records` 逐行 `utf-8` → **BOM 的 `errors.jsonl` 首行被隔离**\n"
        "    （实测：2 条 → `stats.total=1`）。\n"
        "  · 可达性：用户在记事本（UTF-8 带 BOM）编辑后保存再跑命令即触发。\n"
        "  · 建议：两处改 `utf-8-sig`（同文件 `knowledge_base.py:904` 的 CSV 导入**已是** `utf-8-sig`——\n"
        "    同一文件两种口径并存，又是「同一语义两处实现」）。\n"
        "- **② md 报告正文把读失败点名拼两遍**（对方 F8 变体）：\n"
        "  · `self_review.py:979-980` 同时拼「本地自拟句」与 `read_error_hint`（后者已含同一句）；\n"
        "  · 实测 md 出现 **2** 次、html/json 各 1 次。建议 md 二者取一。\n"
        "- **③ 文档漂移**：`read_failure_note()` docstring 与 13 处接线矛盾。\n"
        "\n"
        "**规模**：小（3 处小改 + 断言 + 反向证明）。**改变行为/实现 → 须升版 `patch`（1.10.0 → 1.10.1）。**\n"
        "\n"
        "---\n\n## 6. 建议的先后顺序与依据\n")

n2 = s.count(OLD2)
assert n2 == 1, "插入锚点命中 %d（应 1）" % n2
s = s.replace(OLD2, NEW2, 1)

with io.open(P, "w", encoding="utf-8", newline="") as f:
    f.write(s)
after = len(s.encode("utf-8"))
delta = after - before
print("TODO_ROADMAP: %d -> %d (%+d bytes)" % (before, after, delta))
assert 0 < delta < 4000, "净变化越界：%d" % delta
print("✅ A-1 标记完成 + A-2 已登记")
