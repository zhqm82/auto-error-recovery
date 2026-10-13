#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v1.9.1 锁修复的反向证明：对 `common.py` / 测试脚本做**精确字节级**变异。

纪律（本文件自身就是上次踩坑的产物）：
  · 每个替换**先校验命中数恰好等于期望**，不符即中止（锚点没命中 = 变异没生效 = 无效证据）；
  · 替换后校验 **md5 确实变了**（防 no-op）；
  · 行尾先归一化成 `\\n` 再匹配，写回时还原（目标文件含 CRLF 与 LF 两种）。

用法：
    python _non_release/_mut43.py --mut M1     # 注入
    python _non_release/_mut43.py --restore    # 还原（逐字节）
    python _non_release/_mut43.py --list       # 列出全部变异
"""
import argparse
import hashlib
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COMMON = os.path.join(REPO, "auto-error-recovery", "scripts", "common.py")
RUNALL = os.path.join(REPO, "auto-error-recovery", "test", "run_all.py")
STRESS = os.path.join(REPO, "auto-error-recovery", "test", "stress_concurrency.py")
SELFREVIEW = os.path.join(REPO, "auto-error-recovery", "scripts", "self_review.py")

# 每个变异：(文件, [(old, new, 期望命中数)], 期望转红的断言前缀, 说明)
MUTATIONS = {
    "M1": (COMMON, [(
        "        except OSError:\n"
        "            if i + 1 < attempts:\n"
        "                _time.sleep(pause)\n"
        "                continue\n"
        "            sys.stderr.write(\"[aer] 写锁文件删除失败，将由宽限期/陈旧判据自动回收：%s\\n\" % path)\n"
        "            return False\n"
        "        return True\n"
        "    return False",
        "        except OSError:\n"
        "            pass  # MUTANT M1: 去掉重试（回到旧行为）\n"
        "        return False\n"
        "    return False",
    )], "43a", "去掉 release 的重试循环 → 43a 应转红"),

    "M2": (COMMON, [(
        "        pid = _read_lock_pid(path)\n"
        "        if pid is not None and pid != os.getpid():\n"
        "            return False            # 已是别人的锁：绝不代删",
        "        pid = None  # MUTANT M2: 去掉「只删自己那一份」的 pid 比对",
    )], "43b", "去掉 pid 比对 → 43b 应转红"),

    "M3": (COMMON, [(
        "        if not _dir_accepts_new_file(os.path.dirname(self.path)):",
        "        if False:  # MUTANT M3: 目录可写性探测永远通过（永久形态也退化成重试）",
    )], "43d", "去掉目录可写性探测 → 43d 应转红"),

    "M4": (COMMON, [(
        "        if os.path.isdir(self.path):",
        "        if True:  # MUTANT M4: 回到旧行为（任何 PermissionError 一律判死）",
    )], "43c", "回到「PermissionError 无条件判死」→ 43c 应转红"),

    "M5": (COMMON, [(
        "        if _LOCK_DEPTH[\"n\"] == 0 and self.path:\n"
        "            _release_lock_file(self.path)",
        "        if _LOCK_DEPTH[\"n\"] == 0 and self.path:\n"
        "            try:  # MUTANT M5: 内联裸 os.remove（绕开重试与 pid 比对）\n"
        "                os.remove(self.path)\n"
        "            except OSError:\n"
        "                pass",
    )], "43e", "release 内联裸 os.remove → 43e 应转红"),

    "M6": (STRESS, [(
        "            _left = _cleanup.rmtree_named(root)",
        "            _left = shutil.rmtree(root, ignore_errors=True) or []  # MUTANT M6",
    )], "43f", "测试侧收尾改回静默 → 43f 应转红"),

    "M7": (SELFREVIEW, [(
        "        except OSError:\n"
        "            # 单个文件删不掉（占用/权限）不阻断整体，但**必须点名**：\n"
        "            # 旧实现一句 pass，于是它被 kept 静默吸收，看起来与「我主动保留的」一样。\n"
        "            failed.append(name)",
        "        except OSError:\n"
        "            pass  # MUTANT M7: 回到静默吞掉",
    )], "43g", "轮转删除失败改回静默 → 43g 应转红"),

    "M8": (SELFREVIEW, [(
        "    return removed, len(files) - len(removed), failed",
        "    return removed, len(files) - len(removed), list(doomed)  # MUTANT M8: 无论成败都报",
    )], "43h", "无论成败都塞进 failed → 43h 应转红（干净时不得出键）"),
}


def md5_of(p):
    return hashlib.md5(open(p, "rb").read()).hexdigest()


def apply_mutation(mid):
    path, subs, expect, desc = MUTATIONS[mid]
    raw = open(path, "rb").read()
    crlf = raw.count(b"\r\n") > 0
    text = raw.decode("utf-8").replace("\r\n", "\n")
    before = hashlib.md5(raw).hexdigest()
    for old, new in subs:
        got = text.count(old)
        if got != 1:
            print("ANCHOR MISS: want 1 got %d\n  %r" % (got, old[:90]))
            return 3
        text = text.replace(old, new, 1)
    out = text.replace("\n", "\r\n") if crlf else text
    out = out.encode("utf-8")
    if hashlib.md5(out).hexdigest() == before:
        print("NO-OP: content unchanged")
        return 3
    if not os.path.exists(path + ".bak43"):
        with open(path + ".bak43", "wb") as f:
            f.write(raw)
    with open(path, "wb") as f:
        f.write(out)
    print("MUTATED %s :: %s\n  file=%s\n  before=%s\n  after =%s\n  expect red: %s"
          % (mid, desc, os.path.relpath(path, REPO), before, md5_of(path), expect))
    return 0


def restore():
    n = 0
    for path in (COMMON, RUNALL, STRESS, SELFREVIEW):
        bak = path + ".bak43"
        if os.path.exists(bak):
            with open(bak, "rb") as f:
                data = f.read()
            with open(path, "wb") as f:
                f.write(data)
            os.remove(bak)
            print("RESTORED %s md5=%s" % (os.path.relpath(path, REPO), md5_of(path)))
            n += 1
    if not n:
        print("nothing to restore")
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mut")
    ap.add_argument("--restore", action="store_true")
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()
    if a.list:
        for k, v in MUTATIONS.items():
            print("%-4s %-6s %s" % (k, "→" + v[2], v[3]))
        return 0
    if a.restore:
        return restore()
    if a.mut:
        if a.mut not in MUTATIONS:
            print("unknown mutation %r" % a.mut)
            return 2
        return apply_mutation(a.mut)
    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
