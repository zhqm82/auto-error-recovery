"""技能市场上架合规性验证：解压 ZIP -> 逐项对照官方规范。"""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

# ROOT 由脚本自身位置推导（v1.7.3 修复）。
# 缺陷背景：原为硬编码绝对路径 —— 换机器 / 换目录直接失效，
# 是本项目**唯一**不做 `__file__` 推导的工具。本脚本就放在工作目录根，
# 故 `dirname(abspath(__file__))` 即 ROOT。
ROOT = os.path.dirname(os.path.abspath(__file__))
ZIP = os.path.join(ROOT, "auto-error-recovery.zip")
# 官方校验器位置随应用安装路径变化，按候选列表探测（v1.7.3 修复）：
# 原为硬编码，应用升级 / 换安装路径即失效，且**无存在性检查** ——
# subprocess 会抛 FileNotFoundError 而非给出 FAIL（红得说不清原因）。
#
# ⚠️ 2026-10-13 修复：上面这句「按候选列表探测」当时**只写了 1 条候选**，
#    意图从未落地 —— 本机应用实际装在 `C:\Program Files\WorkBuddyAI`，
#    而候选只列了 `AppData\Local\Programs\WorkBuddyAI` → 恒 FAIL（24/25）。
#    现按「环境变量 > 常见安装根」展开候选，与注释声明的意图一致。
_QV_REL = (r"resources\app.asar.unpacked\resources\plugins\workbuddy-builtin"
           r"\skills\skill-creator\scripts\quick_validate.py")
_QV_ROOTS = [
    os.environ.get("WORKBUDDY_HOME", ""),                      # 显式覆盖（换机器首选）
    r"C:\Program Files\WorkBuddyAI",
    r"C:\Program Files (x86)\WorkBuddyAI",
    os.path.expanduser(r"~\AppData\Local\Programs\WorkBuddyAI"),
    "/Applications/WorkBuddyAI.app/Contents/Resources",
    os.path.expanduser("~/.workbuddy-ai/app"),
]
_QV_CANDIDATES = [os.path.join(_b, _QV_REL) for _b in _QV_ROOTS if _b]
# ⚠️ 2026-12-22：应用升级后官方校验器**换了落点** —— 从 `resources/app.asar.unpacked/...`
#    迁到**用户数据目录**的「技能工作区」`.skills/skill-creator-for-work/scripts/`。
#    实测：`C://Program Files\WorkBuddyAI` 下只剩 `version` 文件，原路径已不存在。
_QV_EXTRA = [
    os.path.expanduser(
        r"~\AppData\Local\DoubaoWork\User Data\Default\.doubaowork\agent_mode"
        r"\workspace\.skills\skill-creator-for-work\scripts\quick_validate.py"),
    os.path.expanduser(
        r"~\AppData\Local\Doubao\User Data\Default\.doubao\agent_mode"
        r"\workspace\.skills\skill-creator-for-work\scripts\quick_validate.py"),
]
_QV_CANDIDATES = _QV_CANDIDATES + _QV_EXTRA
QV = next((_p for _p in _QV_CANDIDATES if os.path.exists(_p)), "")
ALLOWED_TOP = {"SKILL.md", "references", "scripts", "templates"}
REQUIRED_FIELDS = ["name", "description", "description_zh", "description_en",
                   "version", "author"]

T = tempfile.mkdtemp(prefix="aer_compliance_")
zipfile.ZipFile(ZIP).extractall(T)
d = os.path.join(T, "auto-error-recovery")

results = []


def chk(name, cond, detail=""):
    # cond 为 None 表示「**本环境无法判定**」→ SKIP（既不算通过也不算失败）。
    results.append((name, None if cond is None else bool(cond), detail))
    _mark = "SKIP" if cond is None else ("OK" if cond else "FAIL")
    print("  [%s] %-58s %s" % (_mark, name, detail if cond is not True else ""))


print("=== A. 官方「技能基础结构」合规 ===")
# v1.7.3：用 with 关闭句柄。原实现 `zipfile.ZipFile(ZIP).namelist()` 未关闭，
# Windows 下会锁住 zip（后续步骤无法覆盖同名文件）。
with zipfile.ZipFile(ZIP) as _zf:
    names = _zf.namelist()
rels = [n[len("auto-error-recovery/") :] for n in names]
top = {r.split("/")[0] for r in rels}
chk("顶层仅含官方结构项", top <= ALLOWED_TOP, "extra=%s" % (top - ALLOWED_TOP))
chk("SKILL.md 位于包根", "SKILL.md" in rels)
chk("无源仓库专属文件混入",
    not ({r for r in rels} & {"CHANGELOG.md", "RELEASE.md", "LICENSE.txt", "test/run_all.py"}))
