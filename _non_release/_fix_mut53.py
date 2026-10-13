# -*- coding: utf-8 -*-
"""修复 _mut53.py 的两处损坏（heredoc 转义层引入）。按行定位，不依赖斜杠数量。"""
BS = chr(92)
NL = chr(10)
p = "_non_release/_mut53.py"
lines = open(p, encoding="utf-8").read().split(NL)

fix1 = fix2 = 0
for idx, ln in enumerate(lines):
    stripped = ln.strip()
    # ---- 修 1：被破坏的 `'    try:...'`（正常应为 BS + "n" 结尾）
    if stripped.startswith("'    try:") and not stripped.endswith("'    try:" + BS + "n',"):
        print("  修1 原:", repr(ln))
        lines[idx] = "        '    try:" + BS + "n',"
        print("  修1 新:", repr(lines[idx]))
        fix1 += 1
    # ---- 修 2：尾部重复（该行第一个 `"),` 之后还有内容）
    if stripped.startswith(')], "53c", ') and stripped.count('"),') > 1:
        k = ln.index('"),') + 3
        print("  修2 原:", repr(ln[:110]))
        lines[idx] = ln[:k]
        print("  修2 新:", repr(lines[idx]))
        fix2 += 1

# M56 的新代码里**有两处** `'    try:'`（匹配用的 old 一处、新代码一处）——两处都需修。
assert fix1 == 2, "fix1 = %d" % fix1
assert fix2 == 1, "fix2 = %d" % fix2
open(p, "w", encoding="utf-8").write(NL.join(lines))
print("修好：fix1=%d fix2=%d" % (fix1, fix2))
