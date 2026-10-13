# -*- coding: utf-8 -*-
"""反证：把 common.error_log_path 改回「模块级固化」，验证 15c 的「不固化」断言确实会 FAIL。

（旧护栏只检查落点，路径一旦固化它仍是绿的；新护栏必须能抓住固化本身。）
安全约束：改前备份 common.py，跑完立即还原并校验 MD5。
"""
import hashlib
import io
import os
import subprocess

COMMON = r"C:\Users\steven\.workbuddy\skills\auto-error-recovery\scripts\common.py"
TEST = r"C:\Users\steven\.workbuddy\skills\auto-error-recovery\test\run_all.py"
PY = r"C:\Users\steven\.workbuddy\binaries\python\versions\3.13.12\python.exe"


def md5(p):
    return hashlib.md5(io.open(p, "rb").read()).hexdigest()


before = md5(COMMON)
txt = io.open(COMMON, encoding="utf-8").read()

old = '''def error_log_path():
    """errors.jsonl 的完整路径（每次现算，跟随当前 AER_DATA_DIR）。"""
    return os.path.join(data_dir(), "errors.jsonl")'''
if txt.count(old) != 1:
    raise SystemExit("ANCHOR FAIL: count=%d" % txt.count(old))

# 模拟「固化」：把目录在 import 时求值一次，此后不再跟随环境变量
frozen = '''_FROZEN_DIR = data_dir()  # 反证用：模拟模块级固化


def error_log_path():
    """errors.jsonl 的完整路径（反证用：固化版）。"""
    return os.path.join(_FROZEN_DIR, "errors.jsonl")'''
io.open(COMMON, "w", encoding="utf-8", newline="\n").write(txt.replace(old, frozen, 1))

try:
    p = subprocess.run([PY, TEST], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    out = (p.stdout or "") + (p.stderr or "")
    fired = "[FAIL] 15c path resolution is not frozen at import" in out
    summary = [l for l in out.splitlines() if "checks passed" in l]
    print("--- 反证结果 ---")
    print("returncode      :", p.returncode)
    print("不固化断言 FAIL :", fired)
    print(summary[0] if summary else "(no summary)")
    for l in out.splitlines():
        if l.startswith("  FAILED:"):
            print(l)
    print("PROOF:", "PASS（护栏抓住固化，不是装饰）"
          if (p.returncode == 1 and fired) else "FAIL（护栏没起作用）")
finally:
    cur = io.open(COMMON, encoding="utf-8").read()
    io.open(COMMON, "w", encoding="utf-8", newline="\n").write(
        cur.replace(frozen, old, 1))
    print("restored md5 match:", md5(COMMON) == before)