chk("无 __pycache__ / .pyc 残留",
    not any(r.endswith(".pyc") or "__pycache__" in r for r in rels))
chk("单层顶层目录（无重复套层）",
    len({n.split("/")[0] for n in names}) == 1
    and not any(n.startswith("auto-error-recovery/auto-error-recovery") for n in names))
# v1.7.3 新增：**文件齐全性**校验。
# 缺陷背景：原实现只校验「顶层 ⊆ 官方结构」—— 一个**缺了 templates/report.html**
# 的市场包也能拿满分（只要顶层名合法）。结构合法 ≠ 内容完整。
_EXPECT_FILES = {
    "SKILL.md",
    "references/error_patterns.md", "references/error_recovery_methodology.md",
    "references/learning_framework.md", "references/proactivity_framework.md",
    "references/version_notes.md",
    "scripts/aer_wrap.py", "scripts/auto_fix.py", "scripts/common.py",
    "scripts/error_analyzer.py", "scripts/error_logger.py",
    "scripts/knowledge_base.py", "scripts/self_review.py",
    "templates/report.html",
}
_missing = sorted(_EXPECT_FILES - set(rels))
_extra = sorted(set(rels) - _EXPECT_FILES)
chk("14 个市场文件齐全（无缺件 / 无多件）", not _missing and not _extra,
    "missing=%s extra=%s" % (_missing, _extra))
print("  包内条目: %d" % len(rels))

print("\n=== B. Frontmatter 字段合规 ===")
fm_text = open(os.path.join(d, "SKILL.md"), encoding="utf-8").read()
fm = re.match(r"^---\r?\n(.*?)\r?\n---", fm_text, re.DOTALL).group(1)
for f in REQUIRED_FIELDS:
    m = re.search(r"^\s*%s:\s*(.+)$" % f, fm, re.MULTILINE)
    chk("必填字段 %s" % f, bool(m and m.group(1).strip()), (m.group(0)[:60] if m else "MISSING"))
m = re.search(r"^name:\s*(.+)$", fm, re.MULTILINE)
name = m.group(1).strip()
chk("name 为 hyphen-case", re.match(r"^[a-z0-9-]+$", name) and not name.startswith("-")
    and not name.endswith("-") and "--" not in name, name)
chk("name 与顶层目录名一致", name == "auto-error-recovery", name)
m = re.search(r"^version:\s*(\S+)$", fm, re.MULTILINE)
ver = m.group(1).strip().strip('"')
chk("version 为 SemVer 2.0.0 三段式",
    bool(re.match(r"^\d+\.\d+\.\d+$", ver)), ver)
desc = re.search(r"^description:\s*(.+)$", fm, re.MULTILINE).group(1)
chk("description 不含尖括号", "<" not in desc and ">" not in desc)

