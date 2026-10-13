# -*- coding: utf-8 -*-
"""C2 补充：更新 37d/37e 的注释，说明载体表已删（v1.9.6）。

它们**保留**（递归扫下仍绿，是「常见位置」的正向锁），
但注释必须说清「**表外位置**由 51a/51c 守护」——否则后来者会以为这一组已覆盖全部位置。
"""
import os

P = os.path.join("auto-error-recovery", "test", "run_all.py")
raw = open(P, "rb").read().decode("utf-8")
crlf = raw.count("\r\n") > 0
s = raw.replace("\r\n", "\n")

# ---- 37d：在硬写清单之前追加「表已删」的说明
OLD_37D = ('            # \u4fee\u6cd5\u540c\u4e0a\uff1a\u9010\u5b57\u6bb5\u70b9\u4eae + **\u6e05\u5355\u5728\u6d4b\u8bd5\u91cc\u786c\u5199**\u3002\n'
           '            _CARRIERS37D = ("id", "pattern", "fix", "error_type", "stale_reason", "tags")')
NEW_37D = ('            # \u4fee\u6cd5\u540c\u4e0a\uff1a\u9010\u5b57\u6bb5\u70b9\u4eae + **\u6e05\u5355\u5728\u6d4b\u8bd5\u91cc\u786c\u5199**\u3002\n'
           '            #\n'
           '            # \u26a0\ufe0f **v1.9.6 \u8d77\u672c\u6761\u7684\u5b9a\u4f4d\u5df2\u53d8**\uff1a`KB_ENTRY_TEXT_CARRIERS` \u5df2\u5220\n'
           '            #\uff08\u5224\u636e\u6539\u6574\u6761\u9012\u5f52\u626b\uff0c\u89c1 `common.scan_replacement_chars`\uff09\u3002\n'
           '            # \u672c\u6761**\u4fdd\u7559**\uff0c\u4f5c\u4e3a\u300c**\u5e38\u89c1\u8f7d\u4f53\u4f4d\u7f6e**\u300d\u7684\u6b63\u5411\u9501\uff08\u5b83\u5728\u9012\u5f52\u626b\u4e0b\u4ecd\u7eff\uff09\u3002\n'
           '            # \u4f46\u5b83**\u4e0d\u80fd\u8bc1\u660e\u300c\u8868\u5916\u4f4d\u7f6e\u4e5f\u88ab\u6570\u5230\u300d**\uff08\u65e7\u5224\u636e\u5728\u672c\u6761\u4e0a\u7167\u6837\u5168\u7eff\uff09\u2014\u2014\n'
           '            # \u90a3\u4e00\u804c\u8d23\u5728 **51c**\uff08\u77e5\u8bc6\u5e93\u4fa7\u8868\u5916\u4f4d\u7f6e\uff09\u3002\n'
           '            _CARRIERS37D = ("id", "pattern", "fix", "error_type", "stale_reason", "tags")')
assert s.count(OLD_37D) == 1, "37d anchor = %d" % s.count(OLD_37D)
s = s.replace(OLD_37D, NEW_37D, 1)

# ---- 37e：在硬写清单之前追加同一说明
OLD_37E = ('            _CARRIERS37E = ("message", "context", "command", "evidence", "resolution",\n'
           '                            "reflection", "tool", "project", "task", "fingerprint", "type")')
NEW_37E = ('            #\n'
           '            # \u26a0\ufe0f **v1.9.6 \u8d77\u672c\u6761\u7684\u5b9a\u4f4d\u5df2\u53d8**\uff1a`RECORD_TEXT_CARRIERS` \u5df2\u5220\n'
           '            #\uff08\u5224\u636e\u6539\u6574\u6761\u9012\u5f52\u626b\uff09\u3002\u672c\u6761**\u4fdd\u7559**\u4f5c\u4e3a\u300c\u5e38\u89c1\u8f7d\u4f53\u4f4d\u7f6e\u300d\u7684\u6b63\u5411\u9501\u3002\n'
           '            # \u5b83\u7684\u540d\u5b57\u8bf4\u7684\u662f\u300c**\u65e7\u8868\u91cc\u7684\u6bcf\u4e00\u9879**\u90fd\u88ab\u70b9\u4eae\u300d\uff0c\n'
           '            # **\u4e0d\u662f**\u300c\u4efb\u4f55\u4f4d\u7f6e\u7684\u635f\u5931\u90fd\u88ab\u6293\u5230\u300d\u2014\u2014\u540e\u8005\u662f **51a**\u3002\n'
           '            _CARRIERS37E = ("message", "context", "command", "evidence", "resolution",\n'
           '                            "reflection", "tool", "project", "task", "fingerprint", "type")')
assert s.count(OLD_37E) == 1, "37e anchor = %d" % s.count(OLD_37E)
s = s.replace(OLD_37E, NEW_37E, 1)

open(P, "wb").write((s.replace("\n", "\r\n") if crlf else s).encode("utf-8"))
print("37d/37e \u6ce8\u91ca\u5df2\u66f4\u65b0 (crlf=%s)" % crlf)
