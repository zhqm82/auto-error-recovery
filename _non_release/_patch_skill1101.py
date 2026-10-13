# -*- coding: utf-8 -*-
"""SKILL.md：在数据存储段补一句「读文件编码」说明（CRLF）。"""
import io

P = "auto-error-recovery/SKILL.md"
with io.open(P, "rb") as f:
    raw = f.read()
crlf = raw.count(b"\r\n") > 0 and (raw.count(b"\n") - raw.count(b"\r\n")) == 0
assert crlf, "SKILL.md 应为纯 CRLF"
s = raw.decode("utf-8").replace("\r\n", "\n")
before = len(s)

ANCHOR = "可用环境变量 `AER_DATA_DIR` 覆盖位置（便于测试隔离或自定义）。\n"
NEW = (ANCHOR +
       "\n"
       "> **读数据文件的编码**：一律按 `utf-8-sig` 读取 —— 因此即使数据文件带 BOM"
       "（Windows 记事本「另存为 UTF-8」的默认行为），也能被正确解析；"
       "本工具**自己写出时不含 BOM**。\n")

n = s.count(ANCHOR)
assert n == 1, "锚点命中 %d（应 1）" % n
s = s.replace(ANCHOR, NEW, 1)

after = len(s)
assert 0 < after - before < 600, "净变化越界：%d" % (after - before)
with io.open(P, "wb") as f:
    f.write(s.replace("\n", "\r\n").encode("utf-8"))

b = open(P, "rb").read()
c = b.count(b"\r\n"); l = b.count(b"\n") - c
print("SKILL.md: %d -> %d (%+d)  CRLF=%d LFonly=%d %s"
      % (before, after, after - before, c, l, "OK" if c > 0 and l == 0 else "MIXED"))
