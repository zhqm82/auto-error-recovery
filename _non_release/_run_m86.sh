#!/usr/bin/env bash
set -u
ROOT="/c/Users/steven/Desktop/auto-error-recovery"; SKILL="$ROOT/auto-error-recovery"
OUT="$ROOT/_non_release/_mut56_m86_rerun.txt"; : > "$OUT"
echo "=== M86 返工后重跑（两道闸门一起拆）===" | tee -a "$OUT"
cd "$ROOT" && python _non_release/_mut56.py --mut M86 2>&1 | tee -a "$OUT"
cd "$SKILL" && python test/run_all.py 2>&1 | grep -E "^\[FAIL\] (18|56)|^==== " | tee -a "$OUT"
cd "$ROOT" && python _non_release/_mut56.py --restore 2>&1 | tee -a "$OUT"
echo "" | tee -a "$OUT"; echo "=== 还原后全绿复核 ===" | tee -a "$OUT"
cd "$SKILL" && python test/run_all.py 2>&1 | grep -E "^\[FAIL\]|^==== " | tee -a "$OUT"
echo "" | tee -a "$OUT"; echo "=== 还原校验 ===" | tee -a "$OUT"
cd "$ROOT" && python -c "
import hashlib
for p, w in (('auto-error-recovery/scripts/common.py','eaaef34e34b60790024dac8e776b6ce1'),
             ('auto-error-recovery/scripts/error_logger.py','96641121dfa4cb5ec67ca93ad4a67780'),
             ('auto-error-recovery/test/run_all.py','9d4dafc53828e5d69500e7b471009786')):
    g = hashlib.md5(open(p,'rb').read()).hexdigest()
    print('%-46s %s %s' % (p, g, 'OK' if g == w else 'MISMATCH'))
" | tee -a "$OUT"
echo DONE
