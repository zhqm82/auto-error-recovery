"""v1.10.0 补丁 ③（重做）：RELEASE.md 的回收命令说明。

⚠️ 重做原因（诚实记账）：初版用**索引式区间替换**
（`i = s.index(锚点)` → `j = s.index("\\n- ", i+5)`）来替换「逐行审计」那一条，
结果 `j` 落到了 **90 行之外**，把「### 已知限制」的其余条目、「### 运行时无 Python 时」、
以及**整个「## 五、测试版 → 1.0.0 对照」章节**一起吞掉了 ——
`RELEASE.md` 从 466 行掉到 415 行。

**锚点「命中数校验」挡不住这种错**：两个 `index()` 都成功了，只是区间比预期大得多。
→ 本次改为**逐条精确锚点替换**，并加**行数变化上下界**自检：
   本补丁只删 1 个 bullet（7 行）+ 改 1 个 bullet（2 行 → 1 行），新增约 30 行
   ⇒ 净变化必须落在 `(0, +40)` 之间；超出即报错，不落盘。
"""
import os

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
P = os.path.join(ROOT, "auto-error-recovery", "RELEASE.md")

raw = open(P, "rb").read().decode("utf-8")
crlf = raw.count("\r\n") > 0
s = raw.replace("\r\n", "\n")
lines_before = s.count("\n")

# ---- ① 「逐行审计」那一条：精确锚点，只替换这两行 ----
OLD1 = """- 逐行审计目前只做到 `common.py` 的**完整覆盖**；`error_logger.py` / `self_review.py` /
  `knowledge_base.py` 的**逻辑分支**（非脏数据类）以探针覆盖为主，逐行覆盖列为遗留待办"""
NEW1 = """- 逐行精读（P2-3）已覆盖 `common.py` / `knowledge_base.py` / `self_review.py` /
  `error_logger.py` 四份主体文件；写侧脏数据普查（P2-2）覆盖 5 脏现场 × 8 写命令"""
assert s.count(OLD1) == 1, "anchor1 = %d" % s.count(OLD1)
s = s.replace(OLD1, NEW1, 1)

# ---- ② 「旁路载体没有回收命令」那一条：整条删掉（已不成立）----
OLD2 = """- **旁路载体没有回收命令**：本工具在数据目录里创建若干留证文件
  （`*.corrupt-lines` 坏行原文、`*.corrupt` 整文件损坏现场、`*.tmp` 原子写残留、
  `.aer.lock*` 锁与锁探测残留），而 `purge` / `delete` / `archive` **都只动主文件** ——
  这些载体目前只能手工删除。其中若干保留**未经脱敏的原文**，
  故**分享 / 打包 / 备份数据目录前请按「含明文」审阅**（完整清单见 `SKILL.md`「数据存储」）。
  回收命令（盘点 + 按类别清理）已列为后续工作。
"""
assert s.count(OLD2) == 1, "anchor2 = %d" % s.count(OLD2)
s = s.replace(OLD2, "", 1)

# ---- ③ 新增命令说明（插在「### 已知限制」之前）----
OLD3 = "### 已知限制\n"
NEW3 = """### 新增命令：`error_logger.py reclaim`（v1.10.0）

回收「**本工具创建、却没有任何命令会删**」的旁路载体。此前 `purge` / `delete` / `archive`
都只动主文件 —— 按 `SKILL.md` 的补救通道处置完之后，读侧报警归零、`ok:true` 照发，
而那段**原文**逐字留在留证文件里。

```bash
error_logger.py reclaim                                   # 默认：只盘点，一个文件都不动
error_logger.py reclaim --category quarantine tmp         # 预览：列出将删哪些
error_logger.py reclaim --category quarantine tmp --yes   # 真删
```

**五个类别**：`quarantine`（`*.corrupt-lines` 坏行原文）/ `scene`（`*.corrupt` 损坏现场）/
`tmp`（`*.tmp` 半截产物）/ `lock-probe`（`.aer.lock.probe-*` 孤儿）/ `archive`（归档）。

**三条闸门**：
1. **默认只盘点** —— 不带 `--category` 时一个文件都不动；
2. **删除须 `--yes` 且点名类别** —— `--yes` 但不说删哪些会被拒绝；只给 `--category` 只预览；
3. **载荷只有文件名与字节数，永不读内容** —— 这些文件的内容就是原文证据。

**安全边界**：
- **活锁 `.aer.lock` 与主数据文件永不列入**（删活锁会破坏互斥 → 并发写静默丢记录）；
- 新鲜度在 60 秒内的 `*.tmp` 视为「可能是并发写入的中间态」，**只点名、不删除**
  （`AER_RECLAIM_TMP_GRACE_SECONDS` 可覆盖）；
- 「读不到」（非普通文件 / `stat` 失败）会**点名**而不是当成「没有」——
  `count=0` 只表示「读到的范围内没有残留」。

> ⚠️ 其中若干载体保留**未经脱敏的原文**，故**分享 / 打包 / 备份数据目录前请按「含明文」审阅**
> （完整清单见 `SKILL.md`「数据存储」）。

### 已知限制
"""
assert s.count(OLD3) == 1, "anchor3 = %d" % s.count(OLD3)
s = s.replace(OLD3, NEW3, 1)

# ---- ④ 行数变化自检（防区间过大的静默吞行）----
delta = s.count("\n") - lines_before
assert 0 < delta < 40, "行数净变化 %d 超出预期 (0, 40) —— 疑似误吞内容，未落盘" % delta
print("  行数净变化 = %+d（在预期区间内）" % delta)

open(P, "wb").write((s.replace("\n", "\r\n") if crlf else s).encode("utf-8"))
print("RELEASE.md 已更新（crlf=%s）" % crlf)
