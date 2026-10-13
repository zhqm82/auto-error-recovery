import os

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
P = os.path.join(ROOT, "auto-error-recovery", "RELEASE.md")
raw = open(P, "rb").read().decode("utf-8")
crlf = raw.count("\r\n") > 0
s = raw.replace("\r\n", "\n")

# ---- ① 新增功能说明（插在「已知限制」之前）----
OLD1 = """### 已知限制

- **旁路载体没有回收命令**：本工具在数据目录里创建若干留证文件
  （`*.corrupt-lines` 坏行原文、`*.corrupt` 整文件损坏现场、`*.tmp` 原子写残留、
  `.aer.lock*` 锁与锁探测残留），而 `purge` / `delete` / `archive` **都只动主文件** ——
  这些载体目前只能手工删除。其中若干保留**未经脱敏的原文**，
  故**分享 / 打包 / 备份数据目录前请按「含明文」审阅**（完整清单见 `SKILL.md`「数据存储」）。
  回收命令（盘点 + 按类别清理）已列为后续工作。"""

NEW1 = """### 新增命令：`error_logger.py reclaim`（v1.10.0）

回收「**本工具创建、却没有任何命令会删**」的旁路载体。此前 `purge` / `delete` / `archive`
都只动主文件 —— 按 `SKILL.md` 的补救通道处置完之后，读侧报警归零、`ok:true` 照发，
而那段**原文**逐字留在留证文件里。

```
error_logger.py reclaim                                   # 默认：只盘点，一个文件都不动
error_logger.py reclaim --category quarantine tmp         # 预览：列出将删哪些
error_logger.py reclaim --category quarantine tmp --yes   # 真删
```

**五个类别**：`quarantine`（`*.corrupt-lines` 坏行原文）/ `scene`（`*.corrupt` 损坏现场）/
`tmp`（`*.tmp` 半截产物）/ `lock-probe`（`.aer.lock.probe-*` 孤儿）/ `archive`（归档）。

**三条闸门**：
1. **默认只盘点** —— 不带 `--category` 时一个文件都不动；
2. **删除须 `--yes` 且点名类别** —— `--yes` 但不说删哪些会被拒绝；
3. **载荷只有文件名与字节数，永不读内容** —— 这些文件的内容就是原文证据。

**安全边界**：
- **活锁 `.aer.lock` 与主数据文件永不列入**（删活锁会破坏互斥 → 并发写静默丢记录）；
- 新鲜度在 60 秒内的 `*.tmp` 视为「可能是并发写入的中间态」，**只点名、不删除**
  （`AER_RECLAIM_TMP_GRACE_SECONDS` 可覆盖）；
- 「读不到」（非普通文件 / `stat` 失败）会**点名**而不是当成「没有」——
  `count=0` 只表示「读到的范围内没有残留」。

> ⚠️ 其中若干载体保留**未经脱敏的原文**，故**分享 / 打包 / 备份数据目录前请按「含明文」审阅**
> （完整清单见 `SKILL.md`「数据存储」）。

### 已知限制"""

assert s.count(OLD1) == 1, "release anchor1 = %d" % s.count(OLD1)
s = s.replace(OLD1, NEW1, 1)

# ---- ② 逐行审计的「已知限制」已过时（P2-3 已收官）----
OLD2 = """- 逐行审计目前只做到 `common.py` 的**完整覆盖**；`error_logger.py` / `self_review.py` /"""
if s.count(OLD2) == 1:
    i = s.index(OLD2)
    j = s.index("\n- ", i + 5)
    s = s[:i] + ("- 逐行精读（P2-3）已覆盖 `common.py` / `knowledge_base.py` / `self_review.py` /\n"
                 "  `error_logger.py` 四份主体文件；写侧脏数据普查（P2-2）覆盖 5 脏现场 × 8 写命令。") + s[j:]
    print("  已更新逐行审计的已知限制")
else:
    print("  （逐行审计限制段未命中，跳过）")

open(P, "wb").write((s.replace("\n", "\r\n") if crlf else s).encode("utf-8"))
print("RELEASE.md 已更新（crlf=%s）" % crlf)
