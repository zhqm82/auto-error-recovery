# -*- coding: utf-8 -*-
"""`58a` 扩展的反向证明：在 auto_fix.py 注段塞回「包版本为 1.9.10」→ 58a 应转红。

纪律：注入后**立即**还原并校验 md5（不能把还原留到脚本末尾）。
"""
import hashlib
import io
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SK = os.path.join(os.path.abspath(os.path.join(HERE, "..")), "auto-error-recovery")
P = os.path.join(SK, "scripts", "auto_fix.py")

raw = open(P, "rb").read()
BASE = hashlib.md5(raw).hexdigest()


def run_suite():
    r = subprocess.run([sys.executable, "test/run_all.py"], cwd=SK,
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    fails = [ln for ln in r.stdout.splitlines() if ln.startswith("[FAIL]")]
    summary = [ln for ln in r.stdout.splitlines() if ln.startswith("====")]
    return fails, (summary[-1] if summary else "(无汇总)")


s = raw.decode("utf-8")
OLD = "包版本以本文件首行的 `auto-error-recovery <版本>` 标注为准"
NEW = "包版本为 1.9.10"
assert s.count(OLD) == 1, "锚点命中 %d" % s.count(OLD)
open(P, "wb").write(s.replace(OLD, NEW, 1).encode("utf-8"))
assert hashlib.md5(open(P, "rb").read()).hexdigest() != BASE
print("[1/2] 已注入 `包版本为 1.9.10`，跑套件 …", flush=True)

fails_a, sum_a = run_suite()
hit = [f for f in fails_a if "58a" in f]
print("      套件: %s" % sum_a)
print("      58a 转红: %s" % ("是 ✓" if hit else "**否 ✗**"))
for f in hit:
    print("        %s" % f[:160])

open(P, "wb").write(raw)
same = hashlib.md5(open(P, "rb").read()).hexdigest() == BASE
print("\n      立即还原，md5 一致: %s" % ("是 ✓" if same else "**否 ✗**"))

print("[2/2] 还原后跑套件（应 597/597）…", flush=True)
fails_b, sum_b = run_suite()
print("      套件: %s" % sum_b)
print("      失败项: %s" % (fails_b or "无 ✓"))

ok = bool(hit) and same and not fails_b and "597/597" in sum_b
print("\n>>> " + ("✅ 反向证明成立：注入转红、还原全绿、md5 无损"
                  if ok else "❌ 失败"))
sys.exit(0 if ok else 1)
