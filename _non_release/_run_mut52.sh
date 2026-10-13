#!/usr/bin/env bash
set -u
ROOT="/c/Users/steven/Desktop/auto-error-recovery"; SKILL="$ROOT/auto-error-recovery"
OUT="$ROOT/_non_release/_mut52_results.txt"; : > "$OUT"
echo "=== v1.9.7（knowledge_base.py 逐行精读）反向证明：7 变异 × 全套件 ===" | tee -a "$OUT"
for M in M48 M49 M50 M51 M52 M53 M54; do
  echo "" | tee -a "$OUT"; echo "########## $M ##########" | tee -a "$OUT"
  cd "$ROOT" && python _non_release/_mut52.py --mut "$M" 2>&1 | tee -a "$OUT"
  cd "$SKILL" && python test/run_all.py 2>&1 | grep -E "^\[FAIL\] (18|52)|^==== " | tee -a "$OUT"
  cd "$ROOT" && python _non_release/_mut52.py --restore 2>&1 | tee -a "$OUT"
done
echo "" | tee -a "$OUT"; echo "=== 还原校验 ===" | tee -a "$OUT"
cd "$ROOT" && python - <<'PY' 2>&1 | tee -a "$OUT"
import hashlib, os
os.chdir(r"C:/Users/steven/Desktop/auto-error-recovery")
exp = {"auto-error-recovery/scripts/knowledge_base.py": "41f926fa89b976ef85f6e0a051a2f259",
       "auto-error-recovery/test/run_all.py": "df21a2cd744934eb218f79cccdb0e7de"}
ok = True
for p, w in exp.items():
    g = hashlib.md5(open(p, "rb").read()).hexdigest()
    ok &= (g == w)
    print("%-48s %s %s" % (p, g, "OK" if g == w else "MISMATCH"))
print(">>> 全部还原：%s" % ("✅" if ok else "❌"))
PY
echo DONE
