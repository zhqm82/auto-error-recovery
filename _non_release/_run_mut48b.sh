#!/usr/bin/env bash
set -u
ROOT="/c/Users/steven/Desktop/auto-error-recovery"; SKILL="$ROOT/auto-error-recovery"
OUT="$ROOT/_non_release/_mut48_results_rerun.txt"; : > "$OUT"
echo "=== v1.9.5 返工后重跑 M33 / M36（各须点亮**正确的那把锁**）===" | tee -a "$OUT"
for M in M33 M36; do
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
       "auto-error-recovery/test/run_all.py": "4ecae3e71a28a98883e7d623aee006a0"}
ok = True
for p, w in exp.items():
    g = hashlib.md5(open(p, "rb").read()).hexdigest()
    ok &= (g == w)
    print("%-46s %s %s" % (p, g, "OK" if g == w else "MISMATCH"))
print(">>> 全部还原：%s" % ("✅" if ok else "❌"))
PY
echo DONE
