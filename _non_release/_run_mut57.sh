#!/usr/bin/env bash
set -u
ROOT="/c/Users/steven/Desktop/auto-error-recovery"
SKILL="$ROOT/auto-error-recovery"
OUT="$ROOT/_non_release/_mut57_results.txt"
: > "$OUT"

echo "=== A-2 反向证明：4 变异（M88–M91）===" | tee -a "$OUT"
echo "" | tee -a "$OUT"

for M in M88 M89 M90 M91; do
  echo "########## $M ##########" | tee -a "$OUT"
  cd "$ROOT" && python _non_release/_mut57.py --mut "$M" 2>&1 | tee -a "$OUT"
  cd "$SKILL" && python test/run_all.py 2>&1 | grep -E "^\[FAIL\]|^==== " | tee -a "$OUT"
  cd "$ROOT" && python _non_release/_mut57.py --restore 2>&1 | tee -a "$OUT"
  echo "" | tee -a "$OUT"
done

echo "=== 还原校验 ===" | tee -a "$OUT"
cd "$ROOT" && python -c "
import hashlib
for p in ('auto-error-recovery/scripts/common.py',
          'auto-error-recovery/scripts/knowledge_base.py',
          'auto-error-recovery/scripts/self_review.py',
          'auto-error-recovery/scripts/error_analyzer.py',
          'auto-error-recovery/test/run_all.py'):
    print('  %-52s %s' % (p, hashlib.md5(open(p,'rb').read()).hexdigest()))
" | tee -a "$OUT"
echo DONE
