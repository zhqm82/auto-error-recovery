# -*- coding: utf-8 -*-
"""RELEASE.md：在「已知限制」之前插入 v1.10.1 说明段（CRLF 文件）。"""
import io

P = "auto-error-recovery/RELEASE.md"
with io.open(P, "rb") as f:
    raw = f.read()
crlf = raw.count(b"\r\n") > 0 and (raw.count(b"\n") - raw.count(b"\r\n")) == 0
assert crlf, "RELEASE.md 应为纯 CRLF"
s = raw.decode("utf-8").replace("\r\n", "\n")
before = len(s)

ANCHOR = "### 已知限制\n"
SEC = """### BOM 读路径与报告点名（v1.10.1）

**两条真缺陷**来自 A-1 —— 复核下游分支 v1.7.8 的八条实锤时，在本仓库**实证复现**：

**① BOM 使读路径失明**：数据文件若带 UTF-8 BOM（**Windows 记事本另存为的默认**），
`json.loads` 见到首字符 `\\ufeff` 直接抛：

| 文件 | 带 BOM 时的表现（修复前） |
|---|---|
| `knowledge_base.json` | **整库不可见**：`list` 报 0 条，并生成 `.corrupt` 留证 |
| `errors.jsonl` | **首行被隔离**：2 条记录只读到 1 条（首行进 `.corrupt-lines`） |

→ 所有「读文件字节 → 解析」处统一走单一出口 `common.FILE_TEXT_ENCODING`（`utf-8-sig`，
对**无 BOM 文件与 `utf-8` 完全等价**）。**本工具自己写出时无 BOM**，此加固针对外部编辑器。

**② md 报告正文把读失败点名拼两遍**：记录读不了时，`report --output` 落的 md 里
「「0 条」不代表没有记录」会出现**两次**（本地自拟句 + 提示句各一遍）。现**只印一次**。

> 一并同步了 `read_failure_note()` 的 docstring（原称「尚未接线」，实际已接 **13 处**）。

### 已知限制
"""
n = s.count(ANCHOR)
assert n == 1, "锚点命中 %d（应 1）" % n
s = s.replace(ANCHOR, SEC, 1)

after = len(s)
delta = after - before
assert 0 < delta < 3000, "净变化越界：%d" % delta

with io.open(P, "wb") as f:
    f.write(s.replace("\n", "\r\n").encode("utf-8"))

b = open(P, "rb").read()
c = b.count(b"\r\n"); l = b.count(b"\n") - c
print("RELEASE.md: %d -> %d (%+d)  CRLF=%d LFonly=%d %s"
      % (before, after, delta, c, l, "OK" if c > 0 and l == 0 else "MIXED"))
