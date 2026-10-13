# -*- coding: utf-8 -*-
"""反向证明（快版）：三处注入，各用**针对性**判据证明会红。

纪律依据（verification-discipline 纪律一·第 6 条）：新写的装置必须先用一次注入
证明它会红；只跑「干净树 → 绿」看不出问题。

⚠️ 本轮的关键发现：`sibling_module` 的「sys.path 去重插入」**在 CLI 下不可观测**
   （每次调用都是新进程，插一次与插两次无差别）→ 差分装置对它**必然不敏感**，
   故改用**进程内**判据（连调两次后数 sys.path 中该目录的出现次数）。

注入后逐字节还原（md5 校验），否则装置本身不可信。
"""
import hashlib
import io
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PROJ = os.path.abspath(os.path.join(HERE, ".."))
LIVE = os.path.join(PROJ, "auto-error-recovery", "scripts")
SNAP = os.path.join(HERE, "_refactor_new")

shutil.rmtree(SNAP, ignore_errors=True)
shutil.copytree(LIVE, SNAP)


def md5dir(d):
    return {fn: hashlib.md5(open(os.path.join(d, fn), "rb").read()).hexdigest()
            for fn in sorted(os.listdir(d)) if fn.endswith(".py")}


BASE = md5dir(LIVE)


def restore(fn):
    shutil.copyfile(os.path.join(SNAP, fn), os.path.join(LIVE, fn))
    assert md5dir(LIVE)[fn] == BASE[fn], "还原不一致: " + fn


def diff_subset(pattern):
    r = subprocess.run([sys.executable, "-B", os.path.join(HERE, "_diff_check.py"),
                        "--only", pattern],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    tail = [ln for ln in r.stdout.splitlines() if "差分结果" in ln]
    return r.returncode != 0, (tail[0] if tail else "(无汇总)")


def inproc_dedup_check():
    """连调 sibling_module 两次，数脚本目录在 sys.path 中的出现次数（应为 1）。"""
    code = (
        "import sys, os\n"
        "sys.path.insert(0, %r)\n"
        "import common\n"
        "d = os.path.dirname(os.path.abspath(common.__file__))\n"
        "before = sys.path.count(d)\n"
        "common.sibling_module('error_analyzer')\n"
        "common.sibling_module('knowledge_base')\n"
        "after = sys.path.count(d)\n"
        "print('BEFORE=%%d AFTER=%%d' %% (before, after))\n"
        "sys.exit(0 if after <= 1 else 1)\n" % LIVE
    )
    r = subprocess.run([sys.executable, "-S", "-c", code], capture_output=True,
                       text=True, encoding="utf-8", errors="replace")
    return r.returncode != 0, (r.stdout.strip() + " " + r.stderr.strip())[:120]


print("=== 反向证明 ===\n")
ok = True

# ---- M-A1：`_records_since` 去掉过滤（--since 失效）→ 差分（since 子集）应转红
fn = "error_logger.py"
p = os.path.join(LIVE, fn)
s = io.open(p, encoding="utf-8", newline="").read()
OLD = ('    if since:\n        records = [r for r in records '
       'if _ts_ok(r.get("timestamp", ""), since=since)]')
assert s.count(OLD) == 1
io.open(p, "w", encoding="utf-8", newline="").write(
    s.replace(OLD, OLD.replace("    if since:", "    if not since:", 1), 1))
red, note = diff_subset(r"--since")
print("  M-A1 `_records_since` 去掉过滤          %s  %s" % ("转红 ✓" if red else "**未转红 ✗**", note))
ok &= red
restore(fn)

# ---- M-A2：`sibling_module` 不去重插入 → 进程内判据应转红
fn = "common.py"
p = os.path.join(LIVE, fn)
s = io.open(p, encoding="utf-8", newline="").read()
OLD = "    if _guard_dir not in _sys.path:\n        _sys.path.insert(0, _guard_dir)"
assert s.count(OLD) == 1
io.open(p, "w", encoding="utf-8", newline="").write(
    s.replace(OLD, "    _sys.path.insert(0, _guard_dir)", 1))
red, note = inproc_dedup_check()
print("  M-A2 sibling_module 不去重插入          %s  %s" % ("转红 ✓" if red else "**未转红 ✗**", note))
ok &= red
restore(fn)

# ---- M-B1：登记表漏掉 stats → 差分（el stats 子集）应转红
fn = "error_logger.py"
p = os.path.join(LIVE, fn)
s = io.open(p, encoding="utf-8", newline="").read()
OLD = '        "query": cmd_query, "hotspots": cmd_hotspots, "stats": cmd_stats,'
assert s.count(OLD) == 1
io.open(p, "w", encoding="utf-8", newline="").write(
    s.replace(OLD, '        "query": cmd_query, "hotspots": cmd_hotspots,', 1))
red, note = diff_subset(r"^el stats$")
print("  M-B1 登记表漏掉 stats（分派失效）        %s  %s" % ("转红 ✓" if red else "**未转红 ✗**", note))
ok &= red
restore(fn)

print("\n=== 还原核验 ===")
now = md5dir(LIVE)
same = all(now[k] == BASE[k] for k in BASE)
for k in sorted(BASE):
    print("    %-20s %s %s" % (k, now[k][:16], "OK" if now[k] == BASE[k] else "MISMATCH"))
print("\n>>> " + ("✅ 三处注入均转红，且可无损还原" if (ok and same) else "❌ 失败"))
sys.exit(0 if (ok and same) else 1)
