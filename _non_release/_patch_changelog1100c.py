import os

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
P = os.path.join(ROOT, "auto-error-recovery", "CHANGELOG.md")
s = open(P, encoding="utf-8", newline="").read()

OLD = """### 文档同步"""

NEW = """### ⚠️ 诚实记账：本轮两处**自伤**（都与「工具/手法」有关，不是产品缺陷）

**① 索引式区间替换**静默吞掉 `RELEASE.md` 的 90+ 行**

改 `RELEASE.md` 的「逐行审计」那一条时，用了这种写法：

```python
i = s.index(OLD)                 # 找到那一条 bullet
j = s.index("\\n- ", i + 5)       # 「下一个 bullet 的开头」
s = s[:i] + NEW + s[j:]          # ❌ 区间比预期大得多
```

`j` 落到了 **90 行之外** —— 把「### 已知限制」的其余条目、「### 运行时无 Python 时」、
以及**整个「## 五、测试版 → 1.0.0 对照」章节**一起吞掉了（466 行 → 415 行）。

> **「锚点必须校验命中数」挡不住这种错**：两个 `index()` 都成功了，
> 只是**区间比预期大得多**。
> → **新纪律**：批量文本替换**必须带「净变化上下界」自检**（本次改为 `assert 0 < delta < 40`）。
> 一行断言就能挡住这类静默吞内容。
> 恢复手段：本地安装镜像正是上一次验收的快照 —— **镜像不只是同步目标，也是回滚基准**。

**② `_bump.py` 的 fail-fast 留下「部分升级」状态**

`_bump.py` 有命中数校验 + fail-fast：在 `RELEASE.md` 上撞到「写法变了」就停下报错，
**不再继续改后面的文件**。这是**正确的安全设计**（宁可停，不要改一半）——
但代价是留下**部分升级状态**（`SKILL.md` / `CHANGELOG` 已改，`RELEASE` / `version_notes` /
5 个脚本未改），而它**拒绝同版本**，无法直接重跑 → 只能手工补齐。

> **待办**：升版脚本应支持**「续跑」**（已改过的文件跳过、未改的继续），
> 而不是让使用者手工兜底。已登记进路线图（P4-1）。

### 文档同步"""

assert s.count(OLD) == 1, "anchor = %d" % s.count(OLD)
s = s.replace(OLD, NEW, 1)
open(P, "w", encoding="utf-8", newline="").write(s)
print("CHANGELOG 自伤记账已补")
