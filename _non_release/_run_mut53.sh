#!/usr/bin/env bash
set -u
ROOT="/c/Users/steven/Desktop/auto-error-recovery"; SKILL="$ROOT/auto-error-recovery"
OUT="$ROOT/_non_release/_mut53_results.txt"; : > "$OUT"
echo "=== v1.9.8（self_review.py 逐行精读）反向证明：7 变异 × 全套件 ===" | tee -a "$OUT"
for M in M55 M56 M57 M58 M59 M60 M61; do
  echo "" | tee -a "$OUT"; echo "########## $M ##########" | tee -a "$OUT"
  cd "$ROOT" && python _non_release/_mut53.py --mut "$M" 2>&1 | tee -a "$OUT"
  cd "$SKILL" && python test/run_all.py 2>&1 | grep -E "^\[FAIL\] (18|45e|53)|^==== " | tee -a "$OUT"
  cd "$ROOT" && python _non_release/_mut53.py --restore 2>&1 | tee -a "$OUT"
done
echo "" | tee -a "$OUT"; echo "=== 还原校验 ===" | tee -a "$OUT"
cd "$ROOT" && python - <<'PY' 2>&1 | tee -a "$OUT"
import hashlib, os
os.chdir(r"C:/Users/steven/Desktop/auto-error-recovery")
exp = {"auto-error-recovery/scripts/self_review.py": "358512ed465c2d9c91f95597e801eec2",
       "auto-error-recovery/test/run_all.py": "a3bd5fd0f3cc45b82616007d98577b74"}
ok = True
for p, w in exp.items():
    g = hashlib.md5(open(p, "rb").read()).hexdigest()
    ok &= (g == w)
    print("%-48s %s %s" % (p, g, "OK" if g == w else "MISMATCH"))
print(">>> 全部还原：%s" % ("✅" if ok else "❌"))
PY
echo DONE
