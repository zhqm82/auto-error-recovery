#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""探针（修正版）：验证 qoder v1.6.8 实锤的两条锁缺陷是否也存在于我们的实现。

修正点：
  · 探针 1 的对手要**持续持有**读句柄（不是开-读-关的快循环），才能稳定命中共享冲突；
  · 探针 3 的字符串含 `%.2fs`，与外层 `%` 格式化冲突 → 改用 .replace() 注入路径。
"""
import os
import subprocess
import sys
import tempfile
import textwrap

# 本文件位于 _non_release/，被测脚本在仓库根的 auto-error-recovery/scripts
HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
SCRIPTS = os.path.join(REPO, "auto-error-recovery", "scripts")
PY = sys.executable


def inject(code):
    return code.replace("__SCRIPTS__", repr(SCRIPTS))


def spawn(code, env):
    return subprocess.Popen([PY, "-S", "-c", inject(code)], stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, encoding="utf-8",
                            errors="replace", env=env)


def main():
    tmp = tempfile.mkdtemp(prefix="aer_lockprobe2_")
    print("临时区：%s\n" % tmp)

    # ================= 缺陷 1：release() 留孤儿锁 =================
    print("=== 探针 1：他人**持续持有**读句柄时，release() 是否留下孤儿锁 ===")
    print("  注：本探针的对手**连续持句柄 3.0 秒**，远超 v1.9.1 修复的 80ms 重试预算——")
    print("      它记录的是**修复前**的原始缺陷形态（旧实现一句 `except OSError: pass`）。")
    print("      修复后的判定请看 `_verify_lock_fix.py` 判据 A（真实碰撞窗口＝微秒级，")
    print("      那里用 40ms 持有窗口，修复后稳定删除成功）。")
    d1 = os.path.join(tmp, "d1")
    os.makedirs(d1, exist_ok=True)
    env1 = dict(os.environ, AER_DATA_DIR=d1)

    holder = textwrap.dedent("""
        import os, sys, time
        sys.path.insert(0, __SCRIPTS__)
        import common
        lk = common.file_lock(timeout=10)
        lk.acquire()
        print("HELD", flush=True)
        time.sleep(2.5)                    # 窗口：对手把读句柄打开并**保持**
        lk.release()
        time.sleep(0.2)
        print("AFTER_RELEASE exists=%s" % os.path.exists(common._lock_path()), flush=True)
    """)

    rival = textwrap.dedent("""
        import os, sys, time
        sys.path.insert(0, __SCRIPTS__)
        import common
        lp = common._lock_path()
        for _ in range(400):
            if os.path.exists(lp):
                break
            time.sleep(0.01)
        try:
            fh = open(lp, "r", encoding="utf-8", errors="replace")   # 持住不放
            fh.read()
            print("RIVAL_HOLDING", flush=True)
            time.sleep(3.0)                # 覆盖 holder 的 release 时刻
            fh.close()
        except OSError as e:
            print("RIVAL_OPEN_FAILED %r" % (e,), flush=True)
        print("RIVAL_DONE", flush=True)
    """)

    ph = spawn(holder, env1)
    first = (ph.stdout.readline() or "").strip()
    pr = spawn(rival, env1)
    rival_line = (pr.stdout.readline() or "").strip()
    rest = ph.stdout.read() or ""
    ph.wait(timeout=30)
    pr.wait(timeout=30)
    print("  holder 首行   : %r" % first)
    print("  rival  首行   : %r" % rival_line)
    print("  holder 其余   : %r" % rest.strip())
    lp1 = os.path.join(d1, ".aer.lock")
    exists = os.path.exists(lp1)
    print("  >>> 锁文件此刻是否仍在盘上：%s" % exists)
    print("  >>> 判定（3 秒持续持柄，超出 80ms 预算）：%s"
          % ("孤儿锁（预算外的极端构造，非缺陷）" if exists else "已删除"))

    # ================= 缺陷 2：并发下 O_EXCL 创建报 PermissionError =================
    print("\n=== 探针 2：并发 create/remove 下，O_CREAT|O_EXCL 是否报 PermissionError ===")
    d2 = os.path.join(tmp, "d2")
    os.makedirs(d2, exist_ok=True)
    env2 = dict(os.environ, AER_DATA_DIR=d2)
    hammer = textwrap.dedent("""
        import os, sys, time, collections
        sys.path.insert(0, __SCRIPTS__)
        import common
        lp = common._lock_path()
        tag = sys.argv[1]
        stats = collections.Counter()
        t0 = time.time()
        while time.time() - t0 < 4.0:
            try:
                fd = os.open(lp, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.close(fd)
                stats["created"] += 1
                try:
                    os.remove(lp)
                    stats["removed"] += 1
                except PermissionError:
                    stats["remove_perm"] += 1
                except FileNotFoundError:
                    stats["remove_enoent"] += 1
            except FileExistsError:
                stats["exists"] += 1
            except PermissionError as e:
                stats["create_perm"] += 1
            except OSError as e:
                stats["other_" + type(e).__name__] += 1
            time.sleep(0.0005)
        print(tag, dict(stats), flush=True)
    """)
    procs = [spawn(hammer, env2) for _ in range(6)]
    lines = []
    for p in procs:
        o, _e = p.communicate(timeout=60)
        lines.append((o or "").strip())
    for ln in lines:
        print("  " + ln)

    # ================= 缺陷 2b：真实 file_lock 在该情形下的行为 =================
    print("\n=== 探针 3：把 PermissionError 注入我们的 _try_create，看是否直接抛 LockTimeout ===")
    d3 = os.path.join(tmp, "d3")
    os.makedirs(d3, exist_ok=True)
    env3 = dict(os.environ, AER_DATA_DIR=d3)
    probe3 = textwrap.dedent("""
        import os, sys, time
        sys.path.insert(0, __SCRIPTS__)
        import common
        lp = common._lock_path()
        with open(lp, "w") as f:
            f.write("999999 0\\n")
        fh = open(lp, "r")                 # 对手持读句柄
        try:
            os.remove(lp)                  # 会失败（PermissionError 13）
        except OSError:
            pass
        # 直接构造 _try_create 会遇到的 PermissionError 分支：把 os.open 换成抛 PermissionError
        real_open = os.open
        state = {"n": 0}
        def fake_open(path, flags, *a, **k):
            if flags & os.O_EXCL and state["n"] == 0:
                state["n"] += 1
                raise PermissionError(13, "Access is denied (模拟 delete-pending 竞态)")
            return real_open(path, flags, *a, **k)
        os.open = fake_open
        t0 = time.time()
        try:
            lk = common.file_lock(timeout=1.0)
            lk.acquire()
            lk.release()
            print("ACQUIRE_OK elapsed=%.2f" % (time.time() - t0), flush=True)
        except common.LockTimeout as e:
            print("ACQUIRE_LockTimeout elapsed=%.2f :: %s" % (time.time() - t0, str(e)[:100]), flush=True)
        finally:
            os.open = real_open
            fh.close()
    """)
    p3 = spawn(probe3, env3)
    o3, e3 = p3.communicate(timeout=60)
    print("  rc=%d" % p3.returncode)
    print("  out: %s" % (o3 or "").strip())
    if (e3 or "").strip():
        print("  err: %s" % (e3 or "").strip()[:300])

    print("\n临时区保留供复查：%s" % tmp)
    return 0


if __name__ == "__main__":
    sys.exit(main())
