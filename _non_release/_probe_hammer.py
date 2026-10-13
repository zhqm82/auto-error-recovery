#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""探针 2（修正）：并发 create/remove 下 O_CREAT|O_EXCL 到底会报哪种异常、频率多少。

用于评估「PermissionError 被误判为永久」这条缺陷在**我们的实现**上的发生频率。
"""
import collections
import os
import subprocess
import sys
import tempfile

PY = sys.executable

WORKER = r'''
import os, sys, time, collections
lp = sys.argv[1]
dur = float(sys.argv[2])
stats = collections.Counter()
t0 = time.time()
while time.time() - t0 < dur:
    try:
        fd = os.open(lp, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.close(fd)
        stats["created"] += 1
        try:
            os.remove(lp); stats["removed"] += 1
        except PermissionError:
            stats["remove_PermissionError"] += 1
        except FileNotFoundError:
            stats["remove_FileNotFound"] += 1
        except OSError as e:
            stats["remove_%s" % type(e).__name__] += 1
    except FileExistsError:
        stats["create_FileExists"] += 1
    except PermissionError:
        stats["create_PermissionError"] += 1
    except OSError as e:
        stats["create_%s" % type(e).__name__] += 1
    time.sleep(0.0003)
print(repr(dict(stats)), flush=True)
'''


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 8
    dur = sys.argv[2] if len(sys.argv) > 2 else "5"
    tmp = tempfile.mkdtemp(prefix="aer_hammer_")
    lp = os.path.join(tmp, ".aer.lock")
    print("并发=%d 时长=%ss 锁路径=%s\n" % (n, dur, lp))
    procs = [subprocess.Popen([PY, "-S", "-c", WORKER, lp, dur],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              text=True, encoding="utf-8", errors="replace")
             for _ in range(n)]
    total = collections.Counter()
    for p in procs:
        o, e = p.communicate(timeout=120)
        line = (o or "").strip()
        print("  " + (line if line else "rc=%d err=%s" % (p.returncode, (e or '').strip()[:120])))
        try:
            d = eval(line)
            for k, v in d.items():
                total[k] += v
        except Exception:
            pass
    print("\n=== 合计 ===")
    for k in sorted(total):
        print("  %-28s %d" % (k, total[k]))
    if total.get("create_PermissionError"):
        print("\n>>> 复现：O_CREAT|O_EXCL 在并发下确实会报 PermissionError（%d 次）"
              % total["create_PermissionError"])
    else:
        print("\n>>> 本次未复现 create 侧的 PermissionError（该竞态窗口很窄）")
    if total.get("remove_PermissionError"):
        print(">>> 复现：os.remove 在并发下报 PermissionError（%d 次）—— 我们的 release() 会静默吞掉"
              % total["remove_PermissionError"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
