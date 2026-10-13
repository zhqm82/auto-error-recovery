#!/usr/bin/env bash
set -u
ROOT="/c/Users/steven/Desktop/auto-error-recovery"
SKILL="$ROOT/auto-error-recovery"
OUT="$ROOT/_non_release/_mut44_results.txt"
: > "$OUT"
echo "=== v1.9.2 审计修复反向证明：6 变异 × 全套件 ===" | tee -a "$OUT"
for M in M9 M10 M11 M12 M13 M14; do
  echo "" | tee -a "$OUT"; echo "########## $M ##########" | tee -a "$OUT"
  cd "$ROOT" && python _non_release/_mut44.py --mut "$M" 2>&1 | tee -a "$OUT"
  cd "$SKILL" && python test/run_all.py 2>&1 | grep -E "^\[FAIL\] 44|^==== " | tee -a "$OUT"
  cd "$ROOT" && python _non_release/_mut44.py --restore 2>&1 | tee -a "$OUT"
done
echo "" | tee -a "$OUT"; echo "=== 还原校验 ===" | tee -a "$OUT"
cd "$ROOT" && python - <<'PY' 2>&1 | tee -a "$OUT"
import hashlib, os
os.chdir(r"C:/Users/steven/Desktop/auto-error-recovery")
exp = {"auto-error-recovery/scripts/common.py": "f786b568be381837a8cb2fdd51e6253d",
       "auto-error-recovery/scripts/error_logger.py": "23879b57f27e583dc1f3e2277bf3437e",
       "auto-error-recovery/test/run_all.py": "8c6638778c6cdbf49dba64f561c83336"}
ok = True
for p, w in exp.items():
    g = hashlib.md5(open(p, "rb").read()).hexdigest()
    ok &= (g == w)
    print("%-50s %s %s" % (p, g, "OK" if g == w else "MISMATCH"))
print(">>> 全部还原：%s" % ("✅" if ok else "❌"))
PY
echo DONE
