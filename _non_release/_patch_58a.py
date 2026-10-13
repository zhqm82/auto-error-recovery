# -*- coding: utf-8 -*-
"""把 58a 断言插入 test/run_all.py（CRLF 文件；锚在 57d 之后）。"""
import io
import ast as _a

T = "auto-error-recovery/test/run_all.py"
BLOCK = "_non_release/_a2_block_58a.txt"

with io.open(T, "rb") as f:
    raw = f.read()
assert raw.count(b"\r\n") > 0 and (raw.count(b"\n") - raw.count(b"\r\n")) == 0
s = raw.decode("utf-8").replace("\r\n", "\n")
before = len(s)

with io.open(BLOCK, "r", encoding="utf-8", newline="") as f:
    block = f.read()
assert "\r\n" not in block and block.endswith("\n")

ANCHOR = ('        check("57d no file-read decode uses bare utf-8 '
          '(all go through FILE_TEXT_ENCODING)",\n'
          '              not _bad57d, str(_bad57d[:4]))\n')
n = s.count(ANCHOR)
assert n == 1, "锚点命中 %d（应 1）" % n
s = s.replace(ANCHOR, ANCHOR + "\n" + block, 1)

after = len(s)
delta = after - before
assert 0 < delta < 3000, "净变化越界：%d" % delta

with io.open(T, "wb") as f:
    f.write(s.replace("\n", "\r\n").encode("utf-8"))

b = open(T, "rb").read()
c = b.count(b"\r\n"); l = b.count(b"\n") - c
_a.parse(b.decode("utf-8"))
print("run_all.py: %d -> %d (%+d)  CRLF=%d LFonly=%d 语法 OK"
      % (before, after, delta, c, l))
