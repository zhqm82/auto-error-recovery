#!/usr/bin/env bash
set -u
ROOT="/c/Users/steven/Desktop/auto-error-recovery"; SKILL="$ROOT/auto-error-recovery"
OUT="$ROOT/_non_release/_mut55_results.txt"; : > "$OUT"
echo "=== v1.9.10（写侧脏记录类级普查）反向证明：8 变异 × 全套件 ===" | tee -a "$OUT"
for M in M71 M72 M73 M74 M75 M76 M77 M78; do
  echo "" | tee -a "$OUT"; echo "########## $M ##########" | tee -a "$OUT"
  cd "$ROOT" && python _non_release/_mut55.py --mut "$M" 2>&1 | tee -a "$OUT"
  cd "$SKILL" && python test/run_all.py 2>&1 | grep -E "^\[FAIL\] (18|32d|55)|^==== " | tee -a "$OUT"
  cd "$ROOT" && python _non_release/_mut55.py --restore 2>&1 | tee -a "$OUT"
done
echo "" | tee -a "$OUT"; echo "=== 还原校验 ===" | tee -a "$OUT"
cd "$ROOT" && python - <<'PY' 2>&1 | tee -a "$OUT"
import hashlib, os
os.chdir(r"C:\Users\steven\Desktop\auto-error-recovery")
exp = {"auto-error-recovery/scripts/common.py": "1e56a18912441a3df4a87d271fab6c8c",
       "auto-error-recovery/scripts/error_logger.py": "d8a8615e188e417cc508fc6c907c41e2",
       "auto-error-recovery/scripts/self_review.py": "a78ab38d2c53c98404cb1b849a0483f8",
       "auto-error-recovery/test/run_all.py": "6f8791687ba5cac3d7f2b9019c9010be"}
ok = True
for p, w in exp.items():
    g = hashlib.md5(open(p, "rb").read()).hexdigest()
    ok &= (g == w)
    print("%-48s %s %s" % (p, g, "OK" if g == w else "MISMATCH(want %s)" % w))
print(">>> 全部还原：%s" % ("✅" if ok else "❌"))
PY
echo DONE
