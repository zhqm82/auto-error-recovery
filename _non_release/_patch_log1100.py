# -*- coding: utf-8 -*-
"""把 v1.10.0（P3-1 reclaim）记入 2026-10-09 日志（append-only，LF）。"""
import io

P = ".workbuddy-ai/memory/2026-10-09.md"
with io.open(P, "r", encoding="utf-8", newline="") as f:
    s = f.read()
assert "\r\n" not in s, "日志应为 LF"
assert "1.10.0" not in s, "v1.10.0 似乎已记过，勿重复追加"
before = len(s.encode("utf-8"))

add = """

---

## v1.10.0：P3-1 新增 `reclaim` 命令（留证家族的**回收出口**）—— 路线图功能项全部闭环

**产物**：`auto-error-recovery.zip` — 14 条目 / 194366 字节 / MD5 `e8e11b2a1fb27ecd8bfd5af659e20fc1` / 版本 **1.10.0**
断言 **483 → 490** ｜ 合规 **25/25** ｜ dist `1.10.0`（20 文件 + manifest / sha256 `f6c66a42a5f4f64c`）｜ 本地安装 IDENTICAL。

### 设计：**三闸门 + 五类别 + 三档**

**为什么需要它**：`purge` / `delete` / `archive` **都只动主文件**；工具自己产生的旁路载体
（`*.corrupt-lines` 坏行**原文** / `*.corrupt` 整文件损坏现场 / `*.tmp` / `.aer.lock.probe-*`）
此前**只能手工删**——其中若干保留**未经脱敏的原文**，既是隐私面也是卫生面。

**三闸门**（缺一即拒）：
1. 默认**只盘点**（不删任何东西）；
2. 删除须 `--yes` **且点名 `--category`**；
3. 载荷**只报名与字节**，**永不出现文件内容**。

**五类别**：`quarantine`（`.corrupt-lines`）/ `scene`（`.corrupt`）/ `tmp` / `lock-probe` / `archive`。
**三档**：消失（**诚实的零**）／ 非普通文件（点名形态）／ 读不了（点名错误名）。

> ⚠️ **两条来自下游分支的教训，一并采纳**：
> ① `if not os.path.isfile(p): continue` 会把 `PermissionError` 与**目录形态**一起**静默跳成「盘上没有」**
> —— 故必须**分三档**、逐档点名；
> ② **命名范围闸放在判形态之前**，否则每次盘点都会把 `reports/` 目录自己报成告警
> ——「**每次都有的告警等于没有告警**」。

> ⚠️ **活锁 `.aer.lock` 与主数据文件永不列入**：删活锁会让并发写**静默丢记录**。
> `tmp` 另设**宽限期**（新鲜 tmp 只点名、不删——它可能正在被写）。

### 新增断言 7 项

`56a`（**类级锁**：识别全部载体类别，6 项点亮，含 `reports/` 下的 tmp）｜
`56b`（**永不列入**活锁与主数据文件）｜`56c`（**两道闸门一起锁**：默认只盘点 / `--yes` 须带类别 /
只给类别只预览）｜`56d`（**canary**：载荷永不含原文，`content_printed=false`）｜
`56e`（**命名范围闸精确性**：`.aer.lock` 排除、`.corrupt` ≠ `.corrupt-lines`）｜
`56f`（新鲜 tmp 进 deferred 点名不删；旧的被回收）｜`56g`（非普通文件点名不删；`--dry-run` 不落盘）

### 反向证明 7 变异（M80–M86，**全部有效**）

| 变异 | 点亮 |
|---|---|
| `M80` tmp 匹配器放宽 | `56f` |
| `M81` 去掉 `--yes` 闸 | `56c` |
| `M82` 盘点条目不带字节 | `56a` |
| `M83` 去掉 tmp 宽限期 | `56f` |
| `M84` 去掉「非普通文件」档 | `56g` |
| `M85` quarantine 匹配器放宽 | `56e` |
| `M86` 拆掉「只给类别只预览」闸 | `56c`（`cat_preview=False`） |

**还原后三文件 md5 逐字节回基线** ✅

### ⚠️ 本轮的两处严重失误（诚实记账）

**① 索引式区间替换吞掉 `RELEASE.md` 的 90+ 行**
`_patch_release1100.py` 用 `i = s.index(A)` → `j = s.index("\\n- ", i+5)` 做区间替换，
而 `j` 落到了**几十行之外**，静默吞掉「五、测试版→1.0.0 对照」整节。
**锚点命中数校验挡不住它**（两个 `index()` 都成功）。
→ 靠**镜像目录**（同时是回滚基准，硬约束 7）恢复，再改用**精确锚点替换**重做。
**教训：一律精确锚点 + `assert 0 < delta < 上界`。**

**② `_bump.py` 的 fail-fast 留下「部分升级状态」**
首次升版在 `RELEASE.md` 锚点未命中处**中断**，而 `SKILL.md` **已改成 1.10.0**
（含拆解段），其余文件未改。→ 逐文件核对后**手工补齐**。
**教训：升版脚本必须支持「续跑」**（已登记为 **P4-1**）。

### 进度

**P3-1 完成** ✅ —— **路线图功能项（P1-1~P1-3 / P2-1~P2-3 / P3-1）全部闭环**。
→ 剩余 **A-1 对方 8 条实锤复核**（分析类）｜**P4-1 升版脚本支持「续跑」**（工具改进）｜L-1 跨平台（环境受限）。
"""

with io.open(P, "a", encoding="utf-8", newline="") as f:
    f.write(add)
after = len(s.encode("utf-8")) + len(add.encode("utf-8"))
print("2026-10-09.md: %d -> %d (%+d bytes)" % (before, after, after - before))
assert "1.10.0" in add
print("✅ v1.10.0 日志已追加")
