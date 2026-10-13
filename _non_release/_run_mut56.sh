#!/usr/bin/env bash
set -u
ROOT="/c/Users/steven/Desktop/auto-error-recovery"; SKILL="$ROOT/auto-error-recovery"
OUT="$ROOT/_non_release/_mut56_results.txt"; : > "$OUT"
echo "=== v1.10.0（P3-1 reclaim）反向证明：7 变异 × 全套件 ===" | tee -a "$OUT"
for M in M80 M81 M82 M83 M84 M85 M86; do
  echo "" | tee -a "$OUT"; echo "########## $M ##########" | tee -a "$OUT"
  cd "$ROOT" && python _non_release/_mut56.py --mut "$M" 2>&1 | tee -a "$OUT"
  cd "$SKILL" && python test/run_all.py 2>&1 | grep -E "^\[FAIL\] (18|56)|^==== " | tee -a "$OUT"
  cd "$ROOT" && python _non_release/_mut56.py --restore 2>&1 | tee -a "$OUT"
done
echo "" | tee -a "$OUT"; echo "=== 还原校验 ===" | tee -a "$OUT"
cd "$ROOT" && python - <<'PY' 2>&1 | tee -a "$OUT"
import hashlib, os
os.chdir(r"C:\Users\steven\Desktop\auto-error-recovery")
exp = {"auto-error-recovery/scripts/common.py": "eaaef34e34b60790024dac8e776b6ce1",
       "auto-error-recovery/scripts/error_logger.py": "96641121dfa4cb5ec67ca93ad4a67780",
       "auto-error-recovery/test/run_all.py": "9d4dafc53828e5d69500e7b471009786"}
ok = True
for p, w in exp.items():
    g = hashlib.md5(open(p, "rb").read()).hexdigest()
    ok &= (g == w)
    print("%-46s %s %s" % (p, g, "OK" if g == w else "MISMATCH(want %s)" % w))
print(">>> 全部还原：%s" % ("✅" if ok else "❌"))
PY
echo DONE
