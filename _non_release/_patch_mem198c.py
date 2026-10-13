import os

P = os.path.join(".workbuddy-ai", "memory", "MEMORY.md")
s = open(P, encoding="utf-8", newline="").read()
before = len(s.encode("utf-8"))

def rep(old, new, label):
    global s
    assert s.count(old) == 1, "%s anchor = %d" % (label, s.count(old))
    s = s.replace(old, new, 1)

rep("断言轨迹：`276 → … → 422 → 430 → 438 → 447 → 454 → 462`。",
    "断言轨迹：`276 → … → 438 → 447 → 454 → 462 → 469`。",
    "trajectory")

rep("""> 值得单记的三条元结构：
> **`20l`** 禁 `threading`（引入线程前必须改 `threading.local()`）；
> **`47h`**/**`39b`**/**`39c`** 是**结构锁**（判据只许在 `common.py` 一份 / 载体表不许回来）；
> **`51e`** 是**保留侧反向锁**（脱敏表清空即红）。""",
    """> 值得单记的四条元结构：
> **`20l`** 禁 `threading`（引入线程前必须改 `threading.local()`）；
> **`47h`**/**`39b`**/**`39c`** 是**结构锁**（判据只许在 `common.py` 一份 / 载体表不许回来）；
> **`51e`** 是**保留侧反向锁**（脱敏表清空即红）；
> **`52d`**/**`53g`** 是**交叉一致性锁**——不锁「哪一侧的值对」，只锁「**多处必须一致**」，
> 故**新增第四处口径时不需要改判据**（判据只问「是否一致」）。""",
    "meta-structures")

open(P, "w", encoding="utf-8", newline="").write(s)
print("MEMORY.md: %d -> %d" % (before, len(s.encode("utf-8"))))
