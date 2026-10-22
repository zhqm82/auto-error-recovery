# -*- coding: utf-8 -*-
"""构建 dist/auto-error-recovery-<版本>.zip —— **全源包**（19 文件 + PACKAGE-MANIFEST.txt）。

与 `_pack_skill.py` 的区别（**两个概念不可混用**）：
    `_pack_skill.py`  → 市场最小包（14 文件），**用于上架**，受官方结构闸门约束；
    本脚本           → 全源包（19 文件 + 清单），**用于归档/交付完整源码**，
                       含 `CHANGELOG.md` / `RELEASE.md` / `LICENSE.txt` / `test/`，
                       这些是源仓库文件，**放进市场包会被拒**。

为什么要有全源包：给每个版本留一份**自带完整性清单**的可移植快照。
包内 `PACKAGE-MANIFEST.txt` 逐文件记录 `sha256[:16]`，接收方无需外部 MD5 即可自证，
且天然拦截「打包时漏文件」。

用法（在工作目录根运行）：
    python -B _non_release/_pack_dist.py

幂等：重跑覆盖同名 zip。
"""

import hashlib
import os
import re
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))              # _non_release
ROOT = os.path.dirname(HERE)                                   # 工作目录根
SKILL = os.path.join(ROOT, "auto-error-recovery")
OUT_DIR = os.path.join(ROOT, "dist")

# 全源包应有的文件数（14 市场文件 + CHANGELOG + RELEASE + LICENSE + test/run_all.py）
EXPECTED = 23   # v1.9.1：v1.9.0 加 test/stress_concurrency.py，v1.9.1 加 test/_cleanup.py
# v1.11.1：加 test/smoke.py、test/ab_run.py、test/ab_result.json（14 市场 + 3 源文档
#          + 6 test/ = 23）。⚠️ 这个常量必须与 `_pack_skill.py` 的 SOURCE_ONLY **同步改**：
#          两处各自维护文件清单，是「同一事实两处实现」，漏改一处就会出现
#          「打包器认、归档器拒」这种各自为政的状态（本轮即如此）。
# 源仓库专属文件：不得进市场包，但**应当**在全源包里
SOURCE_ONLY = ["CHANGELOG.md", "RELEASE.md", "LICENSE.txt", "test/run_all.py"]


def main():
    if not os.path.isdir(SKILL):
        print("ERROR: 未找到技能源码目录: %s" % SKILL)
        return 1

    with open(os.path.join(SKILL, "SKILL.md"), encoding="utf-8") as f:
        m = re.search(r"^version:\s*(\d+\.\d+\.\d+)", f.read(), re.M)
    if not m:
        print("ERROR: SKILL.md 中未找到 SemVer 三段式 version")
        return 1
    version = m.group(1)
    out = os.path.join(OUT_DIR, "auto-error-recovery-%s.zip" % version)

    files = []
    for root, dirs, names in os.walk(SKILL):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for n in sorted(names):
            if n.endswith(".pyc"):
                continue
            files.append(os.path.relpath(os.path.join(root, n), SKILL).replace("\\", "/"))
    files.sort()

    if len(files) != EXPECTED:
        print("ERROR: 期望 %d 个文件，实际 %d 个：\n  %s"
              % (EXPECTED, len(files), "\n  ".join(files)))
        return 1

    missing = [f for f in SOURCE_ONLY if f not in files]
    if missing:
        print("ERROR: 全源包缺少源仓库文件: %s" % missing)
        return 1

    lines = ["PACKAGE-MANIFEST.txt — auto-error-recovery %s" % version,
             "本清单由 _non_release/_pack_dist.py 生成；sha256 取前 16 位。",
             ""]
    for rel in files:
        with open(os.path.join(SKILL, rel), "rb") as f:
            lines.append("%s  %s" % (hashlib.sha256(f.read()).hexdigest()[:16], rel))
    manifest = ("\n".join(lines) + "\n").encode("utf-8")

    os.makedirs(OUT_DIR, exist_ok=True)
    if os.path.exists(out):
        os.remove(out)
    # 同上：固定时间戳，让 dist 包的 sha256 只取决于内容。
    _FIXED_DT = (1980, 1, 1, 0, 0, 0)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for rel in files:
            zi = zipfile.ZipInfo("auto-error-recovery/" + rel, date_time=_FIXED_DT)
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = 0o644 << 16
            zi.create_system = 0   # 固定，保证跨平台确定性（见 _pack_skill 同注）
            zf.writestr(zi, open(os.path.join(SKILL, rel), "rb").read())
        zi = zipfile.ZipInfo("auto-error-recovery/PACKAGE-MANIFEST.txt", date_time=_FIXED_DT)
        zi.compress_type = zipfile.ZIP_DEFLATED
        zi.external_attr = 0o644 << 16
        zi.create_system = 0   # 同上：固定，保证跨平台确定性
        zf.writestr(zi, manifest)

    with open(out, "rb") as f:
        sha = hashlib.sha256(f.read()).hexdigest()
    print("dist     : %s" % out)
    print("version  : %s" % version)
    print("files    : %d + PACKAGE-MANIFEST.txt" % len(files))
    print("size     : %d bytes" % os.path.getsize(out))
    print("sha256   : %s" % sha[:16])
    return 0


if __name__ == "__main__":
    sys.exit(main())
