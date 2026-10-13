#!/usr/bin/env bash
# v1.9.1 锁修复的反向证明驱动：逐个变异 → 跑全套件 → 记录转红项 → 还原 → 校验 md5。
# 每个变异跑完整套件（约 100s），6 个变异约 10 分钟。
set -u
ROOT="/c/Users/steven/Desktop/auto-error-recovery"
SKILL="$ROOT/auto-error-recovery"
OUT="$ROOT/_non_release/_mut43_results.txt"
BASELINE_COMMON="581632e8e5b8b89a69d91db361a283dc"
BASELINE_RUNALL="734d82eb243ef8405c9bb23d69b231e4"
BASELINE_STRESS="3a44e11251ad2407efedd6a6a96678f3"

: > "$OUT"
echo "=== v1.9.1 反向证明：6 个变异 × 全套件 ===" | tee -a "$OUT"

for M in M1 M2 M3 M4 M5 M6; do
  echo "" | tee -a "$OUT"
  echo "########## $M ##########" | tee -a "$OUT"
  cd "$ROOT" || exit 1
  python _non_release/_mut43.py --mut "$M" 2>&1 | tee -a "$OUT"

  cd "$SKILL" || exit 1
  SUITE=$(python test/run_all.py 2>&1)
  echo "$SUITE" | grep -E "^\[FAIL\] 43|^==== " | tee -a "$OUT"

  cd "$ROOT" || exit 1
  python _non_release/_mut43.py --restore 2>&1 | tee -a "$OUT"
done

echo "" | tee -a "$OUT"
echo "=== 还原后 md5 校验 ===" | tee -a "$OUT"
python - <<'PY' 2>&1 | tee -a "$OUT"
import hashlib
exp = {
 "auto-error-recovery/scripts/common.py": "581632e8e5b8b89a69d91db361a283dc",
 "auto-error-recovery/test/run_all.py": "734d82eb243ef8405c9bb23d69b231e4",
 "auto-error-recovery/test/stress_concurrency.py": "3a44e11251ad2407efedd6a6a96678f3",
}
import os
os.chdir(r"C:\Users\steven\Desktop\auto-error-recovery")
allok = True
for p, want in exp.items():
    got = hashlib.md5(open(p, "rb").read()).hexdigest()
    ok = got == want
    allok &= ok
    print("%-52s %s %s" % (p, got, "OK" if ok else "MISMATCH(want %s)" % want))
print(">>> 全部还原：%s" % ("✅ 是" if allok else "❌ 否"))
PY
echo "DONE"
