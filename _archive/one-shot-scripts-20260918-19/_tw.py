# -*- coding: utf-8 -*-
"""手工验证 aer_wrap.py 的三个场景（临时数据目录，不碰真实数据）。"""
import json
import os
import subprocess
import sys
import tempfile

SK = r"C:\Users\steven\.workbuddy\skills\auto-error-recovery\scripts"
PY = sys.executable
TMP = tempfile.mkdtemp(prefix="aer_wrap_probe_")


def run(args):
    env = dict(os.environ)
    env["AER_DATA_DIR"] = TMP
    return subprocess.run([PY, os.path.join(SK, "aer_wrap.py")] + args,
                          capture_output=True, text=True, encoding="utf-8",
                          errors="replace", env=env)


def nlines():
    p = os.path.join(TMP, "errors.jsonl")
    if not os.path.exists(p):
        return 0
    with open(p, encoding="utf-8") as f:
        return sum(1 for ln in f if ln.strip())


print("TMP =", TMP)
print()

# 场景 1：成功命令 → 退出码 0，不记录
r = run(["--type", "code_error", "--", PY, "-c", "print('hello-from-wrapped-cmd')"])
print("[1] 成功命令")
print("    returncode =", r.returncode, "(期望 0)")
print("    stdout     =", repr((r.stdout or "").strip()))
print("    记录数     =", nlines(), "(期望 0)")
print()

# 场景 2：失败命令 → 退出码透传，且记录
r = run(["--type", "code_error", "--tool", "python", "--auto-cause", "--",
         PY, "-c", "raise ValueError('boom-from-wrap')"])
print("[2] 失败命令")
print("    returncode =", r.returncode, "(期望 1)")
print("    stderr 含 id:", "[aer_wrap] 错误已自动记录" in (r.stderr or ""))
for ln in (r.stderr or "").splitlines():
    if "[aer_wrap]" in ln:
        print("      ", ln.strip())
print("    记录数     =", nlines(), "(期望 1)")
try:
    rec = json.loads([l for l in open(os.path.join(TMP, "errors.jsonl"), encoding="utf-8") if l.strip()][-1])
    print("    记录 command =", rec.get("command"))
    print("    记录 root_cause =", rec.get("root_cause"), "| severity =", rec.get("severity"))
except Exception as e:
    print("    读取记录失败:", e)
print()

# 场景 3：--no-log → 失败但不记录
before = nlines()
r = run(["--type", "code_error", "--no-log", "--", PY, "-c", "import sys; sys.exit(7)"])
print("[3] --no-log 失败命令")
print("    returncode =", r.returncode, "(期望 7)")
print("    stderr 含记录提示:", "[aer_wrap] 错误已自动记录" in (r.stderr or ""), "(期望 False)")
print("    记录数     =", nlines(), "(期望 %d，不变)" % before)
print()

# 场景 4：命令不存在 → 127
r = run(["--type", "tool_error", "--no-log", "--", "definitely-not-a-real-cmd-xyz"])
print("[4] 命令不存在")
print("    returncode =", r.returncode, "(期望 127)")
print("    stderr     =", repr((r.stderr or "").strip()[:80]))
