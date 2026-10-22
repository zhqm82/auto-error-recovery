#!/usr/bin/env python3
"""按 WorkBuddy 官方规范打包 auto-error-recovery 技能（技能市场版）。

规范依据（本机官方实现，权威）：
  - skill-creator/scripts/package_skill.py : 打包器
  - skill-creator/scripts/quick_validate.py: 校验器
  - 开放文档 https://open.workbuddy.cn/docs/skill

官方「技能基础结构」只定义四类顶层项：
    {skill-name}/
        ├── SKILL.md              # ★ 技能定义（必须）
        ├── references/           # 参考资料（可选）
        ├── scripts/              # 可执行脚本（可选）
        └── templates/            # 模板文件（可选）

故市场包**只含** `SKILL.md` + `references/` + `scripts/`（本技能无 templates/）。
其余文件（CHANGELOG.md / RELEASE.md / LICENSE.txt / test/）属**源仓库工程文件**，
保留在源目录中但**不打进市场包**——实测所有市场已安装技能（ponytail 系列仅 SKILL.md；
pre-listing-audit 为 SKILL.md + references/ + scripts/）均为该最小结构。

官方打包约定：
  1. 必须先 validate，不通过则不打包
  2. zip 内 arcname = file.relative_to(skill_path.parent)
     => 含顶层技能目录名，解压后得到 auto-error-recovery/...
  3. ZIP_DEFLATED 压缩
"""

import hashlib
import os
import re
import sys
import zipfile
from pathlib import Path

SKILL_NAME = "auto-error-recovery"
SRC = Path(__file__).resolve().parent / SKILL_NAME
OUT_DIR = Path(__file__).resolve().parent

# ---------- 市场包允许的文件（严格对齐官方「技能基础结构」） ----------
MARKETPLACE_FILES = [
    "SKILL.md",
    "references/error_patterns.md",
    "references/error_recovery_methodology.md",
    "references/learning_framework.md",
    "references/proactivity_framework.md",
    "references/version_notes.md",
    "scripts/aer_wrap.py",
    "scripts/auto_fix.py",
    "scripts/common.py",
    "scripts/error_analyzer.py",
    "scripts/error_logger.py",
    "scripts/knowledge_base.py",
    "scripts/self_review.py",
    "templates/report.html",
]
EXPECTED_COUNT = 14

# ---------- 源仓库工程文件（保留在源目录，但不进市场包） ----------
SOURCE_ONLY = ["CHANGELOG.md", "RELEASE.md", "LICENSE.txt", "test/run_all.py",
               # v1.9.0 新增：并发压测装置。它是**验证工具**，不是技能运行时的一部分
               # —— 市场包只含 SKILL.md + references/ + scripts/ + templates/。
               # ⚠️ 必须在此登记：闸门的 `present - allowed` 检查会把未登记的文件
               # 判为「意外文件」而拒绝打包（这正是闸门该有的行为）。
               "test/stress_concurrency.py",
               # v1.9.1 新增：测试侧共用的临时目录回收出口（run_all 与 stress 共用一份实现）。
               "test/_cleanup.py",
               # v1.11.1 新增：两件**验证工具**，同属源仓库工程文件，不进市场包。
               # `smoke.py` —— 1.6 秒的关键路径冒烟（pre-commit 用，不是交付闸门）；
               # `ab_run.py` + `ab_result.json` —— 能力 A/B 对照装置与其产物
               # （用于上架材料的「差异化证据」，同样不该出现在运行时包里）。
               "test/smoke.py",
               "test/ab_run.py",
               "test/ab_result.json"]

# 上传闸门会因 .pyc / __pycache__ / 编辑器临时产物误报
EXCLUDE_SUFFIX = {".pyc", ".pyo", ".pyd", ".swp", ".tmp", ".orig", ".rej"}
EXCLUDE_NAMES = {".DS_Store", "Thumbs.db", "desktop.ini"}
EXCLUDE_DIRS = {"__pycache__", ".in_use", ".git", ".idea", ".vscode"}

ALLOWED_TOP = {"SKILL.md", "references", "scripts", "templates"}


