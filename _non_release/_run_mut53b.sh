#!/usr/bin/env bash
set -u
ROOT="/c/Users/steven/Desktop/auto-error-recovery"; SKILL="$ROOT/auto-error-recovery"
OUT="$ROOT/_non_release/_mut53_rerun.txt"; : > "$OUT"
echo "=== v1.9.8 返工后重跑 M56（外科式变异）===" | tee -a "$OUT"
echo "" | tee -a "$OUT"
cd "$ROOT" && python _non_release/_mut53.py --mut M56 2>&1 | tee -a "$OUT"
cd "$SKILL" && python test/run_all.py 2>&1 | grep -E "^\[FAIL\] (18|53)|^==== " | tee -a "$OUT"
cd "$ROOT" && python _non_release/_mut53.py --restore 2>&1 | tee -a "$OUT"
echo "" | tee -a "$OUT"; echo "=== 还原校验 ===" | tee -a "$OUT"
cd "$ROOT" && python -c "import hashlib; print(hashlib.md5(open(r\"auto-error-recovery/scripts/self_review.py\",\"rb\").read()).hexdigest())" | tee -a "$OUT"
echo DONE
