"""v1.9.10 补丁（续）：套件自身对「读出口返回非 dict」不设防 → 中断而非报告。

背景：M77（把 `read_records` 的非对象行过滤去掉）本应点亮 `55a`，
但套件在断言 30c 中途抛 `AttributeError: 'str' object has no attribute 'get'`
**整个中断**（不打印汇总行）→ 那次变异的读数完全不可用。

**套件必须能报告失败，而不是中断** —— 本补丁把仅有的两处
「对读出口元素裸调 `.get()`」改为容忍非 dict。
"""
import os

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
P = os.path.join(ROOT, "auto-error-recovery", "test", "run_all.py")

raw = open(P, "rb").read().decode("utf-8")
crlf = raw.count("\r\n") > 0
s = raw.replace("\r\n", "\n")

SUBS = [
    ('''            check("30c valid records are NOT dropped by the dirty-line filter",
                  any(r.get("id") == _good30.get("id") for r in _after30),
                  f"total={len(_after30)} want_id={_good30.get('id')}")''',
     '''            # ⚠️ 必须容忍非 dict 元素。本断言的职责是「**报告**好记录是否还在」，
            # 而不是「假定读出口一定只返回 dict」。此前直接 `r.get(...)` ——
            # 当 `read_records` 的非对象过滤被破坏时，套件**在断言中途抛异常、
            # 整个中断**（连汇总行都不打印），于是那一次变异的读数**完全不可用**。
            # **套件必须能报告失败，而不是中断**（v1.9.10 实测踩到）。
            check("30c valid records are NOT dropped by the dirty-line filter",
                  any(isinstance(r, dict) and r.get("id") == _good30.get("id")
                      for r in _after30),
                  f"total={len(_after30)} want_id={_good30.get('id')}")'''),
    ('''            check("31f a non-UTF-8 line is skipped while good lines still load",
                  _ok31 and len(_recs31) == _before31
                  and any(r.get("message") == "good record survives" for r in _recs31),''',
     '''            # 同上：容忍非 dict 元素，让套件「报告」而不是「中断」。
            check("31f a non-UTF-8 line is skipped while good lines still load",
                  _ok31 and len(_recs31) == _before31
                  and any(isinstance(r, dict) and r.get("message") == "good record survives"
                          for r in _recs31),'''),
]

for i, (old, new) in enumerate(SUBS):
    n = s.count(old)
    assert n == 1, "sub#%d anchor = %d" % (i, n)
    s = s.replace(old, new, 1)

open(P, "wb").write((s.replace("\n", "\r\n") if crlf else s).encode("utf-8"))
print("套件两处已加固（crlf=%s）" % crlf)
