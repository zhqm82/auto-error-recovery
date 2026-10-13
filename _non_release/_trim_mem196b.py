# -*- coding: utf-8 -*-
"""C4 之七：修 MEMORY.md 两处错别字 + 压缩「关键资产」段。"""
import os

P = os.path.join(".workbuddy-ai", "memory", "MEMORY.md")
s = open(P, encoding="utf-8", newline="").read()
before = len(s.encode("utf-8"))

# ---------- ① 错别字
typos = [
    ("「显示 0 被当缺省」已复发 6 次", "「显式 0 被当缺省」已复发 6 次"),
    ("（账面说诞）", "（账面说谎）"),
]
for old, new in typos:
    assert s.count(old) == 1, "typo anchor %d :: %r" % (s.count(old), old)
    s = s.replace(old, new, 1)

# ---------- ② 压缩「关键资产」段
a = s.index("## 关键资产：套件是「契约锁」而非「测试」")
b = s.index("\n## ", a + 5)
NEW = """## 关键资产：套件是「契约锁」而非「测试」
`test/run_all.py` 的约 40 项判据锁的是**实现形态本身**（非行为）→
**任何行为变更 = 改契约，不是重构**。完整清单以 `test/run_all.py` 为权威；按族速查：

`reg#4` ｜ `15c` ｜ `16v`/`16y`/`16z`/`16aa`（死锁抢占/活锁互斥/宽限期不抢，三条互证）｜
`19c`/`19i`/`19j`/`19k` ｜ `20l`（**禁 `threading`**：锁深度是进程级全局）｜ `21f` ｜ `22c`/`22d`/`22f` ｜ `23` ｜
`32d`（脏字段扫描，**只覆盖 20/31 命令**）｜ `37a`–`37f` ｜ `39a`–`39d` ｜ `42c`/`42d`/`42f` ｜
`43a`–`43h` ｜ `44a`–`44h` ｜ `45a`–`45e` ｜ `46a`–`46c` ｜ `47a`–`47h` ｜ `48a`–`48d` ｜
`49a`/`49b` ｜ `50a`–`50c` ｜ `51a`–`51f`

> 值得单记的三条元结构：
> **`20l`** 禁 `threading`（引入线程前必须改 `threading.local()`）；
> **`47h`**/**`39b`**/**`39c`** 是**结构锁**（判据只许在 `common.py` 一份 / 载体表不许回来）；
> **`51e`** 是**保留侧反向锁**（脱敏表清空即红）。
"""
s = s[:a] + NEW + s[b:]

open(P, "w", encoding="utf-8", newline="").write(s)
print("MEMORY.md: %d -> %d (%+d)" % (before, len(s.encode("utf-8")), len(s.encode("utf-8")) - before))
