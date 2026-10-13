# -*- coding: utf-8 -*-
"""把 57a-57d 断言块插入 test/run_all.py（CRLF 文件：归一化匹配、写回还原）。"""
import io
import os

T = "auto-error-recovery/test/run_all.py"
BLOCK = "_non_release/_a2_block.txt"

with io.open(T, "rb") as f:
    raw = f.read()
crlf = raw.count(b"\r\n") > 0 and (raw.count(b"\n") - raw.count(b"\r\n")) == 0
assert crlf, "run_all.py 应为纯 CRLF"
s = raw.decode("utf-8").replace("\r\n", "\n")
before = len(s)

with io.open(BLOCK, "r", encoding="utf-8", newline="") as f:
    block = f.read()
assert "\r\n" not in block, "块文件应为 LF"
assert block.endswith("\n"), "块文件应以换行结尾"

ANCHOR = ("                os.environ[\"AER_DATA_DIR\"] = _envbak37\n"
          "\n"
          "        # ---------------- v1.8.1：写路径的 Unicode**Encode**Error（AST 扫描找到的）----------------\n")
NEW = ("                os.environ[\"AER_DATA_DIR\"] = _envbak37\n"
       "\n"
       + block + "\n"
       "        # ---------------- v1.8.1：写路径的 Unicode**Encode**Error（AST 扫描找到的）----------------\n")

n = s.count(ANCHOR)
assert n == 1, "锚点命中 %d（应 1）" % n
s = s.replace(ANCHOR, NEW, 1)

after = len(s)
delta = after - before
assert 0 < delta < 6000, "净变化越界：%d" % delta

out = s.replace("\n", "\r\n")
with io.open(T, "wb") as f:
    f.write(out.encode("utf-8"))

# 复核
b = open(T, "rb").read()
c = b.count(b"\r\n"); l = b.count(b"\n") - c
print("run_all.py: %d -> %d (%+d)  CRLF=%d LFonly=%d %s"
      % (before, after, delta, c, l, "OK" if c > 0 and l == 0 else "MIXED"))
import ast as _a
_a.parse(b.decode("utf-8"))
print("语法 OK")
