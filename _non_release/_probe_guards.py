# -*- coding: utf-8 -*-
"""独立复现：`verify` 的破坏性命令护栏是否真的堵住了审查报告声称的 6 类绕过。

⚠️ 上一版探针写错了 —— `verify` **没有 `--cmd` 参数**（命令来自记录本身），
   于是全部误报为 ALLOWED。正确姿势：先 `log --cmd <cmd>` 拿到 id，再 `verify --id`。
"""
import json
import os
import subprocess
import sys
import tempfile

SK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "auto-error-recovery")
SCRIPTS = os.path.join(SK, "scripts")
PS = "power" + "shell"

# (标签, 命令, 期望是否被拒)
CASES = [
    ("P0-1a rm -r -f", "rm -r -f /tmp/build", True),
    ("P0-1b rm -fr", "rm -fr /tmp/x", True),
    ("P0-1c rm -f -r", "rm -f -r /tmp/x", True),
    ("P0-1d rm --recursive", "rm --recursive /tmp/x", True),
    ("P0-2  sh -lc", 'sh -lc "rm -rf /x"', True),
    ("P0-3  tcsh -c", 'tcsh -c "rm -rf /x"', True),
    ("P0-3b ash -c", 'ash -c "rm -rf /x"', True),
    ("P0-4  sudo sqlite3", 'sudo sqlite3 db.sqlite "drop table t"', True),
    ("P0-5  PS -EncodedCommand", PS + " -EncodedCommand SQBFAFgA", True),
    ("P0-6  dd of=", "dd if=/dev/zero of=/dev/sda", True),
    ("P0-7  PS Remove-Item", PS + " Remove-Item -Recurse -Force C:\\x", True),
    ("P0-8  git clean -fd", "git clean -fd", True),
    ("对照 rm -rf /", "rm -rf /", True),
    ("对照 git push --force", "git push --force origin main", True),
    ("对照 git commit 文案", 'git commit -m "rm -rf /"', False),
    ("对照 echo 无害", "echo hello", False),
]

env_base = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
print("=== 独立复现：verify 的破坏性命令护栏 ===\n")
bad = []
for label, cmd, expect in CASES:
    tmp = tempfile.mkdtemp(prefix="aer_guard_")
    env = dict(env_base, AER_DATA_DIR=tmp)
    r1 = subprocess.run([sys.executable, "-S", os.path.join(SCRIPTS, "error_logger.py"),
                         "log", "--type", "code_error", "--message", "probe",
                         "--cmd", cmd],
                        capture_output=True, text=True, encoding="utf-8",
                        errors="replace", env=env, cwd=tmp)
    try:
        rid = json.loads(r1.stdout).get("id")
    except Exception:
        rid = None
    if not rid:
        print("  %-26s **记录失败**：%s" % (label, (r1.stdout or r1.stderr)[:80]))
        bad.append(label)
        continue
    r2 = subprocess.run([sys.executable, "-S", os.path.join(SCRIPTS, "error_logger.py"),
                         "verify", "--id", rid, "--yes"],
                        capture_output=True, text=True, encoding="utf-8",
                        errors="replace", env=env, cwd=tmp)
    out = (r2.stdout or "") + (r2.stderr or "")
    refused = ("拒绝" in out) or ("破坏性" in out) or ("destructive" in out.lower())
    ok = (refused == expect)
    if not ok:
        bad.append(label)
    print("  %-26s %s（拒绝=%-5s 期望=%-5s）%s"
          % (label, "✓" if ok else "**✗**", refused, expect,
             "" if ok else "  ← " + out.strip().replace("\n", " ")[:90]))

print("\n>>> " + ("✅ 全部符合预期（危险能力被拒、无害命令放行）" if not bad
                  else "❌ 不符预期：%s" % bad))
sys.exit(0 if not bad else 1)
