# -*- coding: utf-8 -*-
"""P4-1 验证：_bump.py 两阶段 + 续跑。

全部在**副本**上做；真包只取 md5 作对照，绝不改写。
"""
import hashlib
import io
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REAL = os.path.join(ROOT, "auto-error-recovery")
BUMP = os.path.join(ROOT, "_non_release", "_bump.py")
PY = sys.executable


def md5dir(d):
    out = {}
    for dp, dns, fns in os.walk(d):
        dns[:] = [x for x in dns if x != "__pycache__"]
        for fn in sorted(fns):
            p = os.path.join(dp, fn)
            rel = os.path.relpath(p, d).replace(os.sep, "/")
            out[rel] = hashlib.md5(open(p, "rb").read()).hexdigest()
    return out


def mkroot():
    """造一个含 auto-error-recovery/ 的临时根。"""
    r = tempfile.mkdtemp(prefix="bumpcopy_")
    shutil.copytree(REAL, os.path.join(r, "auto-error-recovery"))
    return r


def run_bump(root, *extra):
    cmd = [PY, "-B", BUMP, "--root", root] + list(extra)
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def readf(root, rel):
    with io.open(os.path.join(root, "auto-error-recovery", rel), "r",
                 encoding="utf-8", newline="") as f:
        return f.read()


def writef(root, rel, s):
    with io.open(os.path.join(root, "auto-error-recovery", rel), "w",
                 encoding="utf-8", newline="") as f:
        f.write(s)


def edit(root, rel, pairs):
    """按原行尾做替换（⚠️ 必须归一化——SKILL.md/RELEASE.md 是 CRLF）。"""
    p = os.path.join(root, "auto-error-recovery", rel)
    raw = open(p, "rb").read()
    crlf = raw.count(b"\r\n") > 0
    s = raw.decode("utf-8").replace("\r\n", "\n")
    for a, b in pairs:
        assert a in s, "锚点未命中: %r" % a[:44]
        s = s.replace(a, b, 1)
    out = s.replace("\n", "\r\n") if crlf else s
    open(p, "wb").write(out.encode("utf-8"))


print("=" * 70)
print("真包基线 md5（全程不得变）")
real_before = md5dir(REAL)
print("  文件数 =", len(real_before))

# ────────────────────────────────────────────────────────────────
print()
print("=" * 70)
print("测试 A：正常升版（副本）1.10.0/490 → 1.10.1/495")
rA = mkroot()
rc, out = run_bump(rA, "--to", "1.10.1", "--baseline", "495",
                   "--breakdown", "v1.10.1 工具改进测试段")
okA = (rc == 0
       and "阶段 1/2" in out and "阶段 2/2" in out
       and "version: 1.10.1" in readf(rA, "SKILL.md")
       and "**版本 `1.10.1`（正式发布版）**" in readf(rA, "RELEASE.md")
       and "正式发布版 `1.10.1`" in readf(rA, "references/version_notes.md")
       and "auto-error-recovery 1.10.1 · " in readf(rA, "scripts/error_logger.py")
       and "当前基线：**495 项断言**" in readf(rA, "SKILL.md"))
print("  rc=%d  %s" % (rc, "✅" if okA else "❌"))
if not okA:
    print(out[-1500:])
shutil.rmtree(rA, ignore_errors=True)

# ────────────────────────────────────────────────────────────────
print()
print("=" * 70)
print("测试 B：某规则锚点失配 → 两阶段必须**零写入**（对比旧版会留下半改状态）")
rB = mkroot()
before_B = md5dir(os.path.join(rB, "auto-error-recovery"))
# 破坏 RELEASE.md 的版本锚点（SKILL.md 的规则在列表更前面，旧版会先写 SKILL.md）
s = readf(rB, "RELEASE.md").replace("> **版本 `1.10.0`（正式发布版）**",
                                    "> **版本 `X.Y.Z`（正式发布版）**", 1)
writef(rB, "RELEASE.md", s)
before_B = md5dir(os.path.join(rB, "auto-error-recovery"))   # 重新取（含刚才那处改动）
rc, out = run_bump(rB, "--to", "1.10.1", "--baseline", "495")
after_B = md5dir(os.path.join(rB, "auto-error-recovery"))
unchanged = (before_B == after_B)
okB = (rc == 1 and "未写入任何文件" in out and unchanged
       and "version: 1.10.0" in readf(rB, "SKILL.md"))   # SKILL.md 必须没被改
print("  rc=%d（应 1）  零写入=%s  SKILL.md 未变=%s  %s"
      % (rc, unchanged, "version: 1.10.0" in readf(rB, "SKILL.md"),
         "✅" if okB else "❌"))
if not okB:
    print(out[-1800:])
    diff = [k for k in before_B if before_B.get(k) != after_B.get(k)]
    print("  被改动的文件:", diff)
shutil.rmtree(rB, ignore_errors=True)

# ────────────────────────────────────────────────────────────────
print()
print("=" * 70)
print("测试 C：半改状态续跑（SKILL.md 已升、其余未升）→ --from-version 应补齐")
rC = mkroot()
# 人工把 SKILL.md 升到 1.10.1/495（模拟上次中断留下的半改状态）
edit(rC, "SKILL.md", [
    ("version: 1.10.0\n", "version: 1.10.1\n"),
    ("> **版本 1.10.0（正式发布版）** ｜ 最后更新 ",
     "> **版本 1.10.1（正式发布版）** ｜ 最后更新 "),
    ("当前为 **`1.10.0`**。", "当前为 **`1.10.1`**。"),
    ("当前基线：**490 项断言**", "当前基线：**495 项断言**"),
])
# 先确认：此时直接重跑（不给 --from）必须被拒（fv==tv）
rc_no, out_no = run_bump(rC, "--to", "1.10.1", "--baseline", "495")
refused = (rc_no != 0 and "续跑" in out_no)
# 再给 --from 续跑
rc, out = run_bump(rC, "--to", "1.10.1", "--baseline", "495",
                   "--from-version", "1.10.0", "--from-baseline", "490")
okC = (refused and rc == 0
       and "**版本 `1.10.1`（正式发布版）**" in readf(rC, "RELEASE.md")
       and "正式发布版 `1.10.1`" in readf(rC, "references/version_notes.md")
       and "auto-error-recovery 1.10.1 · " in readf(rC, "scripts/self_review.py")
       and "当前基线：**495 项断言**" in readf(rC, "SKILL.md"))
print("  不给 --from 被拒=%s（应 True）  rc=%d  %s"
      % (refused, rc, "✅" if okC else "❌"))
if not okC:
    print("--- 拒绝信息 ---"); print(out_no[-600:])
    print("--- 续跑输出 ---"); print(out[-1500:])
shutil.rmtree(rC, ignore_errors=True)

# ────────────────────────────────────────────────────────────────
print()
print("=" * 70)
print("真包复核：md5 必须逐字节不变")
real_after = md5dir(REAL)
okD = (real_before == real_after)
print("  %s" % ("✅ 真包零改动" if okD else "❌ 真包被改动！"))
if not okD:
    for k in real_before:
        if real_before.get(k) != real_after.get(k):
            print("    changed:", k)

print()
print("=" * 70)
allok = okA and okB and okC and okD
print("总结：A=%s B=%s C=%s D=%s  →  %s"
      % (okA, okB, okC, okD, "✅ 全部通过" if allok else "❌ 有失败"))
sys.exit(0 if allok else 1)
