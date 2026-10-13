# -*- coding: utf-8 -*-
"""verification-discipline：升 version → 1.2.0 + 补触发短语（让新纪律可被发现）。"""
import io
import os

P = os.path.expanduser("~/.workbuddy-ai/skills/verification-discipline/SKILL.md")
with io.open(P, "r", encoding="utf-8", newline="") as f:
    s = f.read()
crlf = "\r\n" in s
t = s.replace("\r\n", "\n")


def rep(old, new, label, expect=1):
    global t
    n = t.count(old)
    assert n == expect, "[%s] 命中 %d（应 %d）" % (label, n, expect)
    t = t.replace(old, new, 1)


# ① version
rep("version: 1.1.9\n", "version: 1.2.0\n", "version")

# ② 中文触发短语（description 与 description_zh 各一份）
ZH_OLD = "「这个断言是不是过度收紧」时触发。"
ZH_NEW = ("「这个断言是不是过度收紧」"
          "「工具改了一半 / 批量操作中途失败留下半改状态」"
          "「扫描漏了哪一类载体」「版本号对不上」时触发。")
n = t.count(ZH_OLD)
assert n == 2, "中文触发短语命中 %d（应 2）" % n
t = t.replace(ZH_OLD, ZH_NEW)

# ③ 英文触发短语
EN_OLD = "or 'is this assertion over-tightened'."
EN_NEW = ("or 'is this assertion over-tightened', 'the tool left a half-applied state', "
          "'the batch edit failed midway', 'which kind of carrier did the scan miss', "
          "'the version numbers do not match'.")
rep(EN_OLD, EN_NEW, "en-triggers")

out = t.replace("\n", "\r\n") if crlf else t
with io.open(P, "w", encoding="utf-8", newline="") as f:
    f.write(out)
print("SKILL.md 已更新  version=1.2.0  EOL=%s" % ("CRLF" if crlf else "LF"))
