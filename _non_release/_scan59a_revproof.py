# -*- coding: utf-8 -*-
"""`59a` 探测器的反向证明：注入第 8 处样板，确认判据转红且可无损还原。

⚠️ 必须写成文件执行 —— 直接 heredoc 会把替换文本里的 `\\n` 破坏成字面 `/n`，
   产出的 self_review.py 直接 SyntaxError，读数完全无效（本轮已实测踩中）。
"""
import hashlib
import subprocess
import sys

P = "auto-error-recovery/scripts/self_review.py"
raw = open(P, "rb").read()
base = hashlib.md5(raw).hexdigest()
s = raw.decode("utf-8")

OLD = 'def _custom_rules_module():\n    """动态取得 error_analyzer'
NEW = ("def _custom_rules_module():\n"
       "    import sys as _sys\n"
       "    _d = os.path.dirname(os.path.abspath(__file__))\n"
       "    if _d not in _sys.path:\n"
       "        _sys.path.insert(0, _d)\n"
       '    """动态取得 error_analyzer')
assert s.count(OLD) == 1, "锚点命中 %d" % s.count(OLD)

open(P, "wb").write(s.replace(OLD, NEW, 1).encode("utf-8"))
injected = open(P, "rb").read()
assert hashlib.md5(injected).hexdigest() != base, "注入未生效"
print("  已注入第 8 处样板（md5 已变）")

r = subprocess.run([sys.executable, "_non_release/_scan59a.py"],
                   capture_output=True, text=True, encoding="utf-8")
print("  rc     =", r.returncode)
print("  stdout =", r.stdout.strip().replace("\n", " | "))
if r.stderr.strip():
    print("  stderr =", r.stderr.strip()[:200])
red = (r.returncode == 1 and "FAIL" in r.stdout and not r.stderr.strip())
print("  判据转红且非崩溃:", red)

open(P, "wb").write(raw)
same = hashlib.md5(open(P, "rb").read()).hexdigest() == base
print("  还原 md5 一致:", same)
print(">>>", "✅ 反向证明成立" if (red and same) else "❌ 失败")
sys.exit(0 if (red and same) else 1)
