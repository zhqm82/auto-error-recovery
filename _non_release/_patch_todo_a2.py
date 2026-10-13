# -*- coding: utf-8 -*-
"""路线图：A-2 标记完成（LF；精确锚点 + 净变化校验）。"""
import io

P = "_non_release/TODO_ROADMAP_2026-10-08.md"
with io.open(P, "r", encoding="utf-8", newline="") as f:
    s = f.read()
assert "\r\n" not in s
before = len(s.encode("utf-8"))

OLD = "### A-2 ｜A-1 派生的两条真缺陷（**待修**）\n"
NEW = "### A-2 ｜A-1 派生的两条真缺陷 —— ✅ **已完成**（v1.10.1，2026-10-10）\n"
n = s.count(OLD)
assert n == 1, "标题锚点命中 %d" % n
s = s.replace(OLD, NEW, 1)

OLD2 = ("**规模**：小（3 处小改 + 断言 + 反向证明）。**改变行为/实现 → 须升版 `patch`（1.10.0 → 1.10.1）。**\n")
NEW2 = ("**规模**：小（3 处小改 + 断言 + 反向证明）。**改变行为/实现 → 已升版 `patch`（1.10.0 → 1.10.1）。**\n"
        "\n"
        "**落地结果（v1.10.1）**：\n"
        "- 新增单一出口 `common.FILE_TEXT_ENCODING = \"utf-8-sig\"`，**5 处**「读文件字节 → 解析」全部改走它；\n"
        "- md 渲染改为**只印 `read_error_hint`**（二者取一）；docstring 同步；\n"
        "- 新增断言 `57a`/`57b`/`57c` + 元守卫 `57d`（基线 490 → **494**）；\n"
        "- 反向证明 4 变异 `M88`–`M91` 全部按预期转红、还原后五文件 md5 回基线；\n"
        "- **诚实记账**：断言块**初版**因 `os.remove` 未容错，遇 `M89`（`load_kb` 把文件改名成 `.corrupt`）\n"
        "  时**套件整个中断**、读数无效 → 改为**每条断言独立数据目录** + 容错清理后才拿到有效读数。\n")
n2 = s.count(OLD2)
assert n2 == 1, "规模锚点命中 %d" % n2
s = s.replace(OLD2, NEW2, 1)

with io.open(P, "w", encoding="utf-8", newline="") as f:
    f.write(s)
after = len(s.encode("utf-8"))
delta = after - before
print("TODO_ROADMAP: %d -> %d (%+d)" % (before, after, delta))
assert 0 < delta < 1500
print("✅ A-2 已标记完成")
