#!/usr/bin/env bash
set -u
ROOT="/c/Users/steven/Desktop/auto-error-recovery"; SKILL="$ROOT/auto-error-recovery"
OUT="$ROOT/_non_release/_mut58_results.txt"; : > "$OUT"

echo "=== 58a 加固的反向证明（M92）+ 还原后全绿 ===" | tee -a "$OUT"
echo "" | tee -a "$OUT"

echo "########## M92（删掉 5 个脚本的版本号）##########" | tee -a "$OUT"
cd "$ROOT" && python _non_release/_mut58.py --mut M92 2>&1 | tee -a "$OUT"
cd "$SKILL" && python test/run_all.py 2>&1 | grep -E "^\[FAIL\]|^==== " | tee -a "$OUT"
cd "$ROOT" && python _non_release/_mut58.py --restore 2>&1 | tee -a "$OUT"
echo "" | tee -a "$OUT"

echo "=== 还原后全绿复核 ===" | tee -a "$OUT"
cd "$SKILL" && python test/run_all.py 2>&1 | grep -E "^\[FAIL\]|^==== " | tee -a "$OUT"
echo DONE
