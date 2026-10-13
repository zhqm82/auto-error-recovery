# -*- coding: utf-8 -*-
"""`59a` 套件内反向证明：注入第 8 处裸 insert → 套件应转红；还原 → 应 496/496。

⚠️ 注入文本含转义换行，**必须写成文件执行**（heredoc 会把 `\\n` 破坏成字面 `/n`）。
⚠️ 每处注入后**立即**还原并校验 md5（不能把还原留到脚本末尾 —— 被 SIGTERM 杀掉就残留）。
"""
import hashlib
import io
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SK = os.path.join(os.path.abspath(os.path.join(HERE, "..")), "auto-error-recovery")
P = os.path.join(SK, "scripts", "self_review.py")
SUITE = os.path.join(SK, "test", "run_all.py")

raw = open(P, "rb").read()
BASE = hashlib.md5(raw).hexdigest()


def run_suite():
    r = subprocess.run([sys.executable, "test/run_all.py"], cwd=SK,
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    fails = [ln for ln in r.stdout.splitlines() if ln.startswith("[FAIL]")]
    summary = [ln for ln in r.stdout.splitlines() if ln.startswith("====")]
    return fails, (summary[-1] if summary else "(无汇总)")


OLD = 'def _custom_rules_module():\n    """动态取得 error_analyzer'
NEW = ("def _custom_rules_module():\n"
       "    import sys as _sys\n"
       "    _d = os.path.dirname(os.path.abspath(__file__))\n"
       "    if _d not in _sys.path:\n"
       "        _sys.path.insert(0, _d)\n"
       '    """动态取得 error_analyzer')
s = raw.decode("utf-8")
assert s.count(OLD) == 1, "锚点命中 %d" % s.count(OLD)
open(P, "wb").write(s.replace(OLD, NEW, 1).encode("utf-8"))
assert hashlib.md5(open(P, "rb").read()).hexdigest() != BASE, "注入未生效"
print("[1/2] 已注入第 8 处裸 insert（md5 已变），跑套件 …", flush=True)

fails_a, sum_a = run_suite()
hit = [f for f in fails_a if "59a" in f]
print("      套件: %s" % sum_a)
print("      59a 是否转红: %s" % ("是 ✓" if hit else "**否 ✗**"))
for f in fails_a:
    print("        %s" % f[:120])

open(P, "wb").write(raw)
same = hashlib.md5(open(P, "rb").read()).hexdigest() == BASE
print("\n      立即还原，md5 一致: %s" % ("是 ✓" if same else "**否 ✗**"))

print("[2/2] 还原后跑套件（应 496/496）…", flush=True)
fails_b, sum_b = run_suite()
print("      套件: %s" % sum_b)
print("      失败项: %s" % (fails_b or "无 ✓"))

ok = bool(hit) and same and not fails_b and "496/496" in sum_b
print("\n>>> " + ("✅ 反向证明成立：注入转红、还原全绿、md5 无损"
                  if ok else "❌ 失败"))
sys.exit(0 if ok else 1)
