# -*- coding: utf-8 -*-
"""把 57 断言块**换成 v2**（独立数据目录 + 容错清理）——CRLF 文件。"""
import io

T = "auto-error-recovery/test/run_all.py"
BLOCK = "_non_release/_a2_block_v2.txt"

with io.open(T, "rb") as f:
    raw = f.read()
crlf = raw.count(b"\r\n") > 0 and (raw.count(b"\n") - raw.count(b"\r\n")) == 0
assert crlf, "run_all.py 应为纯 CRLF"
s = raw.decode("utf-8").replace("\r\n", "\n")
before = len(s)

with io.open(BLOCK, "r", encoding="utf-8", newline="") as f:
    block = f.read()
assert "\r\n" not in block and block.endswith("\n")

START = "                os.environ[\"AER_DATA_DIR\"] = _envbak37\n\n"
END = "        # ---------------- v1.8.1：写路径的 Unicode**Encode**Error（AST 扫描找到的）----------------\n"

i = s.find(START)
assert i >= 0, "起点锚点未命中"
i2 = i + len(START)
j = s.find(END, i2)
assert j > i2, "终点锚点未命中"

old_region = s[i2:j]
assert "57a-57d【v1.10.1" in old_region, "待替换区间不含 57 块"

s = s[:i2] + block + "\n" + s[j:]
after = len(s)
delta = after - before
assert -4000 < delta < 4000, "净变化越界：%d" % delta

with io.open(T, "wb") as f:
    f.write(s.replace("\n", "\r\n").encode("utf-8"))

b = open(T, "rb").read()
c = b.count(b"\r\n"); l = b.count(b"\n") - c
import ast as _a
_a.parse(b.decode("utf-8"))
print("run_all.py: %d -> %d (%+d)  CRLF=%d LFonly=%d 语法 OK"
      % (before, after, delta, c, l))
