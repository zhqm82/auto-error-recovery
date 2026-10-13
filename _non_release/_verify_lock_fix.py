#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""验证 v1.9.1 的两条锁修复（确定性构造，真实 Windows 语义）。

覆盖四条判据：
  A. 【正向】他人**短暂**持有读句柄时，`_release_lock_file` 必须重试并最终删掉（不得留孤儿）
  B. 【反向】锁文件里是**别人的 pid** 时，`_release_lock_file` 不得代删
  C. 【正向】一次**瞬态** PermissionError 后 `acquire` 必须重试并成功（不得立刻抛 LockTimeout）
  D. 【反向】目录**真不可写**时必须**立刻**失败（不得退化成等满超时）

只用临时目录；不碰任何真实数据。
"""
import os
import subprocess
import sys
import tempfile
import textwrap
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
SCRIPTS = os.path.join(REPO, "auto-error-recovery", "scripts")
PY = sys.executable

HOLDER = textwrap.dedent("""
    import sys, time
    p = sys.argv[1]
    hold_ms = float(sys.argv[2])
    fh = open(p, "r", encoding="utf-8", errors="replace")
    fh.read()
    print("HOLDING", flush=True)
    time.sleep(hold_ms / 1000.0)
    fh.close()
    print("CLOSED", flush=True)
""")


def fresh_dir(tag):
    d = os.path.join(tempfile.mkdtemp(prefix="aer_fix_%s_" % tag), "data")
    os.makedirs(d, exist_ok=True)
    return d


def run_inproc(code, data_dir, timeout=60):
    env = dict(os.environ, AER_DATA_DIR=data_dir, PYTHONDONTWRITEBYTECODE="1")
    return subprocess.run([PY, "-S", "-c", code.replace("__SCRIPTS__", repr(SCRIPTS))],
                          capture_output=True, text=True, encoding="utf-8",
                          errors="replace", env=env, timeout=timeout)


def main():
    results = []

    # ---------------- A：他人短暂持读句柄 → 必须重试并成功 ----------------
    d = fresh_dir("A")
    lp = os.path.join(d, ".aer.lock")
    # 锁文件必须记**本进程**的 pid：否则「只删自己那一份」会（正确地）拒绝删除，
    # 那样测的就不是「重试」而是判据 B 了 —— 本探针第一版正是这么误判的。
    with open(lp, "w", encoding="utf-8") as f:
        f.write("%d 0\n" % os.getpid())
    holder = subprocess.Popen([PY, "-S", "-c", HOLDER, lp, "40"],
                              stdout=subprocess.PIPE, text=True,
                              encoding="utf-8", errors="replace")
    assert (holder.stdout.readline() or "").strip() == "HOLDING"
    t0 = time.time()
    ok = None
    try:
        # 在同一进程里直接驱动被测函数（真实 Windows 共享冲突）
        import importlib
        sys.path.insert(0, SCRIPTS)
        os.environ["AER_DATA_DIR"] = d
        import common as _c
        importlib.reload(_c)
        ok = _c._release_lock_file(lp)
        elapsed = time.time() - t0
    finally:
        holder.wait(timeout=30)
    gone = not os.path.exists(lp)
    results.append(("A 短暂持句柄时重试并删除成功",
                    ok is True and gone,
                    "return=%s exists=%s elapsed=%.3fs" % (ok, not gone, elapsed)))

    # ---------------- B：别人的锁不得代删 ----------------
    d = fresh_dir("B")
    lp = os.path.join(d, ".aer.lock")
    with open(lp, "w", encoding="utf-8") as f:
        f.write("999999 0\n")       # 别人的 pid（且几乎不可能存活）
    code = textwrap.dedent("""
        import os, sys
        sys.path.insert(0, __SCRIPTS__)
        import common
        lp = os.path.join(common.data_dir(), ".aer.lock")
        r = common._release_lock_file(lp)
        print("RET=%s EXISTS=%s" % (r, os.path.exists(lp)))
    """)
    r = run_inproc(code, d)
    out = (r.stdout or "").strip()
    results.append(("B 不代删别人的锁",
                    "RET=False" in out and "EXISTS=True" in out, out))

    # ---------------- C：瞬态 PermissionError → 重试后成功 ----------------
    d = fresh_dir("C")
    code = textwrap.dedent("""
        import os, sys, time
        sys.path.insert(0, __SCRIPTS__)
        import common
        real_open = os.open
        state = {"n": 0}
        def fake_open(path, flags, *a, **k):
            if (flags & os.O_EXCL) and str(path).endswith(".aer.lock") and state["n"] == 0:
                state["n"] += 1
                raise PermissionError(13, "Access is denied (模拟瞬态竞态)")
            return real_open(path, flags, *a, **k)
        common.os.open = fake_open
        t0 = time.time()
        try:
            lk = common.file_lock(timeout=2.0)
            lk.acquire()
            lk.release()
            print("ACQUIRE_OK elapsed=%.3f injected=%d" % (time.time() - t0, state["n"]))
        except common.LockTimeout as e:
            print("ACQUIRE_LockTimeout elapsed=%.3f injected=%d" % (time.time() - t0, state["n"]))
        finally:
            common.os.open = real_open
    """)
    r = run_inproc(code, d)
    out = (r.stdout or "").strip()
    results.append(("C 瞬态拒绝后重试成功（不再立刻判死）",
                    out.startswith("ACQUIRE_OK"), out))

    # ---------------- D：目录真不可写 → 立刻失败（不退化） ----------------
    d = fresh_dir("D")
    code = textwrap.dedent("""
        import os, sys, time
        sys.path.insert(0, __SCRIPTS__)
        import common
        real_open = os.open
        def always_denied(path, flags, *a, **k):
            if flags & os.O_EXCL:
                raise PermissionError(13, "Access is denied (模拟目录不可写)")
            return real_open(path, flags, *a, **k)
        common.os.open = always_denied
        t0 = time.time()
        try:
            lk = common.file_lock(timeout=10.0)   # 超时给 10s
            lk.acquire()
            print("ACQUIRE_OK elapsed=%.3f" % (time.time() - t0))
        except common.LockTimeout:
            print("ACQUIRE_LockTimeout elapsed=%.3f" % (time.time() - t0))
        finally:
            common.os.open = real_open
    """)
    r = run_inproc(code, d)
    out = (r.stdout or "").strip()
    fast = False
    if out.startswith("ACQUIRE_LockTimeout"):
        try:
            fast = float(out.split("elapsed=")[1]) < 2.0
        except Exception:
            fast = False
    results.append(("D 目录真不可写时立刻失败（未退化成等满 10s）",
                    fast, out))

    print("=== v1.9.1 锁修复验证 ===")
    bad = 0
    for name, ok, detail in results:
        print("[%s] %s\n        %s" % ("PASS" if ok else "FAIL", name, detail))
        if not ok:
            bad += 1
    print("==== %s ====" % ("全部通过" if not bad else "%d 条未通过" % bad))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
