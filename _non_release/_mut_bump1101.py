# -*- coding: utf-8 -*-
"""P4-1 反向证明：把「预检不过即中止」拆掉 → 测试 B 必须转红；还原后 md5 回基线。"""
import hashlib
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUMP = os.path.join(ROOT, "_non_release", "_bump.py")
TEST = os.path.join(ROOT, "_non_release", "_test_bump1101.py")
PY = sys.executable


def md5(p):
    return hashlib.md5(open(p, "rb").read()).hexdigest()


raw = open(BUMP, "rb").read()
base_md5 = hashlib.md5(raw).hexdigest()
s = raw.decode("utf-8")
assert "\r\n" not in s, "_bump.py 应为 LF"

OLD = ('        for e in errors:\n'
       '            print("   - %s" % e)\n'
       '        return 1\n')
NEW = ('        for e in errors:\n'
       '            print("   - %s" % e)\n'
       '        # MUTANT M87: 拆掉「预检不过即中止」→ 落到阶段 2 写盘（模拟半改状态）\n')
n = s.count(OLD)
assert n == 1, "锚点命中 %d（应 1）" % n
s = s.replace(OLD, NEW, 1)
open(BUMP, "wb").write(s.encode("utf-8"))
mut_md5 = md5(BUMP)
assert mut_md5 != base_md5, "变异未生效"
print("已注入 M87；_bump.py md5 %s -> %s" % (base_md5, mut_md5))

p = subprocess.run([PY, "-B", TEST], capture_output=True, text=True, encoding="utf-8")
out = (p.stdout or "") + (p.stderr or "")
# 只看测试 B 那一行
lineB = [ln for ln in out.splitlines() if "测试 B" in ln or ("rc=1（应 1）" in ln)]
print("--- 变异下测试 B 的读数 ---")
for ln in out.splitlines():
    if "测试 B" in ln or "零写入" in ln or "总结：" in ln:
        print("  " + ln.strip())

red_B = ("零写入=False" in out) or ("❌" in out.split("测试 B")[1].split("测试 C")[0])
print("  变异下测试 B 转红 =", red_B, " rc=%d" % p.returncode)

# 还原
open(BUMP, "wb").write(raw)
rest = md5(BUMP)
print("已还原；md5 = %s  %s" % (rest, "OK" if rest == base_md5 else "MISMATCH"))

ok = red_B and p.returncode != 0 and rest == base_md5
print(">>>", "✅ 反向证明成立：拆掉中止 → 测试 B 转红；还原后逐字节回基线"
      if ok else "❌ 反向证明失败")
sys.exit(0 if ok else 1)
