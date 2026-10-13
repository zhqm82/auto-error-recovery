"""v1.10.0 补丁 ④：手工补齐升版（首次 `_bump.py` 在 RELEASE.md 处中断，其余文件未改）。

⚠️ 为什么手工补：`_bump.py` 有**命中数校验 + fail-fast** —— 它在 RELEASE.md 上撞到
「写法变了」就停下报错，**不再继续改后面的文件**。这是正确的安全设计（宁可停，不要改一半），
但代价是留下**部分升级状态**（SKILL.md / CHANGELOG 已改，RELEASE / version_notes / 脚本未改）。
而它**拒绝同版本**，故无法直接重跑 → 只能手工把剩余几处补齐。

→ 待办（写进 CHANGELOG）：**升版脚本应当支持「续跑」**（对已改过的文件跳过、对未改的继续），
而不是让使用者手工兜底。
"""
import os

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
NEW_VER = "1.10.0"
OLD_VER = "1.9.10"
NEW_N = "490"
OLD_N = "483"
BREAKDOWN = ("，v1.10.0 P3-1 新增 reclaim 命令：旁路载体的盘点与回收"
             "（三闸门 + 五类别 + 三档 + tmp 宽限期；活锁与主数据永不列入），"
             "类级锁与元守卫再新增 7 项")


def patch(path, subs, expect_lines_delta=None):
    raw = open(path, "rb").read().decode("utf-8")
    crlf = raw.count("\r\n") > 0
    s = raw.replace("\r\n", "\n")
    n0 = s.count("\n")
    for i, (old, new, want) in enumerate(subs):
        n = s.count(old)
        assert n == want, "%s sub#%d want %d got %d :: %r" % (os.path.basename(path), i, want, n, old[:60])
        s = s.replace(old, new)
    if expect_lines_delta is not None:
        d = s.count("\n") - n0
        assert d == expect_lines_delta, "%s 行数变化 %+d（预期 %+d）" % (
            os.path.basename(path), d, expect_lines_delta)
    open(path, "wb").write((s.replace("\n", "\r\n") if crlf else s).encode("utf-8"))
    print("  ok %s (crlf=%s)" % (os.path.basename(path), crlf))


# ---------------------------------------------------------------- RELEASE.md
P = os.path.join(ROOT, "auto-error-recovery", "RELEASE.md")
patch(P, [
    ("版本 `%s`（正式发布版）" % OLD_VER, "版本 `%s`（正式发布版）" % NEW_VER, 1),
    ("# 应输出 %s/%s checks passed" % (OLD_N, OLD_N),
     "# 应输出 %s/%s checks passed" % (NEW_N, NEW_N), 1),
    ("**%s 项（继承 222 项" % OLD_N, "**%s 项（继承 222 项" % NEW_N, 1),
    ("- **稳定**：%s 项确定性断言全绿" % OLD_N,
     "- **稳定**：%s 项确定性断言全绿" % NEW_N, 1),
    ("==== %s/%s checks passed ====" % (OLD_N, OLD_N),
     "==== %s/%s checks passed ====" % (NEW_N, NEW_N), 1),
    ("确认 `%s/%s`" % (OLD_N, OLD_N), "确认 `%s/%s`" % (NEW_N, NEW_N), 1),
    ("输出 %s/%s、退出码 0" % (OLD_N, OLD_N), "输出 %s/%s、退出码 0" % (NEW_N, NEW_N), 1),
    # 拆解段结尾：追加 v1.10.0 一段
    ("再新增 6 项）** |", "再新增 6 项%s）** |" % BREAKDOWN, 1),
], expect_lines_delta=0)

# ------------------------------------------------------- references/version_notes.md
P2 = os.path.join(ROOT, "auto-error-recovery", "references", "version_notes.md")
patch(P2, [
    ("正式发布版 `%s`" % OLD_VER, "正式发布版 `%s`" % NEW_VER, 1),
])

# ---------------------------------------------------------------- 5 个脚本
for fn in ("auto_fix.py", "error_analyzer.py", "error_logger.py",
           "knowledge_base.py", "self_review.py"):
    p = os.path.join(ROOT, "auto-error-recovery", "scripts", fn)
    patch(p, [("auto-error-recovery %s " % OLD_VER,
               "auto-error-recovery %s " % NEW_VER, 1)])

print("升版补齐完成")
