#!/usr/bin/env bash
set -u
ROOT="/c/Users/steven/Desktop/auto-error-recovery"; SKILL="$ROOT/auto-error-recovery"
OUT="$ROOT/_non_release/_mut54_results.txt"; : > "$OUT"
echo "=== v1.9.9（error_logger.py 逐行精读）反向证明：9 变异 × 全套件 ===" | tee -a "$OUT"
for M in M62 M63 M64 M65 M66 M67 M68 M69 M70; do
  echo "" | tee -a "$OUT"; echo "########## $M ##########" | tee -a "$OUT"
  cd "$ROOT" && python _non_release/_mut54.py --mut "$M" 2>&1 | tee -a "$OUT"
  cd "$SKILL" && python test/run_all.py 2>&1 | grep -E "^\[FAIL\] (8b|16u|54)|^==== " | tee -a "$OUT"
  cd "$ROOT" && python _non_release/_mut54.py --restore 2>&1 | tee -a "$OUT"
done
echo "" | tee -a "$OUT"; echo "=== 还原校验 ===" | tee -a "$OUT"
cd "$ROOT" && python - <<'PY' 2>&1 | tee -a "$OUT"
import hashlib, os
os.chdir(r"C:\Users\steven\Desktop\auto-error-recovery")
exp = {"auto-error-recovery/scripts/common.py": "961fd1000f70ddae15201b8baf42ef54",
       "auto-error-recovery/scripts/error_logger.py": "4ab25c305ee55acbebc3ad8ecefd9594",
       "auto-error-recovery/scripts/aer_wrap.py": "e9ad31435470a3df139021e28f1cce57",
       "auto-error-recovery/test/run_all.py": "5d203b718be579289833cf2e4f50b783"}
ok = True
for p, w in exp.items():
    g = hashlib.md5(open(p, "rb").read()).hexdigest()
    ok &= (g == w)
    print("%-48s %s %s" % (p, g, "OK" if g == w else "MISMATCH(want %s)" % w))
print(">>> 全部还原：%s" % ("✅" if ok else "❌"))
PY
echo DONE
