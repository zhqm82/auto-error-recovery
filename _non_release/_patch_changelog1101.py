# -*- coding: utf-8 -*-
"""CHANGELOG：插入 v1.10.1 索引行 + 小节（LF；精确锚点 + 净变化校验）。"""
import io

P = "auto-error-recovery/CHANGELOG.md"
with io.open(P, "r", encoding="utf-8", newline="") as f:
    s = f.read()
assert "\r\n" not in s, "CHANGELOG.md 应为 LF"
before = len(s.encode("utf-8"))

IDX_OLD = "| [v1.10.0](#v1100) |"
IDX_NEW = ("| [v1.10.1](#v1101) | 490 → **494**（v1.10.1 新增 4 项） | "
           "**A-2：A-1 复核下游 v1.7.8 八条实锤**时在本仓库实证复现的两条真缺陷 —— "
           "① **BOM 使读路径失明**（`utf-8` 不剥 BOM → 知识库整库不可见 / 日志首行被隔离）→ "
           "全部「读文件字节」处收成单一出口 `FILE_TEXT_ENCODING`；"
           "② **md 报告正文把读失败点名拼两遍**（本地自拟句 + `read_error_hint` 同义）→ 二者取一。"
           "另同步 `read_failure_note()` 的过时 docstring |\n"
           "| [v1.10.0](#v1100) |")

n = s.count(IDX_OLD)
assert n == 1, "索引锚点命中 %d（应 1）" % n
s = s.replace(IDX_OLD, IDX_NEW, 1)

SEC_OLD = "## v1.10.0 〔正式版〕\n"
SEC_NEW = """## v1.10.1 〔正式版〕

**A-2：A-1 复核下游 v1.7.8 八条实锤时，在本仓库实证复现的两条真缺陷 + 一处文档漂移。
基线 490 → 494（新增 4 项断言）。**

### 来源：A-1（复核下游 v1.7.8 八条实锤）

逐条在我们代码上复核（报告 `_non_release/A1_QODER_178_8FINDINGS_2026-10-10.md`）：
**7 条已闭合 / 不适用，2 条可复现**。

### ① BOM 使读路径失明（对方 F2 的**实质**，机制不同）

下游是「主路 `utf-8-sig` / 兜底 `utf-8`」两路漂移；我们**没有**两条路（`_load_kb_entries` 是**委托**），
但**唯一那条路用了 BOM 不安全的 `utf-8`** —— `json.loads` 见到首字符 `\\ufeff` 直接抛：

- BOM 的 `knowledge_base.json`（1 条）→ `load_kb` 返回 **0 条** + 生成 `.corrupt` 留证；
- BOM 的 `errors.jsonl`（2 条）→ `stats` 报 **total=1**（首行被隔离进 `.corrupt-lines`）。

触发场景：用户在 **Windows 记事本**（默认「UTF-8 带 BOM」）编辑过数据文件后保存。

> ⭐ **同一文件里两种口径并存**：`knowledge_base.py` 的 CSV 导入**早已用 `utf-8-sig`**（注释明写「顺带剥掉 BOM」），
> 而 `load_kb` 用 `utf-8` —— **又是「同一语义两处实现」**（本仓库反复复发的缺陷类）。

**修法**：新增单一出口 `common.FILE_TEXT_ENCODING = "utf-8-sig"`（对无 BOM 文件与 `utf-8` **完全等价**），
把 **5 处**「读文件字节 → 解析」全部改走它；元守卫 `57d` 禁止再用裸 `utf-8`
（豁免 `sanitize_unencodable` 的**编码往返** `X.encode(...).decode(...)` —— 它不是在读文件）。

### ② md 报告正文把读失败点名拼两遍（对方 F8 的**变体**）

`_render_report_md` 同时拼接「本地自拟句」与 `read_error_hint`（后者本身已含同一句）→ 同一件事印两遍。
实测 md 出现 **2** 次、html/json 各 1 次。**修法**：只印 `read_error_hint`（它已完整，且含可执行的下一步）。

### ③ 文档漂移

`common.read_failure_note()` 的 docstring 称「尚未接到任何命令的 payload 上」，
实际已有 **13 处**接线（v1.9.5 的 P1-1 完成）→ 同步。

### 新增断言 4 项

`57a`（BOM 库读得出，不再静默变 0 条）｜`57b`（BOM 的 `errors.jsonl` 首行不被隔离）｜
`57c`（报告三格式正文里读失败点名句**各只出现一次**）｜`57d`（**元守卫**：全库「读文件字节」处不得再用裸 `utf-8`）

### 反向证明 4 变异（M88–M91）

| 变异 | 点亮 |
|---|---|
| `M88` `read_records` 回裸 `utf-8` | `57b`（+`57d`） |
| `M89` `load_kb` 回裸 `utf-8` | `57a`（+`57d`） |
| `M90` md 渲染拼回本地句 | `57c` |
| `M91` 在**未被行为覆盖**的文件里塞一处裸 `utf-8` decode | **只有** `57d`（证明元守卫独立有效） |

**还原后五文件 md5 逐字节回基线** ✅

## v1.10.0 〔正式版〕
"""
n2 = s.count(SEC_OLD)
assert n2 == 1, "小节锚点命中 %d（应 1）" % n2
s = s.replace(SEC_OLD, SEC_NEW, 1)

with io.open(P, "w", encoding="utf-8", newline="") as f:
    f.write(s)
after = len(s.encode("utf-8"))
delta = after - before
print("CHANGELOG: %d -> %d (%+d)" % (before, after, delta))
assert 0 < delta < 6000, "净变化越界：%d" % delta
print("✅ v1.10.1 已写入 CHANGELOG")