def validate_skill(skill_path):
    """官方 quick_validate.py 的等价实现 + 平台级 SemVer 要求 + 官方必填字段。"""
    skill_path = Path(skill_path)
    skill_md = skill_path / "SKILL.md"
    if not skill_md.exists():
        return False, "SKILL.md not found"
    content = skill_md.read_text(encoding="utf-8")
    if not content.startswith("---"):
        return False, "No YAML frontmatter found"
    match = re.match(r"^---\r?\n(.*?)\r?\n---", content, re.DOTALL)
    if not match:
        return False, "Invalid frontmatter format"
    frontmatter = match.group(1)

    if "name:" not in frontmatter:
        return False, "Missing 'name' in frontmatter"
    if "description:" not in frontmatter:
        return False, "Missing 'description' in frontmatter"

    name_match = re.search(r"name:\s*(.+)", frontmatter)
    if name_match:
        name = name_match.group(1).strip()
        if not re.match(r"^[a-z0-9-]+$", name):
            return False, f"Name '{name}' should be hyphen-case"
        if name.startswith("-") or name.endswith("-") or "--" in name:
            return False, f"Name '{name}' cannot start/end with hyphen or contain '--'"

    desc_match = re.search(r"description:\s*(.+)", frontmatter)
    if desc_match:
        description = desc_match.group(1).strip()
        if "<" in description or ">" in description:
            return False, "Description cannot contain angle brackets"

    # 平台级要求（超出官方 quick_validate 的最小校验）：
    # 市场「配置技能」页解析 frontmatter 的 version，且要求 SemVer 2.0.0 三段式。
    # 实测报错：「版本号 "1" 格式不合法，请使用 SemVer 2.0.0 格式（如 1.0.0）」
    ver_match = re.search(r"^\s*version:\s*(\S+)\s*$", frontmatter, re.MULTILINE)
    if not ver_match:
        return False, "Missing 'version' in frontmatter (market requires SemVer 2.0.0)"
    version = ver_match.group(1).strip().strip('"').strip("'")
    if not re.match(r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$", version):
        return False, (f"Version '{version}' is not valid SemVer 2.0.0 "
                       f"(market requires three segments, e.g. 1.0.0)")

    # 官方字段表标注为「是」（必填）的其余字段
    for field in ("description_zh", "description_en", "author"):
        if not re.search(r"^\s*%s:" % field, frontmatter, re.MULTILINE):
            return False, f"Missing '{field}' in frontmatter (required by official spec)"

    return True, f"Skill is valid! (version {version})"


def gate(skill_path):
    """打包前闸门：结构合规 / 文件齐全 / 无残留。"""
    problems = []

    present = {
        str(p.relative_to(skill_path)).replace(os.sep, "/")
        for p in skill_path.rglob("*") if p.is_file()
    }

    missing = [r for r in MARKETPLACE_FILES if r not in present]
    if missing:
        problems.append(f"missing marketplace files: {missing}")

    allowed = set(MARKETPLACE_FILES) | set(SOURCE_ONLY)
    extra = sorted(present - allowed)
    if extra:
        problems.append(f"unexpected files in source dir (neither marketplace nor source-only): {extra}")

    junk = [
        p for p in skill_path.rglob("*")
        if p.is_file() and (p.suffix in EXCLUDE_SUFFIX or p.name in EXCLUDE_NAMES)
    ]
    if junk:
        problems.append(f"junk artifacts present: {[str(x) for x in junk]}")

    for d in skill_path.rglob("*"):
        if d.is_dir() and d.name in EXCLUDE_DIRS:
            problems.append(f"excluded dir present: {d}")

    # 结构性合规的核心断言：市场包文件集不得含任何源仓库专属文件
    leaked = [f for f in SOURCE_ONLY if f in MARKETPLACE_FILES]
    if leaked:
        problems.append(f"source-only files leaked into marketplace set: {leaked}")

    # 市场包文件的顶层项必须落在官方结构内
    bad_top = {f.split("/")[0] for f in MARKETPLACE_FILES} - ALLOWED_TOP
    if bad_top:
        problems.append(f"non-compliant top-level entries in marketplace set: {bad_top}")

    return problems


def md5(path):
    return hashlib.md5(path.read_bytes()).hexdigest()


def main():
    if not SRC.is_dir():
        print(f"ERROR: skill dir not found: {SRC}")
        return 1

    print(f"Source : {SRC}")
    print(f"Name   : {SKILL_NAME}")
    print(f"Mode   : marketplace (SKILL.md + references/ + scripts/ = {EXPECTED_COUNT} files)\n")

    print("[1/4] official validate (quick_validate.py rules + platform SemVer)")
    valid, message = validate_skill(SRC)
    if not valid:
        print(f"  FAIL: {message}")
        return 1
    print(f"  OK: {message}\n")

    print("[2/4] pre-packaging integrity gate")
    problems = gate(SRC)
    if problems:
        for p in problems:
            print(f"  FAIL: {p}")
        return 1
    excluded = [f for f in SOURCE_ONLY if (SRC / f).exists()]
    print(f"  OK: {EXPECTED_COUNT} marketplace files present, no residue")
    print(f"  OK: source-only files kept out of the package: {excluded}\n")

    zip_path = OUT_DIR / f"{SKILL_NAME}.zip"
    # v1.7.3：改为「先写临时文件、成功后再 os.replace」——
    # 原实现「先 unlink 旧 zip 再重建」，打包中途异常会**同时失去新旧产物**。
    _tmp_zip = zip_path.parent / (zip_path.name + ".tmp")
    if _tmp_zip.exists():
        _tmp_zip.unlink()

    print(f"[3/4] packaging -> {zip_path}")
    for rel in MARKETPLACE_FILES:
        print(f"  + {SKILL_NAME}/{rel}")
    # 固定时间戳：让打包结果**只取决于内容**，不取决于文件被改动的时刻。
    # 为什么必须这样：`zf.write()` 会把每个文件的 mtime 嵌进 ZIP，于是
    # 「内容没变、只是碰了一下文件」也会让 ZIP 的 MD5 变化 —— MD5 就无法充当
    # 「内容是否变过」的判据了。（本项目踩过：一次行尾修复让 MD5 从 83dfdb2a…
    # 变成 74434ae0…，而两边内容逐字节相同。）
    _FIXED_DT = (1980, 1, 1, 0, 0, 0)
    with zipfile.ZipFile(_tmp_zip, "w", zipfile.ZIP_DEFLATED) as zf:
        for rel in MARKETPLACE_FILES:
            f = SRC / rel
            zi = zipfile.ZipInfo(f"{SKILL_NAME}/{rel}", date_time=_FIXED_DT)
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = 0o644 << 16
            # create_system 也必须固定（v1.7.3）：该类默认在 win32 取 0、
            # 其它平台取 3，ZIP 字节会随操作系统变化 ——
            # 「指纹只取决于内容」的承诺跨平台不成立。
            zi.create_system = 0
            zf.writestr(zi, f.read_bytes())

    # 打包成功后才替换正式产物（v1.7.3）：中途异常时旧 zip 仍完好。
    os.replace(_tmp_zip, zip_path)

    print("\n[4/4] verification")
    with zipfile.ZipFile(zip_path) as zf:
        bad = zf.testzip()
        if bad:
            print(f"  FAIL: corrupt member {bad}")
            return 1
        names = zf.namelist()
        roots = {n.split("/")[0] for n in names}
        if roots != {SKILL_NAME}:
            print(f"  FAIL: wrong top-level dir in zip: {roots}")
            return 1
        if len(names) != EXPECTED_COUNT:
            print(f"  FAIL: zip has {len(names)} entries, expected {EXPECTED_COUNT}")
            return 1
        leaked = [n for n in names if n[len(SKILL_NAME) + 1:] in SOURCE_ONLY]
        if leaked:
            print(f"  FAIL: source-only file leaked into zip: {leaked}")
            return 1
        top = {n[len(SKILL_NAME) + 1:].split("/")[0] for n in names}
        if not top <= ALLOWED_TOP:
            print(f"  FAIL: non-compliant top-level entries: {top - ALLOWED_TOP}")
            return 1
        if not all(zf.read(n) == (SRC / n[len(SKILL_NAME) + 1:]).read_bytes() for n in names):
            print("  FAIL: content mismatch between zip and source")
            return 1

    print(f"  OK: {len(names)} entries, top-level = {SKILL_NAME}/, content byte-identical")
    print(f"  OK: CRC passed; top-level entries within official structure: {sorted(top)}")
    print(f"\nZip   : {zip_path}")
    print(f"Size  : {zip_path.stat().st_size} bytes")
    print(f"MD5   : {md5(zip_path)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
