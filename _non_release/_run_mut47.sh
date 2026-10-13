#!/usr/bin/env bash
set -u
ROOT="/c/Users/steven/Desktop/auto-error-recovery"; SKILL="$ROOT/auto-error-recovery"
OUT="$ROOT/_non_release/_mut47_results.txt"; : > "$OUT"
echo "=== v1.9.4 反向证明：8 变异 × 全套件 ===" | tee -a "$OUT"
for M in M24 M25 M26 M27 M28 M29 M30 M31; do
  echo "" | tee -a "$OUT"; echo "########## $M ##########" | tee -a "$OUT"
  cd "$ROOT" && python _non_release/_mut47.py --mut "$M" 2>&1 | tee -a "$OUT"
  cd "$SKILL" && python test/run_all.py 2>&1 | grep -E "^\[FAIL\] 47|^==== " | tee -a "$OUT"
  cd "$ROOT" && python _non_release/_mut47.py --restore 2>&1 | tee -a "$OUT"
done
echo "" | tee -a "$OUT"; echo "=== 还原校验 ===" | tee -a "$OUT"
cd "$ROOT" && python - <<'PY' 2>&1 | tee -a "$OUT"
import hashlib, os
os.chdir(r"C:/Users/steven/Desktop/auto-error-recovery")
exp = {"auto-error-recovery/scripts/common.py": "4718ede40ab6fefce14529b78d68f498",
       "auto-error-recovery/scripts/error_logger.py": "7ba3e497f2a9f83a227680413c322685",
       "auto-error-recovery/scripts/error_analyzer.py": "4a5b54797918454ed5f37c4d09480743",
       "auto-error-recovery/scripts/self_review.py": "bee98124a4e986fb1a71ad46e88f883a",
       "auto-error-recovery/test/run_all.py": "d01b7e9c3aa9d997f6926c513b6ffdd1"}
ok = True
for p, w in exp.items():
    g = hashlib.md5(open(p, "rb").read()).hexdigest()
    ok &= (g == w)
    print("%-48s %s %s" % (p, g, "OK" if g == w else "MISMATCH"))
print(">>> 全部还原：%s" % ("✅" if ok else "❌"))
PY
echo DONE
