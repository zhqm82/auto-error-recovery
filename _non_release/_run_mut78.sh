#!/usr/bin/env bash
set -u
ROOT="/c/Users/steven/Desktop/auto-error-recovery"
SKILL="$ROOT/auto-error-recovery"
OUT="$ROOT/_non_release/_mut43_results_M78.txt"
BASE_SR="6cbf8b8bc9a1b4e8a72ec8bdaad571e9"
: > "$OUT"
echo "=== M7/M8 反向证明（轮转点名）===" | tee -a "$OUT"
for M in M7 M8; do
  echo "" | tee -a "$OUT"; echo "########## $M ##########" | tee -a "$OUT"
  cd "$ROOT" && python _non_release/_mut43.py --mut "$M" 2>&1 | tee -a "$OUT"
  cd "$SKILL" && python test/run_all.py 2>&1 | grep -E "^\[FAIL\] 43|^==== " | tee -a "$OUT"
  cd "$ROOT" && python _non_release/_mut43.py --restore 2>&1 | tee -a "$OUT"
done
echo "" | tee -a "$OUT"; echo "=== 还原校验 ===" | tee -a "$OUT"
python - <<PY 2>&1 | tee -a "$OUT"
import hashlib
p = r"$ROOT/auto-error-recovery/scripts/self_review.py".replace("/c/", "C:/")
got = hashlib.md5(open(p, "rb").read()).hexdigest()
print("self_review.py", got, "OK" if got == "$BASE_SR" else "MISMATCH")
PY
echo DONE
