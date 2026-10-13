# -*- coding: utf-8 -*-
"""Batch A-b：移除 AST 级实测的死导入（3 个 argparse + 1 个 error_log_path）。

⚠️ 保留 `knowledge_base.tokenize` / `_tokenize_cached` —— 前者被套件断言 20a
   以 `_kb20.tokenize.__module__ == "common"` 直接依赖（对象同一性检查），
   后者由 20i 的 reload 场景引用；二者是**刻意的重导出**，不是冗余。
"""
import io
import os

S = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..",
                 "auto-error-recovery", "scripts")


def read(p):
    with io.open(p, encoding="utf-8", newline="") as f:
        raw = f.read()
    assert "\r\n" not in raw, "%s 应为 LF" % p
    return raw


def write(p, s):
    with io.open(p, "w", encoding="utf-8", newline="") as f:
        f.write(s)


def sub(s, old, new, label, count=1):
    n = s.count(old)
    assert n == count, "[%s] 锚点命中 %d，期望 %d" % (label, n, count)
    return s.replace(old, new, count)


for f in ("error_logger.py", "knowledge_base.py", "self_review.py"):
    P = os.path.join(S, f)
    s = read(P)
    s = sub(s, "import argparse\n", "", f + ": drop dead argparse")
    write(P, s)
    print("✓ %s：移除死导入 import argparse" % f)

P = os.path.join(S, "self_review.py")
s = read(P)
s = sub(s, "    CST,\n    error_log_path,\n    kb_path,", "    CST,\n    kb_path,",
        "sr: drop dead error_log_path")
write(P, s)
print("✓ self_review.py：移除死导入 error_log_path")

print("\nBatch A-b 完成。")
