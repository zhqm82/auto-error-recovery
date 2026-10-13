#!/usr/bin/env bash
set -u
ROOT="/c/Users/steven/Desktop/auto-error-recovery"; SKILL="$ROOT/auto-error-recovery"
OUT="$ROOT/_non_release/_mut48_results.txt"; : > "$OUT"
echo "=== v1.9.5 反向证明：9 变异 × 全套件 ===" | tee -a "$OUT"
for M in M32 M33 M34 M35 M36 M37 M38 M39 M40; do
  echo "" | tee -a "$OUT"; echo "########## $M ##########" | tee -a "$OUT"
  cd "$ROOT" && python _non_release/_mut48.py --mut "$M" 2>&1 | tee -a "$OUT"
  cd "$SKILL" && python test/run_all.py 2>&1 | grep -E "^\[FAIL\] (48|49|50)|^==== " | tee -a "$OUT"
  cd "$ROOT" && python _non_release/_mut48.py --restore 2>&1 | tee -a "$OUT"
done
echo "" | tee -a "$OUT"; echo "=== 还原校验 ===" | tee -a "$OUT"
cd "$ROOT" && python - <<'PY' 2>&1 | tee -a "$OUT"
import hashlib, os
os.chdir(r"C:/Users/steven/Desktop/auto-error-recovery")
exp = {"auto-error-recovery/scripts/common.py": "ed5f15078459a3bf9cea7963239b9e44",
       "auto-error-recovery/scripts/error_logger.py": "f0c8c7e0d7a9166b819eb2a0d5fd827e",
       "auto-error-recovery/scripts/self_review.py": "7f92c414bcb75ae70357e6a9b3f56c49",
       "auto-error-recovery/test/run_all.py": "00fd16e1f4bcbd8e8ead7177b1dd5ffb"}
ok = True
for p, w in exp.items():
    g = hashlib.md5(open(p, "rb").read()).hexdigest()
    ok &= (g == w)
    print("%-48s %s %s" % (p, g, "OK" if g == w else "MISMATCH"))
print(">>> 全部还原：%s" % ("✅" if ok else "❌"))
PY
echo DONE
