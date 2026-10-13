#!/usr/bin/env bash
set -u
ROOT="/c/Users/steven/Desktop/auto-error-recovery"
SKILL="$ROOT/auto-error-recovery"
OUT="$ROOT/_non_release/_mut45_results.txt"
: > "$OUT"
echo "=== v1.9.3 反向证明：「显式 0 被当缺省」族，6 变异 × 全套件 ===" | tee -a "$OUT"
for M in M15 M16 M17 M18 M19 M20; do
  echo "" | tee -a "$OUT"; echo "########## $M ##########" | tee -a "$OUT"
  cd "$ROOT" && python _non_release/_mut45.py --mut "$M" 2>&1 | tee -a "$OUT"
  cd "$SKILL" && python test/run_all.py 2>&1 | grep -E "^\[FAIL\] 45|^==== " | tee -a "$OUT"
  cd "$ROOT" && python _non_release/_mut45.py --restore 2>&1 | tee -a "$OUT"
done
echo "" | tee -a "$OUT"; echo "=== 还原校验 ===" | tee -a "$OUT"
cd "$ROOT" && python - <<'PY' 2>&1 | tee -a "$OUT"
import hashlib, os
os.chdir(r"C:/Users/steven/Desktop/auto-error-recovery")
exp = {"auto-error-recovery/scripts/common.py": "b6c8bd93671aef91729ee4c59ee3a01e",
       "auto-error-recovery/scripts/error_logger.py": "7856e27af3ddc2394386c83fe32b3355",
       "auto-error-recovery/scripts/knowledge_base.py": "cfc15d683a74cbce25814a6a5d2442e9",
       "auto-error-recovery/scripts/self_review.py": "69dddb721c0c7953a120bea7b64c5251",
       "auto-error-recovery/test/run_all.py": "2bf7352ece14cdbc72a400c865a69285"}
ok = True
for p, w in exp.items():
    g = hashlib.md5(open(p, "rb").read()).hexdigest()
    ok &= (g == w)
    print("%-50s %s %s" % (p, g, "OK" if g == w else "MISMATCH(want %s)" % w))
print(">>> 全部还原：%s" % ("✅" if ok else "❌"))
PY
echo DONE