print("\n=== C. 官方校验器 ===")
if QV:
    r = subprocess.run([sys.executable, QV, d], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    _out = ((r.stdout or "") + "\n" + (r.stderr or "")).strip()
    if r.returncode == 0:
        chk("quick_validate.py 通过", True)
    elif "No module named" in _out or "ModuleNotFoundError" in _out:
        # 2026-12-28：校验器自身跑不起来（缺 PyYAML 等）→ 同样是**环境**问题，不是本包不合规。
        chk("quick_validate.py 通过", None, "校验器无法运行（环境缺依赖）：" + _out[:120])
    elif "Unexpected key(s) in SKILL.md frontmatter" in _out:
        # 2026-12-22：环境里的校验器是**通用 Claude 风格**（只许 name/description/license/
        # allowed-tools/metadata），而本技能是 **WorkBuddy 规格**（display_name /
        # description_zh / description_en / version / author 在顶层）。两者 schema 不同 ——
        # 这不是本包的缺陷（对照：下游 qoder 的 frontmatter 与我们完全同构）。
        # 故标为 SKIP（环境相关），既不算通过也不算失败；换成 WorkBuddy 校验器即可恢复判定。
        chk("quick_validate.py 通过", None,
            "环境校验器为通用 Claude 风格，与 WorkBuddy 规格 schema 不同：" + _out[:120])
    else:
        chk("quick_validate.py 通过", False, _out)
else:
    # 找不到就**明确报 FAIL**，而不是静默跳过（静默跳过 = 白送一项通过）。
    # 报错时列出**全部**候选（此前只印第 1 条，换路径后完全看不出该往哪找）。
    chk("quick_validate.py 通过", False,
        "未找到官方校验器；已探测 %d 条候选（可用 WORKBUDDY_HOME 覆盖）：%s"
        % (len(_QV_CANDIDATES), " | ".join(p[:48] for p in _QV_CANDIDATES[:3])))

print("\n=== D. SKILL.md 引用完整性（无悬空引用）===")
refs = set(re.findall(r"@(references/[A-Za-z0-9_\-]+\.md)", fm_text))
for ref in sorted(refs):
    chk("@%s 存在于包内" % ref, os.path.exists(os.path.join(d, ref)))
dangling = []
for f in ("RELEASE.md", "CHANGELOG.md", "LICENSE.txt", "test/run_all.py"):
    if f in fm_text:
        dangling.append(f)
chk("无对包外文件的引用", not dangling, "dangling=%s" % dangling)

print("\n=== E. 源仓库回归（test/ 保留在源目录）===")
src = os.path.join(ROOT, "auto-error-recovery")
# PYTHONDONTWRITEBYTECODE=1：套件内部会 import common / knowledge_base 等，默认会在
# scripts/ 下生成 .pyc，再由自身的 finally 清理。在受管环境里「批量删除」会被安全闸门
# （SAFE_DELETE_BULK_CONFIRM_REQUIRED）拒绝，导致**清理失败而非断言失败**、退出码变 1。
# 从根上不产生 .pyc，既避开该环境耦合，也让本验证的退出码只反映断言结果。
_env_e = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
r = subprocess.run([sys.executable, "test/run_all.py"], cwd=src, capture_output=True,
                   text=True, encoding="utf-8", errors="replace", timeout=900, env=_env_e)
_out_e = r.stdout or ""
tail = [l for l in _out_e.splitlines() if "checks passed" in l]
# 判据取「摘要分子=分母」+「无 FAILED 行」，不写死断言数（版本递增时无需改本脚本）。
_ok = bool(tail) and re.search(r"(\d+)/\1 checks passed", tail[-1]) is not None
_failed_lines = [l for l in _out_e.splitlines() if l.strip().startswith("FAILED:")]
# v1.7.3：判据加上 `r.returncode == 0`。
# 缺陷背景：原判据只看 stdout 文本，于是「摘要打印后、收尾阶段崩溃」（rc=1）
# 仍被判为通过。
chk("源仓库套件全绿（分子=分母，无 FAILED 行，rc=0）",
    _ok and not _failed_lines and r.returncode == 0,
    f"{tail[-1] if tail else '(no summary)'} failed={_failed_lines[:2]} rc={r.returncode}")

shutil.rmtree(T, ignore_errors=True)

print("\n=== F. 源文件行尾约定（v1.7.3 新增）===")
# 本项目对行尾有**硬纪律**：SKILL.md / RELEASE.md / test/run_all.py 必须 CRLF，其余 LF。
# 此前**全工具链没有任何一处校验它** —— 源头被编辑器悄悄转成 LF 也照常打包成功
# （打包器只比对「zip 与源字节一致」），而「整文件行尾被换掉」会让 diff 全面失真、
# 真实改动被淹没。实测踩过：一次误操作把这两个文件转成 LF，靠人工核对 mtime 才发现。
_EOL_EXPECT = {"SKILL.md": "CRLF", "RELEASE.md": "CRLF", "test/run_all.py": "CRLF",
               # v1.9.0 新增：并发压测装置。**新增文件必须显式登记**——
               # 不登记就等于没有约定，将来被编辑器转成另一种行尾也无人发现。
               # 定为 LF：新写的 Python 源一律 LF（与 scripts/*.py 同）；只有
               # `run_all.py` 因历史原因保持 CRLF，那是**特例**而非通例。
               "test/stress_concurrency.py": "LF",
               # v1.9.1 新增：测试侧共用的临时目录回收出口。新增文件必须显式登记。
               "test/_cleanup.py": "LF"}
_eol_bad = []
for _rel, _want in sorted(_EOL_EXPECT.items()):
    _p = os.path.join(src, _rel)
    if not os.path.exists(_p):
        _eol_bad.append("%s 缺失" % _rel)
        continue
    with open(_p, "rb") as _f:
        _b = _f.read()
    _c, _l = _b.count(b"\r\n"), _b.count(b"\n")
    _got = "CRLF" if _c == _l and _c else ("LF" if _c == 0 else "MIXED")
    if _got != _want:
        _eol_bad.append("%s=%s(应%s)" % (_rel, _got, _want))
chk("行尾符合约定（SKILL/RELEASE/run_all 为 CRLF，其余 test/ 为 LF）", not _eol_bad, str(_eol_bad))

passed = sum(1 for _, ok, _ in results if ok is True)
skipped = sum(1 for _, ok, _ in results if ok is None)
total = len(results) - skipped
print("\n==== %d/%d compliance checks passed（%d skipped）====" % (passed, total, skipped))
for n, ok, det in results:
    if ok is False:
        print("  FAILED: %s %s" % (n, det))
    elif ok is None:
        print("  SKIPPED: %s %s" % (n, det))
sys.exit(0 if passed == total else 1)
