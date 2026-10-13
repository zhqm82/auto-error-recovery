#!/usr/bin/env bash
set -u
ROOT="/c/Users/steven/Desktop/auto-error-recovery"; SKILL="$ROOT/auto-error-recovery"
OUT="$ROOT/_non_release/_mut51_results.txt"; : > "$OUT"
echo "=== v1.9.6（P2-1 有损检测侧）反向证明：7 变异 × 全套件 ===" | tee -a "$OUT"
for M in M41 M42 M43 M44 M45 M46 M47; do
  echo "" | tee -a "$OUT"; echo "########## $M ##########" | tee -a "$OUT"
  cd "$ROOT" && python _non_release/_mut51.py --mut "$M" 2>&1 | tee -a "$OUT"
  cd "$SKILL" && python test/run_all.py 2>&1 | grep -E "^\[FAIL\] (18|37|39|51)|^==== " | tee -a "$OUT"
  cd "$ROOT" && python _non_release/_mut51.py --restore 2>&1 | tee -a "$OUT"
done
echo "" | tee -a "$OUT"; echo "=== 还原校验 ===" | tee -a "$OUT"
cd "$ROOT" && python - <<'PY' 2>&1 | tee -a "$OUT"
import hashlib, os
os.chdir(r"C:\Users\steven\Desktop\auto-error-recovery")
exp = {"auto-error-recovery/scripts/common.py": "cdbc2cf9b650ff2adf9738499c773115",
       "auto-error-recovery/test/run_all.py": "a44e1ef1793ecf538e05ed754da33008"}
ok = True
for p, w in exp.items():
    g = hashlib.md5(open(p, "rb").read()).hexdigest()
    ok &= (g == w)
    print("%-46s %s %s" % (p, g, "OK" if g == w else "MISMATCH"))
print(">>> 全部还原：%s" % ("✅" if ok else "❌"))
PY
echo DONE
