# -*- coding: utf-8 -*-
"""修 _mut53.py：M56 里两处 `'    try:\\n',` 的尾部逗号多余（把隐式拼接拆成了两个元素）。"""
BS = chr(92)
NL = chr(10)
p = "_non_release/_mut53.py"
lines = open(p, encoding="utf-8").read().split(NL)
bad = "        '    try:" + BS + "n',"
good = "        '    try:" + BS + "n'"
n = 0
for idx, ln in enumerate(lines):
    if ln == bad:
        lines[idx] = good
        n += 1
print("去逗号:", n, "处")
assert n == 2, "n = %d" % n
open(p, "w", encoding="utf-8").write(NL.join(lines))
print("done")
