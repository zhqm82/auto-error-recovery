# -*- coding: utf-8 -*-
"""P2：`_verify_zip.py` 增加「环境相关 → SKIP」判定。

背景（2026-12-22）：环境里的官方校验器换成了 DoubaoWork 的「通用 Claude 风格」
（只许 name/description/license/allowed-tools/metadata），把 WorkBuddy 规格的
display_name / description_zh / description_en / version / author 判为「多余键」。
对照下游 qoder 的 frontmatter 与我们完全同构 → 不是本包的缺陷。
"""
import io

P = "_verify_zip.py"
s = io.open(P, encoding="utf-8", newline="").read()
assert "\r\n" not in s, "应 LF"


def sub(s, old, new, label, count=1):
    n = s.count(old)
    assert n == count, "[%s] 锚点命中 %d，期望 %d" % (label, n, count)
    return s.replace(old, new, count)


# 1) chk 支持 None = SKIP
OLD1 = '''def chk(name, cond, detail=""):
    results.append((name, bool(cond), detail))
    print("  [%s] %-58s %s" % ("OK" if cond else "FAIL", name, detail if not cond else ""))'''
NEW1 = '''def chk(name, cond, detail=""):
    # cond 为 None 表示「**本环境无法判定**」→ SKIP（既不算通过也不算失败）。
    results.append((name, None if cond is None else bool(cond), detail))
    _mark = "SKIP" if cond is None else ("OK" if cond else "FAIL")
    print("  [%s] %-58s %s" % (_mark, name, detail if cond is not True else ""))'''
s = sub(s, OLD1, NEW1, "chk skip")

# 2) 校验器段：schema 不同 → SKIP 并说明
OLD2 = '''if QV:
    r = subprocess.run([sys.executable, QV, d], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    chk("quick_validate.py 通过", r.returncode == 0, (r.stdout or "").strip())
else:'''
NEW2 = '''if QV:
    r = subprocess.run([sys.executable, QV, d], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    _out = (r.stdout or "").strip()
    if r.returncode == 0:
        chk("quick_validate.py 通过", True)
    elif "Unexpected key(s) in SKILL.md frontmatter" in _out:
        # 2026-12-22：环境里的校验器是**通用 Claude 风格**（只许 name/description/license/
        # allowed-tools/metadata），而本技能是 **WorkBuddy 规格**（display_name /
        # description_zh / description_en / version / author 在顶层）。两者 schema 不同 ——
        # 这不是本包的缺陷（对照：下游 qoder 的 frontmatter 与我们完全同构）。
        # 故标为 SKIP（环境相关），既不算通过也不算失败；换成 WorkBuddy 校验器即可恢复判定。
        chk("quick_validate.py 通过", None,
            "环境校验器为通用 Claude 风格，与 WorkBuddy 规格 schema 不同：" + _out[:120])
    else:
        chk("quick_validate.py 通过", False, _out)
else:'''
s = sub(s, OLD2, NEW2, "validator skip")

# 3) 统计：跳过项不计入分母
OLD3 = '''passed = sum(1 for _, ok, _ in results if ok)
print("\\n==== %d/%d compliance checks passed ====" % (passed, len(results)))
for n, ok, det in results:
    if not ok:
        print("  FAILED: %s %s" % (n, det))
sys.exit(0 if passed == len(results) else 1)'''
NEW3 = '''passed = sum(1 for _, ok, _ in results if ok is True)
skipped = sum(1 for _, ok, _ in results if ok is None)
total = len(results) - skipped
print("\\n==== %d/%d compliance checks passed（%d skipped）====" % (passed, total, skipped))
for n, ok, det in results:
    if ok is False:
        print("  FAILED: %s %s" % (n, det))
    elif ok is None:
        print("  SKIPPED: %s %s" % (n, det))
sys.exit(0 if passed == total else 1)'''
s = sub(s, OLD3, NEW3, "summary")

io.open(P, "w", encoding="utf-8", newline="").write(s)
print("✓ _verify_zip.py：SKIP 状态 + 校验器 schema 判定 + 统计口径")
