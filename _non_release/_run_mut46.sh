#!/usr/bin/env bash
set -u
ROOT="/c/Users/steven/Desktop/auto-error-recovery"; SKILL="$ROOT/auto-error-recovery"
OUT="$ROOT/_non_release/_mut46_results.txt"; : > "$OUT"
echo "=== v1.9.3 第二轮反向证明：3 变异 × 全套件 ===" | tee -a "$OUT"
for M in M21 M22 M23; do
  echo "" | tee -a "$OUT"; echo "########## $M ##########" | tee -a "$OUT"
  cd "$ROOT" && python _non_release/_mut46.py --mut "$M" 2>&1 | tee -a "$OUT"
  cd "$SKILL" && python test/run_all.py 2>&1 | grep -E "^\[FAIL\] 46|^==== " | tee -a "$OUT"
  cd "$ROOT" && python _non_release/_mut46.py --restore 2>&1 | tee -a "$OUT"
done
echo "" | tee -a "$OUT"; echo "=== 还原校验 ===" | tee -a "$OUT"
cd "$ROOT" && python - <<'PY' 2>&1 | tee -a "$OUT"
import hashlib, os
os.chdir(r"C:/Users/steven/Desktop/auto-error-recovery")
exp = {"auto-error-recovery/scripts/common.py": "00a5e5addb7a88218d09cbeb406f2199",
       "auto-error-recovery/SKILL.md": "c99a84a2849a80c54ac003b65ae0faff",
       "auto-error-recovery/test/run_all.py": "4ff3836e7de3dbcc1e7123cffdc214f3"}
ok = True
for p, w in exp.items():
    g = hashlib.md5(open(p, "rb").read()).hexdigest()
    ok &= (g == w)
    print("%-48s %s %s" % (p, g, "OK" if g == w else "MISMATCH(want %s)" % w))
print(">>> 全部还原：%s" % ("✅" if ok else "❌"))
PY
echo DONE
